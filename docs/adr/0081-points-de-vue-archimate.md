---
titre: Les points de vue ArchiMate 3.2 (annexe C), et un diagramme qui en déclare un s'y tient
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/archimate/viewpoints.py, backend/src/ea/domain/diagrams.py, backend/src/ea/domain/quality.py, backend/src/ea/domain/errors.py, backend/src/ea/domain/ports.py, backend/src/ea/services/diagrams.py, backend/src/ea/services/templates.py, backend/src/ea/services/analysis.py, backend/src/ea/repositories/architecture_store.py, backend/src/ea/repositories/diagram_store.py, backend/src/ea/db/models/diagram.py, backend/migrations/versions/0023_diagram_viewpoint.py, backend/src/ea/api/metamodel.py, backend/src/ea/api/diagrams.py, backend/src/ea/api/diagram_templates.py, backend/src/ea/api/schemas.py, backend/src/ea/api/errors.py, backend/src/ea/mcp/server.py, frontend/src/features/metamodel/, frontend/src/features/diagrams/
---

# 81. Les points de vue ArchiMate 3.2 (annexe C), et un diagramme qui en déclare un s'y tient

Date : 2026-11-29
Statut : Proposition

Premier lot du programme « EA au standard TOGAF ». Complète [`0005`](0005-archimate-3-2-comme-metamodele.md)
(le métamodèle) et [`0031`](0031-diagrammes-enregistres.md) / [`0069`](0069-objets-de-vue-notes-groupes-et-trace.md)
(les diagrammes).

## Contexte

EA connaît les 61 types d'éléments et les 11 relations d'ArchiMate 3.2, mais pas ses **points de vue**
(*viewpoints*, annexe C de la norme). Un diagramme est aujourd'hui une sélection libre : rien ne dit pour
qui il est fait ni ce qu'il doit montrer, et une « vue d'organisation » peut contenir un nœud technique sans
que personne ne le voie. TOGAF demande que chaque vue réponde aux préoccupations d'une partie prenante à
travers un point de vue nommé ; c'est la première brique d'un référentiel qui se dit conforme.

**Source.** Le PDF de l'Open Group demande une connexion (redirection vers `identity.opengroup.org`) et n'a
pas pu être lu. La bibliothèque vient donc de l'implémentation de référence de fait, Archi :
`com.archimatetool.model/model/viewpoints.xml` (licence MIT), dernier changement au commit
`4e1dbf4ef15a5a68d577e78d50aa55d56e104b38` (2022-09-19), ses groupes (`$BusinessElements$`, etc.) développés
avec `ArchimateModelUtils`, dont les listes par couche correspondent exactement à `Layer` d'EA. Le
`defaultList` de `Viewpoint.java` (jonction et regroupement) est repris tel quel.

## Décision

**La bibliothèque est une donnée du domaine, pas une table.** `domain/archimate/viewpoints.py` déclare
`ViewpointId` (25 valeurs), `ViewpointCategory` (7), la dataclass gelée `Viewpoint` et `VIEWPOINTS`. Il y a
**25** points de vue, et non 24 comme le plan l'annonçait : `application_structure` manquait au plan. Les
identifiants sont ceux d'Archi en snake_case (`implementation_deployment`, `capability`, `resource`,
`implementation_migration`), pas ceux du plan (`implementation_and_deployment`, `capability_map`, …).
**Un identifiant n'est jamais renommé ni retiré** : c'est une valeur de colonne, et la changer est une
migration de données.

**`junction` et `grouping` sont admis partout** (`ALWAYS_PERMITTED`), comme dans Archi ; `location` ne l'est
que là où le xml d'Archi le liste. `layered` ne liste aucun concept et admet donc les 61 types.

**Un écart volontaire à Archi : `implementation_deployment`.** Le `viewpoints.xml` d'Archi (au commit cité
comme sur `master`) omet `node`, `device`, `communication_network` et `technology_collaboration` de ce point de
vue, que l'annexe C liste. Un point de vue de *déploiement* qui refuse un nœud est inutilisable ; ces quatre
types y sont donc ajoutés, et le code le dit en commentaire. `technology_usage` reste tel qu'Archi le donne.

**Les listes de types sont figées par un test-table.** `tests/unit/archimate/test_viewpoints.py`
(`EXPECTED_ELEMENT_TYPES`) écrit en littéral les types de chacun des 25 points de vue, ceux d'Archi
développés, plus l'écart ci-dessus commenté. Changer ce qu'un point de vue admet, c'est changer ce que les
diagrammes acceptent : cela se fait exprès, avec sa raison, ou pas du tout.

**Les 11 relations restent permises dans chaque point de vue.** L'annexe C restreint les éléments, pas les
relations ; le champ `relationship_types` existe pour qu'une restriction future ne change pas de forme, et ce
chemin est testé avec un point de vue fabriqué pour le test.

Les décisions de conception, numérotées comme dans le plan :

| # | Décision |
|---|---|
| D1 | Bibliothèque dans `domain/archimate/viewpoints.py`, réexportée par `domain/archimate/__init__.py`. |
| D2 | Identifiants stables à jamais ; lire un id inconnu lève, ce qui révèle une erreur de livraison. |
| D3 | `relationship_types` vaut les 11 types en v1. |
| D4 | `permitted_element_types` ajoute jonction et regroupement ; `permits_element` et `permits_relationship` sont les deux seuls juges. |
| D5 | `GET /metamodel/viewpoints` (toute la liste) et un paramètre `viewpoint` optionnel sur `GET /metamodel/relationships` ; `MetamodelRead` n'est pas alourdi. |
| D6 | `ViewpointRead.element_types` est la liste **effective**, dans l'ordre de `ElementType` ; la SPA la passe telle quelle à `GET /elements`. |
| D7 | Colonne `diagrams.viewpoint VARCHAR(64) NULL`, sans `CHECK` ni enum SQL (migration `0023`), comme `base_type` dans `0070`. |
| D8 | Déclarer ou changer le point de vue d'un diagramme peuplé est accepté (`PATCH`, absent ≠ `null`), sans toucher `revision`. |
| D9 | `PUT /layout` refuse les boîtes **ajoutées** hors point de vue (comparées aux boîtes stockées) ; une boîte déjà là reste et se déplace. |
| D10 | Une relation dont le type est hors point de vue n'est pas listée à l'ouverture, et sa route est refusée ; `POST /relationships` ne regarde aucun diagramme. |
| D11 | Une vue générée prend un point de vue ; vivante, ses membres et ses liens sont filtrés à l'ouverture, au gel et dans le diff de source. Le plafond de 500 reste jugé sur la source entière. |
| D12 | Instancier un modèle de diagramme prend un point de vue ; les types des emplacements sont jugés **avant** la transaction. |
| D13 | `ViewpointViolationError` → `422 outside_viewpoint` ; le message nomme le point de vue, les types refusés et leur nombre, jamais un nom d'élément. |
| D14 | `DiagramRead` porte `viewpoint` et `outside_viewpoint_element_ids` (calculé par le service) ; `DiagramSummaryRead` porte `viewpoint`. |
| D15 | Huitième règle de qualité `outside_viewpoint` (WARNING), un constat par (boîte, diagramme), `fix_hint` = `/diagrammes?diagram=<id>`. |
| D16 | Lecture bornée `boxes_under_viewpoint` (diagrammes déclarés et non vivants), lue une ligne au-delà de `MAX_QUALITY_PLACEMENTS = 50 000`, sinon `scope_too_large`. |
| D17 | Le contrôle de `replace_layout` est fait dans le service, hors du verrou de ligne. |

**Le gel ne demande rien de neuf** : le trigger `diagrams_frozen` de `0020` couvre déjà toute la ligne, donc
changer le point de vue d'un diagramme sous un paquet publié est un `409 package_frozen` (test d'intégration
à l'appui).

**Côté agent**, un outil de lecture `list_viewpoints` (le 80ᵉ) et un paramètre `viewpoint` sur
`create_generated_diagram` et `instantiate_diagram_template`. **Côté SPA**, la section Métamodèle lit un point
de vue sous `?viewpoint=` (parties prenantes, préoccupations, types admis) ; le constructeur de diagrammes
offre le choix à un éditeur (barre d'outils, nouvelle vue, assistant de modèle), restreint la palette et le
choix de relation, et encadre en rouge les boîtes que l'API liste hors point de vue. `VIEWPOINT_LABELS` est
une table de traduction, pas une règle.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Table `viewpoints` | Éditable sans livraison | Une seconde vérité à migrer pour une donnée que la norme fige | Écartée |
| Enum PostgreSQL sur la colonne | Refus en base | Fige la bibliothèque dans le schéma ; chaque ajout devient une migration DDL | Écartée |
| Refuser le `PATCH` tant qu'une boîte est hors point de vue | Diagramme toujours conforme | Rend le point de vue impossible à déclarer sur un diagramme existant ; la règle de qualité n'aurait rien à dire | Écartée |
| Contrôler toute la scène à chaque sauvegarde | Simple | Bloque toute édition d'un diagramme non conforme | Écartée |
| Faire avancer `revision` au `PATCH` du point de vue | Ferme la course D17 | Casse « la SPA envoie la révision lue avec la scène » (`0069`) | Écartée |
| Calculer « hors point de vue » dans la SPA | Un champ de moins | Une règle recopiée en TypeScript (`0012`) | Écartée |

## Conséquences

- **Parties prenantes et préoccupations écrites sans accès au PDF.** Le xml d'Archi ne les porte pas ;
  elles ont été rédigées de mémoire d'après la norme, en anglais, et sont **à relire** sur l'annexe C dès que
  le PDF est accessible. Les listes de types, elles, sont transcrites d'Archi (commit `4e1dbf4e`), figées par
  le test-table, avec le seul écart de `implementation_deployment` décrit plus haut ; elles n'ont pas non plus
  été confrontées au PDF.
- **Précaution de retour arrière.** `ViewpointId(valeur)` lève sur une valeur inconnue (D2), à la lecture
  d'un diagramme comme dans la règle de qualité. Revenir à une version qui ne connaît pas un identifiant
  stocké, ou qui ne connaît pas la colonne alors que des diagrammes en portent, casse la lecture de ces
  diagrammes. Avant un retour arrière sous `0023`, effacer les points de vue (`UPDATE diagrams SET
  viewpoint = NULL`) ou redescendre la migration ; jamais retirer un identifiant de `ViewpointId`.
- **Course acceptée (D17)** : une sauvegarde qui croise un `PATCH` du point de vue peut poser une boîte que le
  nouveau point de vue n'admet pas. La règle `outside_viewpoint` est le filet.
- **Les baselines ne capturent pas le point de vue** d'un diagramme (seulement ses boîtes) : une restauration
  ne le rétablit pas et ne vérifie pas que les boîtes restaurées lui sont conformes ; là encore la règle de
  qualité signale l'écart. Lot suivant.
- **Les modèles de diagrammes ne mémorisent pas de point de vue** : il se choisit à l'instanciation. Le
  stocker changerait le format JSON des modèles et ses plafonds. Lot suivant.
- **Échanges** : l'attribut `viewpoint` de `<view>` du format ArchiMate Exchange n'est ni exporté ni importé.
  Lot suivant recommandé, puisque l'identifiant d'Archi est justement celui de ce format.
- **Le rendu statique** (`diagram_render.py`, `/view`) et les rapports n'affichent pas le point de vue.
- **Longueur d'URL** : la palette envoie un `element_type` par type admis, jusqu'à 61 pour `layered` (environ
  2 Ko de requête), sous les limites par défaut de NGINX ; à surveiller.
- **Un identifiant mal choisi coûte une migration de données** : c'est pourquoi ce sont ceux d'Archi, déjà
  employés par le format d'échange.

## Références

- ADR liés : [0005](0005-archimate-3-2-comme-metamodele.md), [0012](0012-ecran-du-metamodele.md),
  [0031](0031-diagrammes-enregistres.md), [0057](0057-controles-de-qualite-du-modele.md),
  [0069](0069-objets-de-vue-notes-groupes-et-trace.md), [0071](0071-vues-generees-vivantes-ou-figees.md), [0072](0072-modeles-de-diagrammes.md), [0070](0070-profils-et-stereotypes.md),
  [0074](0074-gel-par-package-et-triggers.md)
- Source : Archi, `com.archimatetool.model/model/viewpoints.xml`, commit `4e1dbf4e` (MIT)
- Code concerné : `backend/src/ea/domain/archimate/viewpoints.py`, `backend/src/ea/services/diagrams.py`,
  `backend/migrations/versions/0023_diagram_viewpoint.py`
