---
titre: Le radar technologique, la carte de capacités et le portefeuille TIME sont lus dans les propriétés
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/analytics.py, backend/src/ea/domain/portfolio.py, backend/src/ea/domain/togaf.py, backend/src/ea/services/analysis.py, backend/src/ea/api/analysis.py, backend/src/ea/api/schemas.py, backend/src/ea/mcp/server.py, frontend/src/lib/{radarLayout,capabilityMapLayout,quadrantLayout,analysisScope}.ts, frontend/src/features/{standards,capabilities,portfolio}/, frontend/src/components/ScopePicker.vue, frontend/src/router/sections.ts
---

# 85. Le radar technologique, la carte de capacités et le portefeuille TIME sont lus dans les propriétés

Date : 2026-11-29
Statut : Proposition

Lot 6 du programme « EA au standard TOGAF » (vague 3). S'appuie sur la lecture des propriétés
([`0058`](0058-lecture-des-proprietes-pour-l-analyse.md)), les analyses calculées à la demande
([`0056`](0056-matrice-de-relations.md), [`0057`](0057-controles-de-qualite-du-modele.md)), la
traçabilité des exigences, dont il reprend la règle du marqueur
([`0067`](0067-exigences-et-tracabilite.md)), les profils et stéréotypes
([`0070`](0070-profils-et-stereotypes.md)) et le profil « TOGAF »
([`0082`](0082-referentiel-togaf-et-profil-de-principes.md)).

## Contexte

TOGAF 10 range dans la *Standards Library* de l'*Architecture Repository* les normes auxquelles une
architecture doit se conformer, avec leur cycle de vie (la *Standards Information Base*, SIB), et
fonde la planification sur les capacités (*Capability-Based Planning*) : la maturité de chaque capacité
aujourd'hui, celle visée, et l'écart. Le portefeuille applicatif se lit, lui, sur la grille TIME de
Gartner (Tolerate, Invest, Migrate, Eliminate) que les comités d'architecture utilisent.

EA avait le squelette du référentiel ([`0082`](0082-referentiel-togaf-et-profil-de-principes.md)) mais
aucune de ces trois lectures : un architecte comptait à la main.

## Décision

**Trois lectures calculées à la demande, sans table ni migration**, dans `domain/portfolio.py` (pur),
servies par trois méthodes de `AnalysisService` et trois routes `GET /analytics/technology-radar`,
`/analytics/capability-map`, `/analytics/application-portfolio`, et trois outils MCP en lecture seule
(`get_technology_radar`, `get_capability_map`, `get_application_portfolio` : 84 outils).

### Six clés de propriétés, lues par `ANALYTIC_PROPERTIES`

| Clé | Porté par | Valeurs |
|---|---|---|
| `standard_status` | élément de la couche technologie | `emerging`, `standard`, `contained`, `retired` |
| `maturity_current`, `maturity_target` | `capability` | `0` … `5` |
| `business_fit`, `technical_fit` | `application_component` | `1` … `5` |
| `time_decision` | `application_component`, facultative | `tolerate`, `invest`, `migrate`, `eliminate` |

Les six sont `ORDERED` : une maturité est un rang entier, `read_rank` les lit (casse et blancs ignorés),
le tableau de bord les groupe, et la règle `unreadable_property` du contrôle qualité signale `3,5` ou
`adopt` sans une ligne de plus. Les vocabulaires sont des tuples de `analytics.py`, importés par
`portfolio.py` et par le profil — jamais réécrits.

**Valeurs en anglais.** Contrairement à `lifecycle` et `risk` (français, ADR 0058), ces valeurs sont
stockées en anglais, comme `req_status` (ADR 0067) : ce sont les termes de TOGAF et de Gartner, que l'on
cherche dans les normes, et le SPA les traduit dans des tables de libellés (`STATUS_LABELS`,
`QUADRANT_LABELS`), comme `LAYER_LABELS`. Le contraste est assumé : changer `lifecycle` serait une
migration de données sans bénéfice.

**`standard_status`, pas `lifecycle`.** `lifecycle` dit l'état de l'élément (planifié … retiré) ; un
standard « contained » peut être « en production ». Deux sens sous une clé auraient rendu les deux
lectures fausses.

### Les règles sont du serveur

- **Radar.** Un élément de la couche technologie portant `standard_status` est un point ; son anneau est
  le rang du statut (0, `emerging`, au centre : l'anneau suit le cycle de vie du standard) ; son secteur
  est son **type d'élément**, ou `standard_category` quand elle est écrite (texte libre, tronqué de ses
  blancs, groupé sans tenir compte de la casse, `casefold`, nommé par la première graphie rencontrée).
  La clé d'un secteur est qualifiée par son genre — `type:artifact`, `category:artifact` — pour qu'une
  catégorie écrite comme un type ne fusionne pas avec lui ; le SPA affiche `name`. Les secteurs de type
  viennent d'abord, dans l'ordre du métamodèle, puis les catégories par ordre alphabétique.
- **Capacités.** L'enfant d'une capacité est une capacité qu'elle compose ou agrège (la source est le
  tout). Une capacité à deux parents est rangée sous le premier par nom ; une boucle est coupée au lien
  qui la fermerait (aucun nœud n'est perdu ni dessiné deux fois). `gap = target − current` ; un écart
  négatif est compté dans `regressions` et montré, jamais masqué.
- **TIME.** `FIT_THRESHOLD = 3`, déclaré une fois dans le domaine et renvoyé dans la réponse
  (`threshold`) : une adéquation de 3 ou plus est « bonne ». Technique bonne et métier faible :
  *tolerate* ; les deux bonnes : *invest* ; métier bon et technique faible : *migrate* ; les deux
  faibles : *eliminate*. Le quadrant est **calculé** ; `time_decision` est la décision **saisie** d'un
  comité, et un désaccord est rendu (`diverges`) plutôt que tranché.
- **Couleur.** Le `level` 0..4 vient de `rank_level` (statut, maturité, écart positif) ; le SPA associe
  un niveau à une teinte et imprime toujours la valeur.

### Le marqueur est la clé, pas le stéréotype

Comme `test_result` (ADR 0067), les lectures ne joignent jamais `element_stereotypes` : un élément
sans la clé est compté (`unclassified`, `unscored`), une valeur illisible est nommée (`unreadable`),
jamais ignorée. Les analyses ne dépendent pas des tables de profils.

### Le profil « TOGAF » porte la saisie

Six stéréotypes s'ajoutent au profil, par `TogafService.bootstrap`, qui n'ajoute que ceux absents par
nom (idempotent, aucune migration ; un profil déjà semé par la vague 1 les reçoit au prochain appel) :
« Capacité évaluée » (`capability`), « Application du portefeuille » (`application_component`), et
« Standard technologique » décliné en quatre — un stéréotype n'a qu'un type de base (ADR 0070) :
`system_software`, `technology_service`, `artifact`, `technology_interface`. Leurs propriétés sont des
`enum` **construites à partir des tuples du domaine**, et un test les tient égales
(`test_the_togaf_profile_declares_the_vocabularies_the_analyses_read`) : un élément stéréotypé refuse
`maturity_current = 6` à l'écriture, ce que `ANALYTIC_PROPERTIES` seul ne fait pas.

### Bornes : refus, jamais coupe

`MAX_RADAR_BLIPS = 300`, `MAX_CAPABILITIES = 500`, `MAX_PORTFOLIO_APPLICATIONS = 500`,
`MAX_CAPABILITY_LINKS = 2000`, déclarées dans le domaine. Chaque lecture lit **un au-delà** de son
plafond (une `LIMIT` SQL) et refuse au-dessus : `422 scope_too_large`, « restreignez à un paquet ». Un
radar des 300 premiers standards se lirait comme la bibliothèque entière. Un plafond ne compte que ce
qu'il borne : un point du radar (un statut non blanc et lisible, `is_standard`), un lien qui fait un
enfant (composition, agrégation). Ce qui est lu pour les trouver est borné par les plafonds des analyses
(`max_elements` pour les porteurs de la clé, `max_links` pour les liens entre capacités), lus un au-delà
eux aussi. Le radar sans périmètre lit les seuls porteurs de la clé (`PropertyOp.EXISTS`) et **compte**
les éléments technologiques (`count_elements`) pour `unclassified`, sans les charger. Sous un périmètre (paquet ou requête
enregistrée, jamais les deux), `_scope` borne déjà à `max_elements`. Les trois prennent une place de
l'admission des analyses (`429 analysis_busy`) et calculent hors de la boucle d'événements.

### Trois écrans SVG dessinés à la main

`/analyse/radar-technologique`, `/analyse/capacites`, `/analyse/portefeuille`, groupe *Analyse*. La
géométrie est pure et déterministe (`lib/radarLayout.ts`, `lib/capabilityMapLayout.ts`,
`lib/quadrantLayout.ts`) : l'angle d'un point suit son rang dans sa case, deux points ne se recouvrent
jamais ; la grille TIME a 25 cases, chacune avec son compte et ses applications. L'état est dans l'URL :
`?package=` ou `?query=` (`lib/analysisScope.ts`, `components/ScopePicker.vue`), `?vue=` (actuelle,
cible, écart) et `?case=` (la case ouverte). Chaque chargement passe par `useLatestRequest()`.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Une lecture `NUMBER` bornée 0..5 pour la maturité | `3,5` serait un nombre | Étendre `Reading`, le SQL de `grouped` et la règle qualité pour refuser `3,5` | Écarté : un rang suffit |
| Réutiliser `lifecycle` pour le statut d'un standard | Une clé de moins | Deux sens sous une clé | Écarté |
| Stocker seulement T/I/M/E | Simple | Pas de vue en grille, quatre tas ; la décision d'un comité n'est pas une arithmétique | Écarté : quadrant calculé **et** décision saisie |
| Joindre `element_stereotypes` pour trouver les éléments | Le stéréotype « marque » l'élément | L'analyse dépendrait des tables de profils ; un élément importé sans stéréotype disparaîtrait | Écarté (comme ADR 0067) |
| Un `PortfolioService` | Isolé | Un fournisseur MCP de plus et une entrée de `test_service_guards` pour trois lectures | Écarté : trois méthodes de `AnalysisService` |
| Une requête d'agrégation SQL dédiée | Moins de lignes lues | Les trois vues nomment les éléments un par un : un `GROUP BY` ne suffit pas | Écarté |
| Une bibliothèque de graphiques | Moins de géométrie à écrire | ADR requis, dépendance ; un radar et une grille se dessinent en SVG | Écarté |
| Secteurs par `standard_category` obligatoire | Plus parlant | Une saisie de plus pour chaque standard | Écarté : le type par défaut, la catégorie en surcharge facultative |
| Migration de données pour ajouter les stéréotypes | Le profil complet sans appel | Le profil est semé par un service, pas une migration (ADR 0082) | Écarté : `bootstrap` les ajoute |

## Conséquences

- **Aucune table, aucune migration.** Les six clés vivent dans `properties` ; un `PATCH` qui remplace la
  carte les efface comme toute propriété.
- Le **double de test** `InMemoryRepository` honore désormais les filtres de type, de couche et de
  présence de clé (`EXISTS` / `ABSENT`) qu'il ignorait ; la suite d'intégration
  (`test_portfolio_store.py`) prouve que le SQL sélectionne ce que les fonctions pures attendent.
- Un changement de vocabulaire d'un stéréotype n'est pas rétroactif (ADR 0070) : des valeurs déjà
  écrites restent, et deviennent illisibles si elles sortent de `ANALYTIC_PROPERTIES`, signalées par le
  contrôle qualité.
- Le seuil TIME (≥ 3 sur 1..5) est une convention ; une autre échelle (0..10, un seuil médian calculé)
  serait un nouvel ADR, et changerait `FIT_SCALE` et le profil ensemble.

### Suites (hors de ce lot)

- **`as_of`** : aucune des trois lectures ne le prend ; la carte de capacités « à la date d'un
  plateau » (ADR 0060, 0061) serait un lot à part.
- **Tendance** : rien n'est stocké (ADR 0058) ; la maturité d'hier se lit en comparant à une baseline.
- **Gabarits de livrables** : une section « standards », « capacités » ou « portefeuille » des rapports
  TOGAF appellerait les fonctions pures de `domain/portfolio.py`.

## Références

- ADR liés : [0058](0058-lecture-des-proprietes-pour-l-analyse.md),
  [0067](0067-exigences-et-tracabilite.md), [0070](0070-profils-et-stereotypes.md),
  [0082](0082-referentiel-togaf-et-profil-de-principes.md)
- Code concerné : `backend/src/ea/domain/portfolio.py`, `backend/src/ea/services/analysis.py`,
  `backend/src/ea/domain/togaf.py`, `frontend/src/features/{standards,capabilities,portfolio}/`
- *The TOGAF® Standard, 10th Edition* — *Architecture Content* (Standards Information Base) et
  *Capability-Based Planning* ; Gartner, *TIME model* pour la rationalisation du portefeuille.
