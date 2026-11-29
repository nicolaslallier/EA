---
titre: Un engagement ADM est une ligne à part, qui gouverne un sous-arbre sans en faire partie
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/adm.py, backend/src/ea/services/engagements.py, backend/src/ea/repositories/engagement_store.py, backend/src/ea/api/engagements.py, backend/src/ea/api/schemas.py, backend/src/ea/api/errors.py, backend/src/ea/mcp/server.py, backend/src/ea/db/models/engagement.py, backend/migrations/versions/0024_adm_engagements.py, frontend/src/features/engagements/
---

# 83. Un engagement ADM est une ligne à part, qui gouverne un sous-arbre sans en faire partie

Date : 2026-11-29
Statut : Proposition

## Contexte

Le référentiel TOGAF ([0082](0082-referentiel-togaf-et-profil-de-principes.md)) range le
modèle ; rien ne dit encore **comment un projet d'architecture le fait avancer**. TOGAF le
décrit par l'ADM : une phase préliminaire, les phases A à H, et la gestion des exigences au
centre du cercle. Chaque phase rend des livrables ; une phase « terminée » qui n'a rien rendu ne
dit rien.

Le dépôt a déjà presque tout ce qu'il faut pour un livrable (un élément, ses documents, sa revue
— voir [0084](0084-un-livrable-togaf-est-un-element.md)) ; il lui manque l'objet qui porte les
phases, leurs itérations, le périmètre et les gens. Un `work_package` ArchiMate ne le peut pas :
ses `properties` sont des chaînes ([0058](0058-lecture-des-proprietes-pour-l-analyse.md)), sans
contrainte, sans verrou, sans machine à états.

## Décision

**Un engagement est une ligne de `adm_engagements`**, avec trois tables qui en dépendent
(migration `0024`) : `adm_phase_runs`, `adm_engagement_elements`, `adm_deliverables`. Les règles
sont dans `domain/adm.py`, pur ; `EngagementService` les applique sous le verrou de la ligne de
l'engagement (`SELECT … FOR UPDATE`), dans la transaction qui écrit, avec l'événement d'audit.

| # | Décision | Pourquoi |
|---|---|---|
| D1 | Une table, pas un élément | Un cycle de vie, des itérations, une révision optimiste : rien de cela ne tient dans `properties` |
| D2 | **« Non démarrée » n'est pas stockée** : une ligne de `adm_phase_runs` par (phase, itération) dès qu'une phase est démarrée ou passée | Pas de dix lignes semées à la création, pas de second exemplaire du catalogue des phases |
| D3 | Les transitions sont une table pure (`plan_phase_transition`, `plan_engagement_transition`), jugée sur l'état relu sous le verrou | Le modèle de `guard_element_write` ([0048](0048-approbation-et-verrouillage-des-elements.md)) |
| D4 | **L'ordre des phases est un conseil** : plusieurs phases en cours à la fois (B, C, D ensemble) ; démarrer D avant B allume `out_of_order` dans la lecture, jamais un refus | L'ADM s'adapte ; un outil plus strict que la méthode se contourne |
| D5 | Redémarrer une phase terminée ou passée ouvre l'itération suivante ; plafond `MAX_PHASE_ITERATIONS = 20` | L'historique des passages reste, avec qui et quand |
| D6 | **La gestion des exigences est continue** : ouverte par l'activation (et la réouverture), terminée par la clôture, jamais démarrée, terminée ni passée à la main | C'est le centre du cercle |
| D7 | **Terminer une phase est un point de contrôle** (O1) : `422 phase_incomplete`, `missing` dans l'enveloppe, tant qu'un livrable attendu n'atteint pas son minimum (`present` ou `accepted`) ou n'est pas **dispensé avec un motif stocké**. Passer la phase reste possible et tracé. **Clore** termine la gestion des exigences : il passe par le même contrôle | Sans seuil, « terminée » ne dit rien ; une dispense est un acte, pas un oubli |
| D8 | Le catalogue (`Phase`, `DeliverableKind`, `EXPECTATIONS`, `EVIDENCE_TYPES`) est dans le domaine et servi par `GET /adm/catalogue` (et `describe_adm`) ; le SPA n'en tient aucune copie | Même règle que le métamodèle ([0012](0012-ecran-du-metamodele.md)) |
| D9 | **Périmètre = un package** (`scope_package_id`, `ON DELETE RESTRICT`, `409 package_in_engagement`). Le sous-arbre n'est jamais recopié | Une liste d'éléments stockée serait fausse au premier rangement |
| D10 | Un lien **facultatif** vers un élément `work_package` (`work_package_id`, `ON DELETE SET NULL`) (O4) | Placer l'engagement sur la feuille de route ([0061](0061-plateaux-ecart-et-feuille-de-route.md)) sans en faire un élément |
| D11 | Parties prenantes et principes : `adm_engagement_elements(engagement_id, element_id, role)`, le type (`stakeholder`, `principle`) vérifié par le service ; **le stéréotype « Principe TOGAF » n'est pas exigé** (O5) | Un lien d'engagement n'est pas un fait ArchiMate |
| D12 | **Aucun trigger de gel** sur les quatre tables ; elles sont exemptées, avec leur raison, dans `test_no_table_that_hangs_from_the_model_is_left_unguarded` | Un engagement gouverne le modèle, il n'en fait pas partie : publier le périmètre ([0074](0074-gel-par-package-et-triggers.md)) est une étape du projet, qui doit encore avancer après |
| D13 | `revision` optimiste : chaque écriture présente `expected_revision`, sinon `409 engagement_stale` | Deux architectes sur le même tableau |
| D14 | **Clore, rouvrir, terminer G et annuler un engagement actif exigent `ea-approver`** (O3) ; le reste, `ea-editor` — annuler un brouillon compris. Annuler un engagement actif est irréversible et ouvre sa suppression : c'est une approbation. Le domaine dit lequel (`needs_approver`, selon le statut pour `cancel`) ; le service a deux portes (`transition`/`advance_phase` pour l'éditeur, `govern`/`approve_phase` pour l'approbateur) et rejuge le statut sous le verrou ; les adaptateurs choisissent par `needs_approver` (l'API relit le statut avant un `cancel`) | Le test AST des gardes exige que la première instruction d'une méthode publique dise *un* rôle |
| D15 | Les engagements **ne sont ni capturés par une baseline ni exportés** par les Échanges | Comme les documents et l'arbre des packages ([0047](0047-baselines-en-copie-normalisee.md)) : une restauration réécrirait l'histoire d'un projet |

### Les attendus par phase (O2) — **à relire contre le texte de TOGAF 10**

| Phase | Attendu (minimum) |
|---|---|
| Préliminaire | rien du catalogue (les principes sont rattachés par D11) |
| A | Vision d'architecture, Énoncé de travail d'architecture (`accepted`) |
| B, C, D | Document de définition de l'architecture, Spécification des exigences (`present`) |
| E | Feuille de route d'architecture (`present`) |
| F | Feuille de route, Plan de mise en œuvre et de migration, ADD, ARS (`accepted`) |
| G | Contrat d'architecture (`accepted`) |
| H | rien de bloquant |
| Gestion des exigences | Spécification des exigences (`present`) — vérifiée à la clôture |

Ce tableau suit la lecture des sorties de phase de TOGAF 9.2 et 10 faite pour le plan ; **le
texte de la norme n'a pas été consulté** pendant l'écriture. Il est à relire avant que l'ADR
passe à *Accepté*. Le changer est une modification de `EXPECTATIONS` et de ses tests, sans
migration.

### Ce qui s'écarte du plan

- La liste paginée est `limit`/`offset`, comme `/elements`, pas un curseur : on ne prévoit pas
  des milliers d'engagements.
- Les refus d'état (engagement clos, phase déjà en cours) réutilisent `409 invalid_transition`
  de la revue plutôt qu'un code nouveau.
- `compliance_assessment` et `change_request` (`source = register`) ne se lient ni ne se
  dispensent encore : leur registre est le lot suivant.
- Rouvrir un engagement clos exige `ea-approver`, comme rouvrir un package publié ; annuler un
  engagement actif aussi (relecture de la PR).
- `ErrorResponse` gagne un champ facultatif `missing`.

### Ce qui est assumé, et reste à l'éditeur

- **Passer la phase G** (`skip`) est un geste d'éditeur, comme passer toute autre phase : seul
  *terminer* G engage le contrat. Une phase passée est tracée et se redémarre.
- **Dispenser l'`architecture_contract`** est aussi un geste d'éditeur : une dispense n'est pas
  une approbation, son motif est stocké et journalisé (longueur et empreinte), et terminer G —
  le geste qui la consomme — reste à l'approbateur.
- **Un engagement clos perd, par cascade, le livrable d'un élément qu'on supprime** : la ligne de
  `adm_deliverables` part avec l'élément, même si l'engagement est clos et ne prend plus aucun
  rattachement. L'histoire n'est pas réécrite en silence : `element.deleted` le dit dans
  `cascaded.engagements`. Geler l'élément (publier son package) est ce qui l'empêche.

### Ce que le tableau offre

Chaque livrable du tableau porte ses `actions` (`link`, `waive`, ou rien), calculées par le
domaine (`allowed_deliverable_actions`) : rien sur un engagement clos ou annulé, rien pour un genre
du registre (lot 4), pas de seconde dispense. Le SPA ne dessine que ce qui est offert.

Les index uniques de `adm_phase_runs` (`uq_adm_phase_runs_one_in_progress`,
`uq_adm_phase_runs_engagement_id_phase_iteration`) tiennent contre une écriture passée à côté du
verrou ; leur refus est lu par le nom de la contrainte et devient `409 engagement_stale`, jamais un 500.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| L'engagement comme `work_package` et ses phases dans `properties` | Aucune table | Pas de contrainte, pas de verrou, pas d'itérations ; tout en chaînes | Écartée (D1) |
| Séquence stricte Préliminaire → A → … → H | Simple à expliquer | Plus strict que la méthode : se contourne en passant des phases | Écartée (D4) |
| Attendus jamais bloquants (comme `required` d'un stéréotype, [0070](0070-profils-et-stereotypes.md)) | Pas de friction | « Terminée » ne voudrait rien dire | Écartée (D7, O1) |
| Geler l'engagement avec son périmètre publié | Uniforme avec 0074 | Fige le projet au moment exact où il doit conclure F ou G | Écartée (D12) |

## Conséquences

- Supprimer un élément retire ses rattachements par cascade (livrable, membre ; le
  `work_package_id` passe à `NULL`) ; l'événement `element.deleted` le **dit** :
  `cascaded.engagements` (compte et identifiants), aussi pour une restauration de baseline qui
  supprime l'élément. Dans un sous-arbre publié, `elements_frozen` refuse la suppression.
- Un package qui est le périmètre d'un engagement ne se supprime pas (`409 package_in_engagement`) :
  annuler puis supprimer l'engagement d'abord.
- Quatorze actions d'audit `engagement.*` ; une note de phase et un motif de dispense n'y entrent
  que par leur longueur et leur empreinte, jamais par leur texte.
- `/mcp` passe à **87 outils** et **dix-neuf fournisseurs** : `describe_adm`, `list_engagements`,
  `get_engagement`, `create_engagement`, `advance_engagement_phase`,
  `link_engagement_deliverable`. Les `INSTRUCTIONS` disent de lire avant d'avancer et de ne
  jamais dispenser de sa propre initiative.
- La migration ne crée que des tables vides : elle ne peut pas échouer sur des données déjà là.

## Références

- ADR liés : [0084](0084-un-livrable-togaf-est-un-element.md),
  [0048](0048-approbation-et-verrouillage-des-elements.md), [0074](0074-gel-par-package-et-triggers.md),
  [0082](0082-referentiel-togaf-et-profil-de-principes.md)
- Code concerné : `backend/src/ea/domain/adm.py`, `backend/src/ea/services/engagements.py`,
  `backend/src/ea/repositories/engagement_store.py`, `backend/src/ea/api/engagements.py`,
  `frontend/src/features/engagements/`
