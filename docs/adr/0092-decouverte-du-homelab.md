---
titre: La découverte du homelab — la flow decouvrir-homelab lit l'inventaire de l'Infra et fait converger la couche Technologie, sans jamais rien supprimer
date: 2026-11-29
statut: Proposition
affects: pipelines/src/pipelines/inventory.py, pipelines/src/pipelines/discovery_plan.py, pipelines/src/pipelines/discovery_ignore.py, pipelines/src/pipelines/homelab.py, pipelines/src/pipelines/ea.py, pipelines/src/pipelines/registry.py, pipelines/src/pipelines/settings.py, deploy/ea.stack.yml, deploy/ea.env.example, scripts/vault-render-env.sh, scripts/portainer-stack.sh
---

# 92. La découverte du homelab

Date : 2026-11-29
Statut : Proposition — passe à *Accepté* après un premier passage réel en production relu, puis un
second qui annonce zéro écriture

Lot 7 de la vague 4 du programme « EA au standard TOGAF ». S'appuie sur le worker de
[`0090`](0090-le-worker-pipelines-en-production.md) et sur la façade d'inventaire de l'Infra
(`inventory/`, dépôt Infra, contrat `plan-vague4.md` § 1.6, `version: 1`).

## Contexte

La couche Technologie d'EA est saisie à la main, et donc fausse dès qu'une pile est redéployée :
personne ne recopie une image, un réseau, un volume. Portainer sait tout cela, mais sa clé est celle
d'un administrateur (Portainer CE n'a pas de rôle en lecture seule) et `GET /api/stacks` rend l'`Env`
de chaque pile — tous leurs secrets. L'Infra a donc construit une façade, `homelab-inventory`, qui seule
tient une clé Portainer et sert un JSON assaini derrière un jeton porteur qui ne sait lire que lui.

Trois contraintes d'EA pèsent sur la manière d'écrire ce que la façade dit :

1. `PATCH /elements/{id}` **remplace** toute la carte `properties`. Une flow qui n'enverrait que ses
   clés effacerait ce qu'une personne a écrit à côté.
2. Un élément approuvé refuse l'écriture d'un simple `ea-editor` ; un sous-arbre publié est gelé par
   la base ([`0074`](0074-gel-par-package-et-triggers.md)) ; deux réseaux du même `cidr` dans le même `vrf` se
   heurtent à `uq_elements_vrf_cidr` ([`0020`](0020-adressage-ip-en-proprietes-du-graphe.md)).
3. Le modèle est daté ([`0059`](0059-temps-de-validite-dans-les-proprietes.md)) : ce qui disparaît se retire
   par `valid_until`, pas par une suppression qui emporterait ses liens, ses documents et son audit.

## Décision

**Une flow Prefect, `decouvrir-homelab`, déploiement `quotidien`, `0 4 * * *` (America/Toronto)** —
avant `rafraichir-references` (5 h) et à côté de la place qu'`importer-depots` prendra (4 h 30). Elle
lit l'inventaire, relit ce que les passages précédents ont écrit (`POST /elements/search`,
`source = discovery`), planifie, et exécute par l'API REST seulement.

### Trois modules

| Module | Rôle |
|---|---|
| `inventory.py` | Modèles Pydantic du contrat, `extra="forbid"` partout, `version: Literal[1]` ; client `GET /v1/inventory`, bearer, CA de l'Infra, ni redirection suivie ni proxy de l'environnement. 401/403 → erreur qui nomme `PIPELINES_INVENTORY_TOKEN`, jamais sa valeur. Les champs nullables de la façade (`image_*`, `source_repository`, `git_url`) le sont ici. |
| `discovery_plan.py` | **Pur**, le jour passé en argument : `(inventaire, éléments connus, aujourd'hui, politique, exclusions) → créer, mettre à jour, lier, avis`. |
| `discovery_ignore.py` | **Pur** : lit `PIPELINES_DISCOVERY_IGNORE` en règles `cible:glob` (voir *Exclusions*). |
| `homelab.py` | La flow, une `@task` par étape (`retries=2`), un artefact tableau `decouvrir-homelab`. |

### L'identité est `discovery_key`, jamais le nom

`portainer:env:<id>` · `…:stack:<nom>` · `…:service:<projet>/<service>` · `…:network:<nom>` ·
`…:volume:<nom>` · `image:<dépôt>`. Un service est un service compose, jamais un conteneur (son id change
à chaque redéploiement). Le nom (`ea/api @ Mac-mini`) se corrige à la main sans casser l'idempotence.
**Un élément saisi à la main n'est jamais adopté** : si la création heurte un homonyme du même type
(409 `duplicate`), la flow écrit une ligne et passe — adopter écraserait une saisie humaine. Seule
exception, une création rejouée après une réponse perdue : la 409 rencontre alors l'élément qui porte
déjà *sa* clé, et c'est le sien.

### La carte ArchiMate

| Objet | Type | Lien (ordre de préférence) | Rangé dans |
|---|---|---|---|
| environnement Portainer | `node`, `docker @ <env>` | `composition`, `aggregation`, `assignment` → service | `Homelab / Découvert / <env>` |
| pile | `grouping` | `aggregation`, `composition` → service | idem |
| service compose | `system_software` | — | idem |
| image | `artifact`, une par dépôt d'image, quel que soit l'hôte | `realization` → service | `Homelab / Découvert` |
| réseau | `communication_network`, `cidr` + `vrf = docker:<env>`, aucune adresse de conteneur | service — `association` → réseau | `Homelab / Découvert / <env>` |
| volume nommé | `artifact` | service — `association` → volume | idem |

**Seul ce qu'un service utilise est modélisé.** Un nœud sans aucun service, une pile qui n'en
groupe aucun, un réseau (`bridge`, `host`, `none` quand rien n'y est branché) ou un volume nommé
qu'aucun service n'utilise ne sont pas créés : ce seraient des orphelins au sens de la règle de
qualité `orphan` (`check_orphans`), et un test vérifie que le plan n'en produit aucun. Un élément
déjà découvert qui n'est plus utilisé n'est pas supprimé : il suit la dérive comme le reste
(marqué manquant, puis retiré).

Chaque liste se termine par `association`. **Le type n'est pas affirmé par la flow** : elle demande
`GET /metamodel/relationships?source=&target=` une fois par paire de types et prend le premier de sa
liste que le métamodèle permet ; aucune règle n'est recopiée. Une paire sans aucun type permis est une
ligne. Les paquets sont créés s'ils manquent, et **un élément de la flow resté à la racine est rangé
à chaque passage** (`package_id` nul, lu par `POST /elements/search`) : un élément qu'une personne a
déplacé a un paquet et n'est pas ramené. Le rangement converge donc d'une nuit à l'autre, même si
celle de la création s'est arrêtée entre la création et le rangement. Un volume anonyme (64 chiffres hexadécimaux) n'est
pas modélisé : c'est du bruit, pas de l'architecture. Un réseau ne porte qu'un `cidr`, le premier de
ses sous-réseaux qui se lit, écrit dans l'orthographe canonique que l'API stocke ; un réseau sans
sous-réseau (`host`, `none`) n'en porte pas.

### Écrire seulement ce qui a changé : lecture, fusion, écriture

La flow ne compare et n'écrit que **ses** clés, par genre (`OWNED`) : `source`, `discovery_key`,
`discovery_kind`, `discovery_environment`, et selon le genre `image_repository`, `image_tag`,
`image_digest`, `source_repository`, `cidr`, `vrf` — plus les trois clés de la dérive. Une clé absente
de l'inventaire est retirée ; une clé qu'une personne a écrite à côté (`owner`, un `vrf` sur un
service) n'est jamais dans ce qui change. `EaClient.patch_properties` relit l'élément, fusionne,
renvoie la carte entière — et **n'envoie rien** si elle est inchangée. Aucune clé « vu pour la dernière
fois » : elle écrirait chaque élément chaque nuit, un événement d'audit chacun, et renverrait en revue
tout élément approuvé. Un second passage sur le même inventaire n'écrit rien.

**La course est acceptée.** Entre la lecture et l'écriture, une personne qui modifie le même élément
perd sa modification : la fenêtre est de l'ordre d'un aller-retour HTTP, une nuit, sur des éléments
qu'on édite rarement. Le correctif propre est un `PATCH` de fusion des propriétés dans l'API
(point ouvert n° 2 du plan), **pas pris dans ce lot**.

### La dérive en deux temps, jamais sur un doute

- Absent d'un environnement `ok` : `discovery_missing_since = J`.
- Toujours absent `PIPELINES_DRIFT_GRACE_DAYS` jours plus tard (2) : `valid_until = J` et
  `discovery_retired_on = aujourd'hui`. Le modèle daté le montre alors comme retiré.
- Revenu : les marques partent ; `valid_until` seulement si `discovery_retired_on` existe. **Un
  `valid_until` posé par une personne n'est jamais défait, ni écrasé** : un élément qu'elle a daté
  reste marqué manquant, pas retiré.
- Environnement `unreachable`, ou qui n'est plus dans l'inventaire : **rien** de ce qui en vient
  n'est touché, un avis le dit. Une image n'est marquée que si aucun environnement n'est en doute —
  ni `unreachable`, ni connu d'EA et absent de la réponse.
- Plus de `PIPELINES_DRIFT_MAX_RATIO` (0,3) des éléments actifs d'un environnement manquants d'un
  coup : aucun n'est marqué, un avis le dit (Colima arrêté sur le mini, le 2026-11-29, est exactement
  ce cas). Un élément qui revient revient quand même.

### Exclusions : ce que le déploiement nomme n'est pas modélisé

Ajouté le 2026-11-30, après le premier jour d'écriture en production. Le Portail lance pour chaque
tâche des conteneurs éphémères — un réseau `portail-svc-tache-<N>-<M>`, un service hors pile
`-/portail-svc-tache-<N>-<M>_db`, un exécuteur hors pile au nom Docker aléatoire (`-/pedantic_napier`)
de l'image `ghcr.io/nicolaslallier/ai-execution`. Deux passages à quelques minutes d'écart ont donné
trois créations et trois marquages « manquant » : chaque tâche aurait laissé trois éléments dans EA.

**`PIPELINES_DISCOVERY_IGNORE`** est une liste de règles **séparées par des virgules** (la forme de
`PIPELINES_FLOWS`, plus lisible dans OpenBao qu'un JSON), chacune `<cible>:<glob>` :

| Cible | Le nom comparé |
|---|---|
| `network:` | le nom du réseau Docker |
| `volume:` | le nom du volume nommé |
| `service:` | `pile/service` tel que la flow le construit, `-` pour un conteneur hors pile |
| `image:` | le dépôt d'image (`image_repository`) ; **un service de cette image est exclu en entier** |

- Un glob se compare par `fnmatch.fnmatchcase` : sensible à la casse, sur le nom entier, **jamais une
  expression régulière**. La valeur vient du déploiement, pas d'un utilisateur.
- **Lue strictement au démarrage du worker** (`Settings`) : une cible inconnue, un glob vide, un élément
  vide (deux virgules, une virgule au bout) ou un blanc dans un glob arrête le démarrage en nommant la
  variable. `vault-render-env.sh` applique la même règle au rendu, comme pour `PIPELINES_FLOWS` : une
  liste mal écrite arrête le Deploy avant Portainer, et rien n'est écrit.
- **Défaut vide** : rien n'est exclu. La pile déclare `${PIPELINES_DISCOVERY_IGNORE:-}`, rendue de
  `infra/ea` quand le coffre la porte.
- **Un service exclu n'utilise rien** : un réseau ou un volume que seuls des services exclus utilisent
  n'est pas créé (« seul ce qu'un service utilise »), une pile dont tous les services sont exclus non
  plus, ni l'image qu'ils étaient seuls à exécuter. Un réseau exclu n'est pas lié depuis un service gardé.
- **L'artefact porte une ligne `notice:ignored` par règle**, qui compte ce qu'elle a laissé de côté :
  les services (comptés une fois, par la première règle qui les vise, dans l'ordre écrit), les réseaux
  et volumes qu'au moins un service utilisait (le reste n'aurait pas été créé de toute façon). Une règle
  qui ne vise rien le dit (« 0 ») : une faute de frappe dans le coffre se lit dans l'artefact.
- **Un élément déjà dans EA qui devient exclu suit la dérive** : absent de ce que la flow veut, il est
  marqué manquant, puis retiré après la grâce — jamais supprimé. Il compte dans le ratio de suspension :
  six exclus sur 116 éléments actifs de `local` (5 %) sont marqués normalement.

### Jamais de suppression, et un refus est une ligne

`EaClient` n'a aucune méthode de suppression ; `test_ea_discovery.py` lit sa source (aucune méthode
`delete*`/`remove*`, aucun `.delete(`, aucun `DELETE`, aucun `request(` générique). Un refus de l'API
— 403 d'un élément approuvé, 409 `package_frozen`, 409 `duplicate`, 422 IPAM ou de validité — devient
une ligne de l'artefact et le passage continue ; un refus de `GET /metamodel/relationships` aussi,
sur chaque lien de la paire. Une façade illisible (jeton refusé, 5xx, contrat changé) fait échouer le
passage **avant toute écriture**. Une panne de l'API au milieu (un 5xx après les trois essais d'une
tâche) le fait échouer aussi, mais les lignes déjà écrites restent dans l'artefact (elles sont
ajoutées au fil de l'eau). Le rangement est tenté même après une création qui échoue, et chaque
paquet est rangé indépendamment des autres : un rangement qui échoue est une ligne `file` en
`error`, les autres continuent, et le passage échoue ensuite (l'exception d'origine d'abord). Ce qui
reste à la racine — un rangement échoué, un worker tué, une réponse perdue — **est rangé au passage
suivant** : la convergence, pas un `finally`, est ce qui garantit l'arbre. Au passage à blanc, ce
rangement apparaît en ligne `file` `planned`, sans écriture.

### `dry_run`, vrai par défaut

Le paramètre de la flow vaut `True` : un lancement à la main n'écrit rien sans le demander. Le
déploiement planifié prend sa valeur de `PIPELINES_DISCOVERY_DRY_RUN` (défaut `true`), lue au
démarrage du worker : `Served.parameters` du registre devient une fonction des réglages. On lit donc
d'abord l'artefact d'un passage à blanc en production, puis on bascule à `false` dans OpenBao — un
redéploiement, pas un commit. Le passage à blanc lit tout (inventaire, éléments, paquets, métamodèle,
liens existants) et liste chaque création, rangement, mise à jour et lien qu'un vrai passage ferait.

### La pile

- Le worker reçoit `PIPELINES_INVENTORY_URL` (fixée, `https://inventaire.infra.famillelallier.net`),
  `PIPELINES_INVENTORY_TOKEN: ${…:-}` (facultatif : sans lui la pile se déploie, et le registre refuse
  la flow seulement si `PIPELINES_FLOWS` la nomme), `PIPELINES_DISCOVERY_DRY_RUN`,
  `PIPELINES_DRIFT_GRACE_DAYS`, `PIPELINES_DRIFT_MAX_RATIO`, `PIPELINES_DISCOVERY_IGNORE: ${…:-}`
  (vide : rien n'est exclu), et un `extra_hosts`
  `inventaire.infra.famillelallier.net:192.168.2.10` (le NGINX du laptop, certificat de la CA déjà montée).
- `scripts/vault-render-env.sh` rend ces quatre réglages depuis `infra/ea` quand le coffre les porte
  (`EA_OPTIONAL`), et `PIPELINES_FLOWS` aussi : la liste des flows servies se choisit dans le coffre,
  sans commit. Absente du coffre, la pile garde son défaut (`rafraichir-references`) : la fusion ne
  change pas ce que sert la production. `PIPELINES_DISCOVERY_IGNORE` aussi, vérifiée au rendu.
- `PIPELINES_INVENTORY_URL` doit être en `https://` : le jeton est porteur, le client refuse avant de
  l'envoyer.
- **Correctif au passage** : `portainer-stack.sh` nommait chaque variable de la pile dont la valeur
  contredit son défaut `:-`, valeur comprise, dans le journal du Deploy. Un défaut vide (`${VAR:-}`)
  était compté comme un défaut : `EA_EXTERNAL_TOKENS` — et maintenant le jeton d'inventaire — y
  seraient sortis en clair. Une `:-` vide n'est plus lue comme un défaut.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Lire Portainer depuis le worker | Pas de façade à tenir | La clé est root sur les démons ; `/api/stacks` rend tous les secrets | Écartée (Infra, point ouvert n° 1) |
| Identité par nom | Pas de propriété de plus | Un renommage à la main recrée l'élément ; un homonyme manuel serait adopté | Écartée |
| Adopter l'homonyme manuel | Moins de lignes de refus | Écrase une saisie humaine | Écartée |
| Supprimer ce qui disparaît | Modèle « propre » | Emporte liens, documents, boîtes, et l'histoire ; un Docker arrêté viderait le modèle | Écartée : `valid_until` |
| `PATCH` de fusion côté API | Ferme la course | Change l'API, son contrat et ses deux adaptateurs pour un lot de pipeline | Reportée (point ouvert n° 2) |
| Une clé « vu le » | Dit la fraîcheur | Une écriture par élément et par nuit, revue relancée | Écartée |
| Une image par (dépôt, tag) | Le tag sur l'image | Un élément de plus à chaque déploiement, jamais retiré avant la grâce | Écartée : le tag et le digest sont sur le service |
| Re-ranger tout à chaque passage | Arbre toujours net | Défait le rangement d'une personne chaque nuit | Écartée : seul ce qui est à la racine est rangé |
| Exclusions par expression régulière | Plus expressive | Une expression écrite à la main exécutée dans le processus ; un glob suffit aux noms Docker | Écartée : `fnmatchcase` |
| Exclusions en JSON | Une virgule possible dans un motif | Illisible dans OpenBao ; aucun nom Docker ne porte de virgule | Écartée : virgules, comme `PIPELINES_FLOWS` |
| Ne pas compter les exclus dans le ratio | Une exclusion massive retirerait tout d'un coup | Un ratio qui dépend du réglage d'exclusion ; une faute de frappe qui exclut tout retirerait tout | Écartée : une exclusion massive suspend, et le dit |
| Ranger à la création seulement | Une écriture de moins | Un arrêt entre création et rangement laisse l'élément à la racine pour toujours | Écartée : convergence |

## Conséquences

- La couche Technologie d'EA suit le homelab chaque nuit, avec ses dates : `as_of` montre ce qui
  tournait un jour donné, l'analyse d'impact part d'un vrai service.
- **Écarts au plan § 1.5** : l'image ne porte que `image_repository` (et `source_repository`) — le tag
  et le digest sont sur le service, puisqu'une image unique sert plusieurs tags ; les images sont
  rangées dans `Homelab / Découvert`, pas sous un environnement ; une pile porte `source_repository`
  (son URL git) ; le nœud s'appelle `docker @ <env>` pour ne pas heurter un nœud saisi à la main sous
  le nom de la machine.
- Bruit d'audit et de revue borné par « écrire seulement ce qui change » ; à mesurer après une
  semaine. Un élément découvert puis approuvé refusera les mises à jour suivantes (403) : chaque refus
  est une ligne, nuit après nuit, tant qu'il n'est pas rouvert.
- **Les liens ne sont jamais retirés.** Un service qui quitte un réseau garde son association : la
  flow n'écrit que des liens, ne les compare pas. Un lien périmé se retire à la main.
- **Un périmètre de trois éléments actifs ou moins ne peut jamais rien retirer** avec le ratio par
  défaut (0,3) : un seul manquant fait déjà au moins un tiers. Un petit environnement se nettoie à
  la main, ou avec un `PIPELINES_DRIFT_MAX_RATIO` plus large.
- **Un réseau recréé avec le même `cidr`** (nouveau nom, nouvelle clé) bute sur
  `uq_elements_vrf_cidr` tant que l'ancien porte encore ce préfixe : création refusée (409
  `duplicate`), une ligne par nuit, jusqu'à ce que l'ancien soit retiré et son `cidr` effacé à la main.
- **Un environnement réenregistré dans Portainer sous un autre id** change toutes ses clés : la flow
  tente de recréer ses éléments sous les mêmes noms et bute sur les homonymes (409 `duplicate`). Les
  anciens **ne dérivent pas** : leur id n'est plus listé, la portée est `absent` et figée (un avis par
  nuit), et elle gèle aussi la dérive des images (avis `drift_suspended` sur `images`), puisqu'on ne
  sait plus ce que cet environnement utilisait. Réenregistrer un environnement demande un nettoyage à
  la main.
- **Une pile arrêtée dérive** : ses services disparaissent de l'inventaire d'un environnement `ok`,
  comme s'ils étaient retirés. Après la grâce, ils portent `valid_until` ; redémarrée, la pile
  revient et la flow retire ses marques. Une pile arrêtée plus longtemps que la grâce, exprès, se
  lit donc retirée tant qu'elle l'est.
- **Revenir au passage à blanc**, c'est écrire `PIPELINES_DISCOVERY_DRY_RUN=true` dans `infra/ea` et
  redéployer — pas supprimer la clé : `vault-render-env.sh` ne retire pas une ligne que le coffre ne
  porte plus d'un `ea.env` existant, et le Deploy repart de zéro, mais `make app-up` depuis un poste
  garderait l'ancienne valeur.
- **Une exclusion massive suspend la dérive de son environnement.** Des éléments déjà dans EA qui
  deviennent exclus sont des manquants comme les autres : s'ils dépassent `PIPELINES_DRIFT_MAX_RATIO`
  des éléments actifs de l'environnement, rien n'y est marqué (avis `drift_suspended`), nuit après nuit,
  puisque l'exclusion ne s'en va pas. On élargit alors le ratio le temps d'une grâce (marquer, puis
  retirer), puis on le remet — deux redéploiements par OpenBao — ou on date les éléments à la main.
  C'est voulu : une faute de frappe (`service:*`) ne retire pas tout un environnement en deux nuits.
- **L'image d'un service exclu dérive aussi** quand plus aucun service gardé ne l'exécute
  (`image:ghcr.io/nicolaslallier/ai-execution`, rangée dans `Homelab / Découvert`) : marquée, puis
  retirée, sous les mêmes règles que les autres images.
- Changer la carte (un type) est une migration de données : un élément ne change pas de type par
  l'API.
- Le premier passage réel crée de l'ordre d'une centaine d'éléments et leurs liens, un événement
  d'audit chacun.

## Références

- ADR liés : [0020](0020-adressage-ip-en-proprietes-du-graphe.md),
  [0028](0028-pipelines-python-dans-le-depot-ea.md), [0059](0059-temps-de-validite-dans-les-proprietes.md),
  [0074](0074-gel-par-package-et-triggers.md), [0090](0090-le-worker-pipelines-en-production.md)
- Code concerné : `pipelines/src/pipelines/{inventory,discovery_plan,homelab,ea,registry,settings}.py`
- Contrat : `plan-vague4.md` § 1.3 à 1.6 et § 3.2 ; dépôt Infra, `inventory/inventory.py`
