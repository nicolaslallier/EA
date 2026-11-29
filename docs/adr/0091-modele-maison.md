---
titre: La maison est un modèle, et le dépôt n'en garde que la structure
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/analytics.py, backend/src/ea/domain/archimate/rules.py, docs/modeles/maison/, backend/tests/unit/test_modele_maison.py, backend/tests/integration/test_modele_maison_import.py, frontend/src/features/dashboard/
---

# 91. La maison est un modèle, et le dépôt n'en garde que la structure

Date : 2026-11-29
Statut : Proposition

Lot 10 du programme « EA au standard TOGAF » (vague 4). Amende la lecture des propriétés
([`0058`](0058-lecture-des-proprietes-pour-l-analyse.md)), comme l'a fait
[`0085`](0085-standards-capacites-et-portefeuille-lus-dans-les-proprietes.md). S'appuie sur
l'import par *Échanges* ([`0050`](0050-echanges-formats-collision-et-rejet-par-ligne.md),
[`0054`](0054-echanges-vues-paquets-et-perimetres.md)), les profils
([`0070`](0070-profils-et-stereotypes.md)), les modèles de diagramme
([`0072`](0072-modeles-de-diagrammes.md)) et les points de vue
([`0081`](0081-points-de-vue-archimate.md)).

## Contexte

EA modélise le homelab et les dépôts ; la raison d'être de ces outils — la vie du foyer, ses
objectifs, ce qui les sert — n'y est pas. La modéliser en ArchiMate relie un objectif personnel
(« la santé ») à la capacité qui le sert (« l'alimentation ») et à l'application qui la porte (le
chef cuisinier), et le tableau de bord peut alors dire où en sont les objectifs.

Deux tensions. Ces données sont **personnelles**, et le dépôt est **public**. Et EA n'a **pas de
droit de lecture par paquet** : tout jeton valide du realm `ea` lit tout (`require_caller`,
ADR 0032), donc `Maison` est lisible par chaque compte, par LibreChat, Jarvis, le Portail, et par
toute session Claude Code branchée sur `/mcp` — c'est-à-dire envoyable à un modèle infonuagique.

## Décision

**Le dépôt ne porte que la structure, sous `docs/modeles/maison/`.** Les vraies valeurs se
saisissent dans EA, donc dans PostgreSQL, jamais dans un fichier versionné :

| Fichier | Contenu |
|---|---|
| `motivation/*.csv` | une partie prenante générique, cinq moteurs, cinq objectifs (`goal_status=à démarrer`, `progress=0`), cinq résultats, trois principes avec `statement` et `rationale` |
| `strategie/*.csv` | huit capacités, cinq plans d'action |
| `profil-maison.json` | le profil « Maison » (`POST /profiles/import`) |
| `modele-de-diagramme.json` | le modèle « Maison — réalisation des objectifs » (`POST /diagram-templates`) |
| `LISEZMOI.md` | le pas à pas : paquets, import, profil, modèle, matrice, tableau de bord |

**Un test garde la règle** (`test_modele_maison.py`) : il refuse **tout chiffre** dans le jeu —
identifiants, noms, descriptions, documentations, clés et valeurs de propriété, des éléments comme
des liens — sauf `progress=0` ; aucune date ; aucun chiffre dans les textes, clés et valeurs
permises du profil et du modèle (hors l'échelle de `progress` et les couleurs). Un chiffre n'est
qu'une partie du risque — un prénom n'en contient pas — d'où un **gel** : la liste exacte des
fichiers du dossier et le SHA-256 de chacun sont épinglés dans le test (`FROZEN`). Toute
modification du dossier passe donc par une mise à jour visible de ce test, relue en revue.

**L'import passe par *Échanges*, en CSV de style Archi, sans flow.** C'est un chargement unique,
relu par un humain, simulé puis confirmé (ADR 0050) : l'écran existe pour cela, une flow serait
du code à maintenir pour un geste fait une fois. Le CSV n'a pas de dossiers ; l'import range ses
nouveaux éléments dans le **paquet cible** (`target_package_id`, ADR 0054). D'où **deux jeux** :
`motivation/` dans `Maison / Motivation`, puis `strategie/` dans `Maison / Stratégie`. Les liens
du second jeu nomment des éléments du premier par leur identifiant de fichier, que l'import
retrouve dans la propriété `source_id` posée au premier passage. Un second import des mêmes
fichiers ne crée rien (constaté sur PostgreSQL, `test_modele_maison_import.py`). Les quatre
paquets se créent à la main : quatre clics, et un import ne crée de paquets que d'un fichier XML.

**Aucun `application_component` dans le jeu.** Les dépôts arrivent par le lot 8 ; les recréer
heurterait `element_name_unique_per_type`. Les liens application → capacité (`realization`) se
posent dans la matrice ([`0056`](0056-matrice-de-relations.md)), chacun jugé par le métamodèle.

**La chaîne de liens est celle que le métamodèle permet, vérifiée par un test** contre
`permitted_relationships`, jamais affirmée de mémoire :

| Source | Lien | Cible |
|---|---|---|
| `stakeholder` | `association` | `driver` |
| `driver` | `influence` | `goal` |
| `outcome` | `realization` | `goal` |
| `course_of_action` | `realization` | `outcome` |
| `capability` | `realization` | `course_of_action` |
| `capability` | `realization` | `principle` |
| `application_component` | `realization` | `capability` (matrice, hors jeu) |

Chaque principe est réalisé par la capacité qui l'incarne : aucun élément du jeu n'est orphelin
(règle `orphan`).

### Une capacité réalise un plan d'action : trois paires dans `_EXTRA_ALLOWED`

Les règles générales de `domain/archimate/rules.py` (une approximation par familles de la matrice
de l'Annexe B) refusaient `capability` —`realization`→ `course_of_action`. La source de référence
le permet : `com.archimatetool.model/model/relationships.xml` d'Archi (MIT, la source des points de
vue de l'ADR 0081), lu au commit `9826e95b764aa1072ddb54b0e5b36835ec5a9bef`, lettres de
`relationships-keys.xml` (`f` flux, `o` association, `r` réalisation, `t` déclenchement, `v`
service) :

| Source → cible | Archi 3.2 | EA avant ce lot |
|---|---|---|
| `Capability` → `CourseOfAction` | `fortv` | agrégation, association, composition, flux, service, déclenchement |
| `Resource` → `CourseOfAction` | `fortv` | affectation, association, service |
| `ValueStream` → `CourseOfAction` | `fortv` | agrégation, association, composition, flux, service, déclenchement |
| `CourseOfAction` → `Capability` | `fotv` | agrégation, association, composition, flux, service, déclenchement |

Les trois réalisations sont ajoutées à `_EXTRA_ALLOWED`, avec leur test
(`TestTheStrategyRealizesACourseOfAction`). Le jeu utilise donc le lien canonique :
**une capacité réalise le plan d'action qui la mobilise**. L'agrégation entre plan d'action et
capacité, que les règles d'EA permettent mais qu'Archi ne connaît pas, n'est plus utilisée, et un
test refuse toute agrégation ou composition dans le jeu.

**Écarts relevés, non corrigés ici.** À l'inverse, EA permet sur ces paires ce qu'Archi ne permet
pas : agrégation et composition entre capacité, chaîne de valeur et plan d'action (dans les deux
sens), affectation d'une ressource à un plan d'action. Les retirer changerait ce que l'API accepte
pour des liens peut-être déjà enregistrés : c'est une décision à part, qui mérite une comparaison
complète des 3 721 cellules avec `relationships.xml` plutôt qu'un correctif au cas par cas.

**Deux propriétés d'analyse de plus dans `ANALYTIC_PROPERTIES`**, à côté des six de l'ADR 0085 :

| Clé | Lecture | Valeurs |
|---|---|---|
| `goal_status` | ordonnée (`GOAL_STATUSES`) | `à démarrer`, `en cours`, `à risque`, `atteint` — en français, comme `lifecycle` |
| `progress` | nombre | un pourcentage ; la lecture accepte tout nombre |

Le plan demandait de tolérer les accents ; le comportement retenu est celui de `lifecycle`, que le
lot ne change pas : la casse et les blancs sont ignorés, les accents comparés (`a risque` est
illisible, comme le serait `retire` pour `lifecycle`). Une valeur inconnue va dans le seau `__invalid__` ; une `progress` illisible
(`20 %`) est comptée `unreadable` et signalée par `unreadable_property`, jamais ignorée. SQL et la
référence pure sont tenus égaux par un test d'intégration. Le schéma OpenAPI n'énumère pas ces
clés : rien à régénérer.

**Le profil dit la forme attendue.** Stéréotype « Objectif personnel » sur `goal` : `goal_status`
(obligatoire, l'énumération est `GOAL_STATUSES`, tenue égale par test), `progress` (obligatoire,
de 0 à 100 par pas de cinq), `domain` (facultatif, les cinq moteurs). **L'échéance n'y est pas** :
`valid_until` est une clé réservée par les conventions du modèle (ADR 0059), qu'un stéréotype ne
peut pas redéclarer ; elle reste la propriété ordinaire que la feuille de route lit déjà.

**Le modèle de diagramme s'instancie sous le point de vue `layered`.** C'est le seul des 25 qui
admette ses huit types. `goal_realization` (prévu par le plan) refuse la partie prenante, le
moteur, la capacité, le plan d'action et l'application ; `capability` refuse le plan d'action et
la motivation. Un test vérifie que `layered` admet chaque emplacement. Les deux autres restent
utiles pour une vue partielle.

**Le tableau de bord gagne deux questions préréglées**, de simples liens qui écrivent la
question dans l'URL (ADR 0058) en gardant le jour de lecture (`?asof=`) : « Statut des objectifs
(goal_status), par paquet » (`by=package&cols=property:goal_status`) et « Moyenne de progress, par
paquet et par statut » (même grille, `metric=avg&property=progress`). Les libellés ne promettent
aucun filtre : tout le catalogue est compté, et `Maison / Motivation` est une ligne de
`by=package`, faute de filtre de paquet dans l'écran. La SPA n'ajoute que des libellés.

### Confidentialité (point ouvert 5 du programme)

La limite est consignée : **tout compte du realm lit `Maison`.** La réponse retenue tient en deux
mesures : des **intitulés peu sensibles**, que le LISEZMOI demande d'écrire comme s'ils passaient
chez un modèle infonuagique ; et, au lot 9, la **liste blanche d'outils MCP côté consommateurs**
(Jarvis, Portail, orchestre), qui borne ce qu'un agent tiers peut demander. Un droit de lecture
par paquet est une suite possible — un lot à part, avec un ADR d'authentification — **pas un
engagement** de ce lot.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Une flow `semer-maison` | rejouable | du code et un déploiement pour un geste unique ; contourne la relecture de la simulation | écartée |
| Un seul jeu CSV dans `Maison` | un import | tout atterrit à la racine, à reclasser à la main | écartée |
| Exchange XML avec dossiers | crée les paquets | moins lisible et moins éditable à la main que trois CSV ; le CSV est ce que demande le lot | écartée |
| `EA_QUALITY_REQUIRED` gagne `goal` → `goal_status`, `progress` | l'oubli serait signalé | changement de la prod, à décider par Nicolas ; le profil refuse déjà l'oubli sur un objectif stéréotypé | proposée, non appliquée |
| Maturité des capacités posée à `0` dans le jeu | carte de capacités remplie | une maturité inventée est une fausse réponse | écartée : `unscored` dit la vérité |

## Conséquences

- Le dépôt public ne contient aucune donnée du foyer ; le test refuse tout chiffre et fige le
  contenu du dossier : rien n'y entre sans une modification relue du test. Il ne protège pas EA
  lui-même : ce qui est saisi dans `Maison` est lu par tout le realm.
- Importer dans le désordre (stratégie avant motivation) se voit à la simulation : huit liens
  `unknown_end`. Le LISEZMOI fixe l'ordre.
- La SPA ne sait pas importer un modèle de diagramme depuis un fichier : il passe par
  `POST /diagram-templates`. Un bouton d'import est une petite suite possible.
- Une règle de qualité sur les objectifs reste à décider (`EA_QUALITY_REQUIRED`).

## Références

- ADR liés : [0050](0050-echanges-formats-collision-et-rejet-par-ligne.md), [0054](0054-echanges-vues-paquets-et-perimetres.md),
  [0058](0058-lecture-des-proprietes-pour-l-analyse.md), [0059](0059-temps-de-validite-dans-les-proprietes.md),
  [0070](0070-profils-et-stereotypes.md), [0072](0072-modeles-de-diagrammes.md),
  [0081](0081-points-de-vue-archimate.md),
  [0085](0085-standards-capacites-et-portefeuille-lus-dans-les-proprietes.md)
- Code concerné : `backend/src/ea/domain/analytics.py`, `docs/modeles/maison/`,
  `frontend/src/features/dashboard/presentation.ts`
