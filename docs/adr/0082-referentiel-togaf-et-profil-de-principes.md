---
titre: Le référentiel TOGAF est un arbre de paquets et un profil, créés par un service idempotent
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/togaf.py, backend/src/ea/services/togaf.py, backend/src/ea/api/togaf.py, backend/src/ea/api/schemas.py, backend/src/ea/api/dependencies.py, backend/src/ea/main.py, backend/src/ea/mcp/server.py, backend/.env.example, frontend/src/features/packages/
---

# 82. Le référentiel TOGAF est un arbre de paquets et un profil, créés par un service idempotent

Date : 2026-11-29
Statut : Proposition

Deuxième lot du programme « EA au standard TOGAF », après les points de vue
([`0081`](0081-points-de-vue-archimate.md)). S'appuie sur les paquets
([`0042`](0042-les-paquets-classement-en-liste-d-adjacence.md)), les profils et stéréotypes
([`0070`](0070-profils-et-stereotypes.md)), la transaction partagée
([`0052`](0052-session-partagee-entre-cas-d-usage.md)) et le gel des sous-arbres publiés
([`0074`](0074-gel-par-package-et-triggers.md)).

## Contexte

Un architecte qui démarre un référentiel TOGAF commence par la même structure : les composants de
l'*Architecture Repository*. Dans EA, il devait créer une douzaine de paquets à la main, en devinant
leurs noms, et il n'avait aucun gabarit pour les deux objets que TOGAF décrit le plus précisément : le
**principe** (nom, énoncé, justification, implications) et la **partie prenante** (préoccupations, et sa
place dans la grille pouvoir / intérêt).

**Source de la nomenclature.** *The TOGAF® Standard, 10th Edition — Introduction and Core Concepts*,
The Open Group, document C220, avril 2022, §3.11 et figure 3-5 (*TOGAF Architecture Repository
Structure*). Le texte liste les huit composants : Architecture Metamodel, Architecture Capability,
Architecture Landscape, **Standards Library**, Reference Library, **Governance Repository**,
Architecture Requirements Repository, Solutions Landscape. TOGAF 10 a renommé deux composants de
TOGAF 9.2 : *Standards Information Base* devient *Standards Library*, *Governance Log* devient
*Governance Repository*. Les trois niveaux du paysage (*Strategic*, *Segment*, *Capability
Architecture*) sont des termes définis du même document (chapitre des définitions). Le site
`pubs.opengroup.org` demande une connexion ; le texte a été lu dans une copie du PDF de C220 (titre,
numéro et date vérifiés dans ses mentions légales), et les descriptions françaises des paquets
paraphrasent ces paragraphes. Le volume *Architecture Content*, qui détaille chaque composant, n'a pas
été lu.

## Décision

**Un cas d'usage, `TogafService.bootstrap(root_name=…)`**, réservé à `ea-editor`, crée en une
transaction l'arbre suivant sous un paquet racine placé au sommet de l'arbre, puis le profil « TOGAF » :

```
<root_name>                          (défaut : Architecture Repository)
├── Architecture Metamodel
├── Architecture Capability
├── Architecture Landscape
│   ├── Strategic Architectures
│   ├── Segment Architectures
│   └── Capability Architectures
├── Standards Library
├── Reference Library
├── Governance Repository
├── Architecture Requirements Repository
└── Solutions Landscape
```

Douze paquets, profondeur 3. **Aucune table, aucune migration** : la tête reste `0023`.

| # | Décision |
|---|---|
| D1 | Un service `services/togaf.py` qui reçoit `PackageService`, `ProfileService` et `ArchitectureService` (pour `transaction()`), jamais un dépôt : le plafond, la profondeur, l'unicité des noms entre frères, les limites des profils, l'audit et le gel s'appliquent sans être recopiés. |
| D2 | La forme de l'arbre et le profil sont des constantes pures de `domain/togaf.py` (`REPOSITORY_TREE`, `PRINCIPLE_STEREOTYPE`, `STAKEHOLDER_STEREOTYPE`, `togaf_profile_document()`), avec deux fonctions pures : `plan_repository` et `missing_stereotypes`. |
| D3 | **Idempotence par planification.** Un paquet existant appartient au squelette s'il a le même parent et la même clé de nom, celle que calcule la base (`PackageService.name_keys`, le `lower()` de PostgreSQL, la règle même de l'index d'unicité). L'existant n'est jamais renommé, déplacé ni re-décrit ; seul ce qui manque est créé. Rejouer l'action répare un arbre élagué. |
| D4 | **Une seule transaction** pour l'arbre et le profil (`ArchitectureService.transaction()`) : un refus à mi-chemin ne laisse ni paquet, ni profil, ni événement d'audit. Le plafond de 2 000 paquets est jugé avant la première écriture. |
| D5 | Le profil est créé par ce service, **pas par une migration** : un profil est une donnée d'utilisateur, auditée, plafonnée à 50, modifiable et supprimable ; une migration l'écrirait sans appelant ni audit et devrait recopier sa définition. Pas de création au démarrage non plus (elle ressusciterait un profil supprimé). |
| D6 | Un profil nommé « TOGAF » existant reçoit les stéréotypes livrés qui lui manquent **par nom** ; un stéréotype présent n'est jamais comparé ni modifié. |
| D7 | Une seule action fait les deux ; la réponse dit ce qui a été créé et ce qui existait. |
| D8 | `POST /togaf/repository`, corps `{ "root_name": PackageName }` (défaut `Architecture Repository`), réponse **200** `TogafRepositoryRead` : `root_id`, `packages: [{id, path, created}]` (parents d'abord), `profile: {id, created, stereotypes_added}`. 200 et non 201 : le second appel ne crée rien. |
| D9 | La racine est au sommet de l'arbre ; pas de `parent_id`. |
| D10 | Pas de `dry_run` : écriture additive, bornée à douze paquets et un profil, entièrement décrite par la réponse. |
| D11 | Noms des paquets en anglais (termes de TOGAF 10), descriptions en français. **Un nom n'est jamais changé** dans `REPOSITORY_TREE` : l'appariement se fait par nom, un renommage créerait un doublon au prochain appel. |
| D12 | « Principe TOGAF » sur `principle` : `statement`, `rationale`, `implications`, libres et requis. « Partie prenante TOGAF » sur `stakeholder` : `concerns` (libre, requis), `power` et `interest` (énumérations `low` / `medium` / `high`, facultatives). Clés sans préfixe, comme le veut `0070`. |
| D13 | Aucune règle de qualité nouvelle : le réglage existant `EA_QUALITY_REQUIRED` (`0057`) suffit, voir plus bas. |
| D14 | Un bouton « Référentiel TOGAF » dans le gestionnaire de paquets du catalogue (éditeur seulement), avec le nom de la racine, le résumé de la réponse et un lien vers `/profils`. |
| D15 | Outil MCP `create_togaf_repository(root_name)`, le 81ᵉ, annoté lecture-écriture, **non destructif et idempotent** (`EDITS`) ; un dix-huitième fournisseur, `get_togaf`, dans `build_mcp_server`. |
| D16 | Aucune erreur nouvelle : `DuplicatePackageError` (course), `TooManyPackagesError`, `ProfileLimitError`, `PackageFrozenError` remontent telles quelles, avec leur ligne existante de `_STATUS`. |

**Le plafond de 500 caractères est gardé.** Chaque valeur de propriété est limitée à
`MAX_PROPERTY_VALUE_LENGTH` (500, `0070`). C'est assez pour un énoncé et une justification, juste pour
des implications ; l'aide de `implications` le dit et renvoie à la documentation de l'élément
(20 000 caractères) ou à un document markdown attaché pour un texte plus long.

**Réglage de qualité recommandé.** Pour qu'un principe sans énoncé ni justification soit signalé par
la règle `missing_property` :

```
EA_QUALITY_REQUIRED={"principle": ["statement", "rationale"]}
```

Il vaut pour tout `principle`, étiqueté ou non. La PR ne l'active pas en production : c'est un réglage
de déploiement, et la pile (`deploy/ea.stack.yml`) ne transmet pas encore `EA_QUALITY_REQUIRED` au
conteneur ; l'activer, c'est ajouter la variable à la pile et à ses valeurs, puis redéployer. Il est
documenté dans `backend/.env.example`.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Méthode sur `PackageService` | Un service de moins | Il devrait connaître `ProfileService` | Écartée |
| Tout refuser si la racine existe | Simple | Aucune réparation possible d'un arbre élagué | Écartée |
| Une transaction par paquet | Moins de verrous tenus | Arbre à moitié créé après un 409 | Écartée |
| Profil semé par une migration `0024` | Présent partout | Écrit sans appelant ni audit, recopie la définition, `downgrade` sans sens si le profil est appliqué | Écartée |
| Noms TOGAF 9.2 (*Standards Information Base*, *Governance Log*) | Plus répandus dans les guides | Ce ne sont plus les termes de la norme en vigueur ; l'appariement par nom rendrait un renommage coûteux | Écartée |
| Noms traduits en français | Cohérent avec l'interface | Plus de correspondance avec le texte de TOGAF | Écartée |
| `dry_run` par défaut | Prudence | Cérémonie pour une écriture additive et bornée | Écartée |
| Règle générique sur les propriétés `required` d'un stéréotype | Précise, par étiquette | Demande de décorer chaque élément de ses stéréotypes dans l'analyse | Reportée (suite) |

## Conséquences

- **Course entre deux appels simultanés** : le second reçoit `409 duplicate` sur un nom de paquet et
  rien n'est écrit ; le rejouer réussit. Acceptée.
- **Sous une racine publiée**, créer ce qui manque est un `409 package_frozen` (le trigger de `0074`),
  et rien n'est écrit ; si rien ne manque, l'appel réussit sans écrire.
- **Un nom du squelette ne change plus** : passer à une future nomenclature demandera de renommer
  l'existant par une action explicite, pas en éditant `REPOSITORY_TREE`.
- **Hors de ce lot** : les sous-arbres de la Reference Library (*Foundation*, *Common Systems*,
  *Industry*, *Organization-Specific*), de la Standards Library et du Governance Repository ; la règle
  générique `missing_required` promise par `0070` ; l'activation de `EA_QUALITY_REQUIRED` en production.
- **Baselines et échanges** : une baseline non bornée ne capture pas l'arbre des paquets, et les
  étiquettes de stéréotype ne sont ni exportées ni restaurées (`0047`, `0070`). Inchangé.
- **Les doubles en mémoire ne défont pas** un paquet ni un profil quand la transaction partagée recule :
  le « tout ou rien » est prouvé par `tests/integration/test_togaf_bootstrap.py`, contre PostgreSQL.
- **Source non intégralement vérifiée** : seule l'*Introduction and Core Concepts* (C220) a été lue ;
  les descriptions des paquets sont à relire sur le volume *Architecture Content* quand il sera accessible.
- **Amendement — le réglage passe par la pile** : `deploy/ea.stack.yml` transmet à l'API
  `EA_QUALITY_REQUIRED` (défaut `{}`, rien d'exigé — une chaîne vide, `Settings` la refuse) et
  `EA_APPROVAL_SEPARATION` (défaut `true`), jamais en `:?`, pour qu'un coffre qui ne les porte pas
  encore déploie quand même. `scripts/vault-render-env.sh` les rend depuis OpenBao (`infra/env`, mêmes
  clés) quand ils y sont, une valeur objet écrite en JSON sur une ligne. Valeur recommandée :
  `{"principle":["statement","rationale"]}` ; `EA_APPROVAL_SEPARATION=false` pour un seul
  approbateur, chaque approbation étant alors journalisée `separation_disabled`. L'activation reste
  une écriture dans le coffre, hors de ce dépôt.

## Références

- ADR liés : [0042](0042-les-paquets-classement-en-liste-d-adjacence.md),
  [0047](0047-baselines-en-copie-normalisee.md), [0052](0052-session-partagee-entre-cas-d-usage.md),
  [0057](0057-controles-de-qualite-du-modele.md), [0070](0070-profils-et-stereotypes.md),
  [0074](0074-gel-par-package-et-triggers.md), [0081](0081-points-de-vue-archimate.md)
- Source : *The TOGAF® Standard, 10th Edition — Introduction and Core Concepts*, The Open Group, C220,
  avril 2022, §3.11, figure 3-5
- Code concerné : `backend/src/ea/domain/togaf.py`, `backend/src/ea/services/togaf.py`,
  `backend/src/ea/api/togaf.py`, `frontend/src/features/packages/PackageManager.vue`
