---
titre: Les livrables TOGAF sont des gabarits de rapport sur un paquet — de nouvelles sections, aucun nouveau bloc
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/reports.py, backend/src/ea/domain/timeline.py, backend/src/ea/services/timeline.py, backend/src/ea/domain/togaf_reports.py, backend/src/ea/domain/report_templates.py, backend/src/ea/services/reports.py, backend/src/ea/main.py, backend/src/ea/api/schemas.py, backend/src/ea/mcp/server.py, frontend/src/features/reports/
---

# 88. Les livrables TOGAF sont des gabarits de rapport sur un paquet — de nouvelles sections, aucun nouveau bloc

Date : 2026-11-29
Statut : Proposition

Lot 5a du programme « EA au standard TOGAF » (vague 3). S'appuie sur la génération de rapports
([`0062`](0062-generation-de-documents.md)), les points de vue
([`0081`](0081-points-de-vue-archimate.md)), la traçabilité des exigences
([`0067`](0067-exigences-et-tracabilite.md)), les plateaux et écarts
([`0061`](0061-plateaux-ecart-et-feuille-de-route.md)) et la liste des livrables d'un engagement
([`0084`](0084-un-livrable-togaf-est-un-element.md)), dont il reprend les noms
(`DeliverableKind`).

## Contexte

Un engagement ADM attend des livrables : la Vision d'architecture (phase A), le Document de
définition d'architecture et la Spécification des exigences (B à D), le Plan de mise en œuvre et de
migration (F). EA en tient le contenu — parties prenantes, buts, principes, éléments par couche,
exigences et leur couverture, plateaux — mais le seul document qu'il savait produire d'un paquet
était un inventaire. Un architecte recopiait le modèle dans un traitement de texte, et la copie
vieillissait dès la modification suivante.

## Décision

1. **Quatre gabarits intégrés de plus, sur un paquet** : `togaf-architecture-vision`,
   `togaf-architecture-definition`, `togaf-requirements-specification`, `togaf-migration-plan`
   (`domain/togaf_reports.py`). Ils restent du code, comme les deux premiers (ADR 0062, point 2) :
   un livrable TOGAF a une structure normée, pas besoin d'une table de gabarits éditables.
   `ReportTemplate` gagne `family` (`general` | `togaf`) et `deliverable_kind` (le `DeliverableKind`
   de l'ADR 0084, `null` pour un gabarit général). `GET /report-templates` et `list_report_templates`
   les rendent : la SPA groupe la liste par famille et ne restate aucun gabarit. La bibliothèque est
   un module à part, `domain/report_templates.py` (`BUILT_IN_TEMPLATES`, `template_by_id`), parce
   que `reports.py` ne peut pas importer `togaf_reports.py`, qui l'importe.
2. **De nouvelles sections, aucun nouveau bloc.** `CatalogueSection` (les éléments du paquet de
   certains types ou couches, avec les colonnes `valid_from` / `valid_until` au besoin),
   `MatrixSection` (deux ensembles disjoints de types), `CoverageSection` (synthèse, liste,
   traçabilité ou écarts), `PlateausSection` (les plateaux dans l'ordre, ou ce qui change entre deux
   consécutifs) ; `DiagramSection` gagne un titre et un filtre facultatif par point de vue (la
   Vision ne dessine que les diagrammes qui déclarent un point de vue de motivation ou de
   stratégie). Toutes produisent des `Heading`, `Paragraph` et `Table` : HTML, PDF et DOCX n'ont
   pas changé d'une ligne.
3. **Une matrice trop large change de forme, elle n'est jamais coupée.** Grille tant que chaque axe
   tient dans `MAX_REPORT_MATRIX_AXIS` (30) ; au-delà, les mêmes liens en liste (Source, Relation,
   Cible), précédés d'une phrase qui le dit. Une case nomme toutes les relations entre la ligne et la
   colonne, « ← » marquant celles qui vont de la colonne vers la ligne.
4. **Le texte narratif vient du modèle, pas d'un nouveau stockage** (P5-2). L'introduction reprend
   la description du paquet ; chaque chapitre, les descriptions de ses éléments ; le Document de
   définition, les documents attachés (`DocumentsSection`). Un chapitre sans contenu imprime
   « Aucun … » : le document montre ce qui manque au modèle, il ne l'invente pas.
5. **La couverture du document est la vraie couverture, filtrée** (P5-5). `ReportService` appelle
   `RequirementService.coverage()` sur le modèle entier, puis `coverage_within` garde les traces
   dont l'exigence est dans le paquet : une exigence réalisée par un élément d'un autre paquet n'est
   pas un écart, et sa conception est nommée. Calculée sur le seul paquet, elle apparaîtrait à tort
   comme un écart. **Double admission, assumée** : la couverture prend une place de l'admission des
   analyses (2 par appelant) en plus de la place de rapport (1 par appelant) ; un appelant qui a
   déjà deux analyses en vol reçoit `429 analysis_busy` sur son rapport, un refus et jamais une
   attente (`test_a_caller_with_two_analyses_in_flight_is_refused_its_coverage`). Les deux places
   sont prises l'une après l'autre, jamais en attente l'une de l'autre : pas d'interblocage.
6. **Au plus `MAX_REPORT_PLATEAUS` (6) plateaux**, comptés sur les éléments du paquet déjà lus,
   avant la première comparaison ; au-delà, `report_too_large` (« report on a sub-package »). Ils
   sont rangés comme `sort_plateaus` les range et comparés deux à deux, dans l'ordre, par
   `TimelineService.plateau_gap` (qui prend lui aussi une place des analyses, le temps d'une
   comparaison). Un plateau supprimé pendant la construction est toléré comme un document : la
   paire qui le nomme n'est pas comparée. Les éléments `gap` dessinés entre deux plateaux sont
   lus un au-delà de `MAX_GAPS_LISTED` (100) : au-delà, les 100 premiers par nom sont listés et le
   chapitre le dit (`gaps_truncated`, aussi rendu par `GET /plateaus/gap` et `gap_between`) — une liste d'écarts
   tronquée n'empêche pas de lire le plan, la refuser priverait le livrable de tout le reste. Le plan de migration donne les lots de travail et livrables en tableau : la
   feuille de route reste dessinée par la SPA (`lib/roadmapLayout.ts`), pas une seconde fois côté
   serveur.
7. **Chaque lecture ajoutée est vérifiée contre le délai** de 30 s (`_within_time` après la
   couverture et après chaque comparaison), et un gabarit qui demande une lecture que ce
   déploiement ne sert pas (pas de `RequirementService` ou de `TimelineService`) est refusé
   (`422 unsupported_subject`) avant toute lecture.
8. **Tous les plafonds de l'ADR 0062 restent, inchangés** (P5-1) : 500 éléments, 2 000 relations,
   20 diagrammes, 1 000 boîtes, 2 MiB de documents, 8 MiB de texte, 12 000 nœuds, 30 s. Un document
   qui les dépasse est refusé (`report_too_large`) et le message dit « report on a sub-package » ;
   pas de rapport asynchrone. C'est pourquoi le Document de définition porte des matrices et des
   catalogues, et non la liste complète des relations de l'inventaire.
   **Un gabarit qui ne dessine pas** (`needs_diagrams` faux : la Spécification des exigences, le
   Plan de migration) ne compte ni n'ouvre les diagrammes du paquet : 21 diagrammes n'y sont pas un
   refus.
   **La couverture a ses propres plafonds, sur le modèle entier** (ADR 0067) : 5 000 exigences et
   20 000 réalisations. Au-delà, un gabarit qui imprime la couverture (Vision, Spécification des
   exigences) est refusé (`report_too_large`) **même pour un petit paquet**, et le message le dit
   sans conseiller un sous-paquet, qui n'y changerait rien : il faut un gabarit sans couverture.
9. **Ce que le Document de définition ne montre pas** : la couche motivation hors des principes
   (parties prenantes, pilotes, buts, exigences : la Vision et la Spécification), la couche
   implémentation et migration hors des plateaux (lots de travail, livrables, événements
   d'implémentation : le Plan de migration), et les éléments `location` et `grouping`, d'aucune
   couche. Ils restent dans ses diagrammes et ses documents.
10. **Le DOCX n'a pas de figure** (P5-3, ADR 0062 point 9) : l'introduction de chaque gabarit TOGAF
   le dit (« La version Word ne porte pas les dessins des diagrammes »), et chaque figure y devient
   la note qui renvoie au HTML ou au PDF.
11. **Le sujet `query` reste non servi** (P5-6), et le sujet `engagement`, le dépôt d'un rapport
    comme livrable d'une phase et le gabarit `togaf-compliance-assessment` sont le lot 5b, qui
    attend les tables de l'engagement.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Un bloc `Matrix` (ou `Toc`) dans le modèle neutre | Rendu dédié | Trois sérialiseurs à étendre et à garder égaux, pour ce qu'un tableau donne déjà | Écarté |
| Couper une matrice à 30 lignes | Taille garantie | Une matrice partielle se lit comme complète | Écarté : elle devient une liste |
| Refuser tout le document pour une matrice de 31 lignes | Simple | Un paquet ordinaire n'aurait plus de Document de définition | Écarté |
| Couverture calculée sur le seul paquet (`compute_coverage` des éléments lus) | Une lecture de moins, pas de seconde admission | Une exigence réalisée depuis un autre paquet apparaît comme un écart : faux dans un livrable | Écarté |
| Des champs de texte libre par livrable | Un vrai texte narratif | Une table et un éditeur de plus, et un texte qui diverge du modèle | Écarté ; à rouvrir si l'engagement porte un texte |
| Rapport asynchrone pour lever les plafonds | Des paquets plus gros | Un ordonnanceur et un stockage d'état, que l'ADR 0062 a repoussés | Écarté : on rapporte sur un sous-paquet |
| Dessiner la feuille de route côté serveur | Une figure dans le plan de migration | Un second dessin à côté de `lib/roadmapLayout.ts` | Écarté |

## Conséquences

- Six gabarits listés au lieu de deux ; l'OpenAPI gagne `family` et `deliverable_kind` sur
  `ReportTemplateRead` (client régénéré). Aucun outil MCP de plus : `list_report_templates` et
  `generate_report` suffisent, et les `INSTRUCTIONS` disent quand rapporter sur un sous-paquet.
- Aucune table, aucune migration.
- Un rapport TOGAF fait au plus six lectures de plus que l'inventaire (la couverture, puis au
  plus cinq comparaisons de plateaux), chacune bornée par les plafonds de son service
  (5 000 exigences, 20 000 réalisations, 5 000 membres par plateau) : au-delà, la lecture est
  refusée (`scope_too_large`), jamais coupée.
- Un Document de définition sur un paquet proche des plafonds reste sous les 12 000 nœuds tant que
  ses documents attachés sont courts ; des matrices en liste (au-delà de 30 par axe) et de longs
  documents peuvent le faire refuser : on rapporte alors sur un sous-paquet.
- Le temps et la mémoire du PDF d'un Document de définition près du plafond de nœuds ne sont pas
  remesurés ici (pas de Pango sur la machine qui a écrit ce changement ; la CI le rend) : l'ADR 0062
  donne ~3 s et ~300 Mo pour le pire cas admis, que des tableaux de matrices ne changent pas en
  nature.

## Références

- ADR liés : [0061](0061-plateaux-ecart-et-feuille-de-route.md), [0062](0062-generation-de-documents.md),
  [0067](0067-exigences-et-tracabilite.md), [0081](0081-points-de-vue-archimate.md),
  [0083](0083-engagements-adm.md), [0084](0084-un-livrable-togaf-est-un-element.md)
- Code concerné : `backend/src/ea/domain/togaf_reports.py`, `backend/src/ea/domain/reports.py`,
  `backend/src/ea/domain/report_templates.py`, `backend/src/ea/services/reports.py`,
  `frontend/src/features/reports/ReportDialog.vue`
