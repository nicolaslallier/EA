# TOGAF 10 — cadre de process d'architecture

TOGAF 10 est ici le **process de gestion d'un projet d'architecture** que le
référentiel EA va servir, pas un outil de modélisation : EA *stocke* le modèle
(ArchiMate 3.2, voir [adr/0005](../adr/0005-archimate-3-2-comme-metamodele.md))
et *répond* aux analyses d'impact ; TOGAF décrit **comment un tel modèle est
produit, révisé et gouverné**.

## L'ADM — le cycle que pilote un engagement

L'ADM (*Architecture Development Method*) est un cycle : une **phase préliminaire**, les
**phases A à H**, et la **gestion des exigences** au centre, ouverte tant que le projet vit. Dans
EA, un projet qui le parcourt est un **engagement** (section *Engagements ADM*, `/engagements`,
[adr/0083](../adr/0083-engagements-adm.md)) : un périmètre (un package), des parties prenantes,
des principes, et un tableau des phases.

| Phase | Intention | Livrables attendus pour la terminer |
|---|---|---|
| **Préliminaire** | Préparer l'organisation : principes, cadre, gouvernance | — (les principes sont des éléments rattachés) |
| **A — Vision d'architecture** | Portée, parties prenantes, valeur visée, accord pour avancer | Vision d'architecture, Énoncé de travail (acceptés) |
| **B — Architecture métier** | Base de référence et cible, écarts | Document de définition, Spécification des exigences (présents) |
| **C — Systèmes d'information** | Données et applications : référence, cible, écarts | Idem B |
| **D — Architecture technologique** | Technologie : référence, cible, écarts | Idem B |
| **E — Opportunités et solutions** | Regrouper les écarts en lots de travail, premières transitions | Feuille de route d'architecture (présente) |
| **F — Planification de la migration** | Ordonner les transitions, coûts, valeur | Feuille de route, Plan de mise en œuvre et de migration, ADD, ARS (acceptés) |
| **G — Gouvernance de la mise en œuvre** | Contrat avec les projets, conformité | Contrat d'architecture (accepté) — l'approbateur termine G |
| **H — Gestion du changement** | Décider ce qui relance un cycle | — |
| **Gestion des exigences** | Tenir les exigences pendant tout le cycle | Spécification des exigences (présente), vérifiée à la clôture |

Ce tableau est `EXPECTATIONS` dans `domain/adm.py`, servi par `GET /adm/catalogue` ; il est
**à relire contre le texte de TOGAF 10** avant que l'ADR 0083 soit accepté. Les phases ne sont
pas une séquence imposée : plusieurs peuvent être en cours, une phase démarrée hors de l'ordre
est signalée, une phase terminée se redémarre en itération suivante.

**Un livrable est un élément ArchiMate** (`deliverable`, ou `contract` pour le contrat), rattaché
à l'engagement ; il est *accepté* quand l'élément est approuvé ([adr/0084](../adr/0084-un-livrable-togaf-est-un-element.md)).
Un livrable qui ne s'applique pas se **dispense avec un motif**, qui reste.

## Gouvernance

- Les décisions structurantes (nouveau *bounded context*, changement de stockage,
  évolution de l'auth, une entrée dans `_EXTRA_ALLOWED`) **ouvrent un ADR** dans
  [`../adr/`](../adr/). C'est la *governance* en mode *repository* : on ne
  réécrive pas l'historique, on supersedé.
- Clore un engagement, le rouvrir et terminer la phase G demandent le rôle
  `ea-approver` ; le reste, `ea-editor`.
- Les *impact analyses* du référentiel ([`../README.md`](../README.md),
  section *L'API*) sont le mécanisme concret d'une question « qu'est-ce qui
  dépend de X ? » posée en phase H : un parcours de longueur bornée,
  `MAX_TRAVERSAL_DEPTH = 10`.

## Correspondance avec les artefacts EA déjà existants

| Sortie TOGAF 10 | Équivalent EA actuel | Références |
|---|---|---|
| Architecture Vision | Le graphe d'architecture dans PostgreSQL (ensemble des éléments et liens) | [adr/0033](../adr/0033-postgresql-seul-pour-le-graphe.md) |
| Architecture de cible | L'ensemble des `Element` typés ArchiMate 3.2 | [adr/0005](../adr/0005-archimate-3-2-comme-metamodele.md) |
| Analyse d'impact | Route `GET /elements/{id}/impact` | [`../README.md`](../README.md), section *L'API* |
| Architecture Repository | Un arbre de paquets créé par `POST /togaf/repository` (ou l'outil MCP `create_togaf_repository`), et le profil « TOGAF » | [adr/0082](../adr/0082-referentiel-togaf-et-profil-de-principes.md) |
| Principes et parties prenantes | Les stéréotypes « Principe TOGAF » (`principle`) et « Partie prenante TOGAF » (`stakeholder`) | [adr/0082](../adr/0082-referentiel-togaf-et-profil-de-principes.md) |
| Points de vue | Les 25 points de vue d'ArchiMate 3.2 (annexe C) | [adr/0081](../adr/0081-points-de-vue-archimate.md) |
| Registre de décisions | `docs/adr/` | — |
| Projet d'architecture (cycle ADM) | Un engagement : phases, itérations, livrables, dispenses | [adr/0083](../adr/0083-engagements-adm.md) |
| Livrables (vision, ADD, ARS, feuille de route, contrat…) | Des éléments `deliverable` / `contract`, leur revue faisant foi | [adr/0084](../adr/0084-un-livrable-togaf-est-un-element.md) |
| Plan de transition | Plateaux, écarts et feuille de route | [adr/0061](../adr/0061-plateaux-ecart-et-feuille-de-route.md) |
| Documents des livrables (Vision, ADD, ARS, plan de migration) | Quatre gabarits de rapport `togaf-*` sur un paquet, en HTML, PDF ou DOCX, téléchargés ou déposés sous `reports/` | [adr/0088](../adr/0088-gabarits-de-livrables-togaf.md) |
| Revues de conformité, dérogations, contrats | Revues aux six niveaux, registre des dérogations datées, contrats lus sur les éléments `contract` | [adr/0086](../adr/0086-revues-de-conformite-et-derogations.md) |
| Demandes de changement (phase H) | Classées, décidées, conseillent sans agir | [adr/0087](../adr/0087-demandes-de-changement-phase-h.md) |

## À écrire ici au fil de l'eau

- `artefacts.md` : catalogue des artefacts TOGAF 10 et, pour chacun, le type
  ArchiMate le plus proche (à valider par ADR).
- `governance.md` : qui valide quoi, comment une décision d'architecture
  traverse le comité et atterrit dans l'ADR.

En attendant, la seule décision stable est celle-ci : **TOGAF 10 décrit le
process, ArchiMate 3.2 décrit le contenu, PostgreSQL le stocke ; les trois sont
orthogonaux et ne se recopient pas.**
