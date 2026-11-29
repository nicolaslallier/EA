---
titre: La conformité se juge par des revues, s'excuse par des dérogations datées, et se signe sur un élément contract
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/compliance.py, backend/src/ea/services/compliance.py, backend/src/ea/repositories/compliance_store.py, backend/src/ea/api/compliance.py, backend/src/ea/api/schemas.py, backend/src/ea/api/errors.py, backend/src/ea/mcp/server.py, backend/src/ea/db/models/governance.py, backend/src/ea/domain/quality.py, backend/src/ea/services/analysis.py, backend/src/ea/domain/adm.py, backend/migrations/versions/0025_compliance_governance.py, frontend/src/features/compliance/
---

# 86. La conformité se juge par des revues, s'excuse par des dérogations datées, et se signe sur un élément `contract`

Date : 2026-11-29
Statut : Proposition

## Contexte

Les engagements ADM ([0083](0083-engagements-adm.md)) attendent deux livrables qu'ils ne
savaient pas lier : l'**évaluation de conformité** (phase G) et la **demande de changement**
(phase H, voir [0087](0087-demandes-de-changement-phase-h.md)). Ils restaient « attendus »
pour toujours, faute de registre pour les nourrir.

TOGAF 10 (*Architecture Compliance*) juge une réalisation contre des critères — principes,
exigences, contraintes, standards — sur six niveaux : *Irrelevant*, *Consistent*, *Compliant*,
*Conformant*, *Fully Conformant*, *Non-conformant*. Un écart assumé s'écrit en **dérogation**
(*dispensation*), toujours limitée dans le temps. Le **contrat d'architecture** lie l'équipe
d'architecture et celle qui réalise.

## Décision

Deux paires de tables (migration `0025`) : `compliance_reviews` et `compliance_assessments`,
`dispensations`. Les règles sont pures, dans `domain/compliance.py` ; `ComplianceService` les
applique sous le verrou de la ligne (`SELECT … FOR UPDATE`), avec une révision optimiste
(`expected_revision`, sinon `409 governance_stale`) et l'événement d'audit dans la même
transaction — les mécanismes du lot 3.

| # | Décision | Pourquoi |
|---|---|---|
| C1 | **Une revue juge un engagement, un élément, ou les deux** (CHECK `has_subject`) ; une ligne par critère, avec son niveau et un commentaire ; au plus 200 critères | Les deux cas de TOGAF, une seule forme |
| C2 | **Un critère est un `principle`, un `requirement`, un `constraint` ou un standard** ; un standard est un `system_software`, un `technology_service`, un `artifact`, un `technology_interface`, ou tout élément qui porte `standard_status` | Les critères de TOGAF, sans stéréotype nouveau : celui de « Standard technologique » vient avec [0085](0085-standards-capacites-et-portefeuille-lus-dans-les-proprietes.md) |
| C3 | **Les six niveaux sont une énumération du domaine** ; le **résultat** d'une revue est **calculé** à chaque lecture : `not_assessed`, `conformant`, `conformant_with_dispensations`, `non_conformant`, avec le décompte par niveau | Un résultat stocké serait faux le lendemain d'une expiration |
| C4 | Machine à états : `draft` → `submitted` (éditeur) → `approved` \| `rejected` (**approbateur**) ; `rejected` → `draft` (éditeur). Les lignes ne s'écrivent qu'en `draft` ; une revue approuvée est immuable et ne se supprime pas | Une revue signée qui change n'est plus une preuve |
| C5 | **Une dérogation** : un sujet, un critère, une justification, des conditions, un **dernier jour** (`expires_on`, inclus). `requested` → `granted` \| `refused` (approbateur) ; `granted` → `revoked` (approbateur) | La forme de TOGAF |
| C6 | **Au plus 731 jours**, et après aujourd'hui, vérifié à la demande et à l'octroi (`MAX_DISPENSATION_DAYS`, constante du domaine) | Une dérogation sans fin est une exception permanente |
| C7 | **Une seule dérogation en vigueur par paire (sujet, critère)** : index unique partiel `uq_dispensations_in_force` ; accorder une nouvelle dérogation **remplace** l'ancienne (`superseded`) dans la même transaction, et l'audit le dit — l'événement `dispensation.superseded` porte en `before` l'état précédent, qui l'avait accordée et quand (relecture M5) | Deux octrois simultanés ne peuvent pas tenir tous les deux : le perdant reçoit `409 governance_stale` |
| C8 | **Expirée** n'est pas un état : c'est `granted` et `expires_on < aujourd'hui`, calculé à la lecture (`expired`, `in_force`) ; le jour est la date UTC de l'horloge injectée | Rien à faire tourner la nuit |
| C9 | **Séparation des tâches** : on ne décide pas d'une revue qu'on a soumise, ni d'une dérogation qu'on a demandée (`403 self_decision`). Le réglage est celui de [0048](0048-approbation-et-verrouillage-des-elements.md), `EA_APPROVAL_SEPARATION` — aucun second. **Limite connue** : l'approbateur est comparé à qui a *soumis* ou *demandé*, pas à qui a écrit en dernier — plus faible que 0048, où l'approbateur ne peut approuver ce qu'il a modifié en dernier (fermé si c'est inconnu). Un éditeur qui réécrit les lignes d'un brouillon qu'un autre soumet peut ensuite l'approuver. Suite possible : un `last_modified_by_sub` sur la revue et la dérogation, comparé comme en 0048 (relecture M2) | Un seul interrupteur pour une seule règle ; la prod le tient à `false` |
| C10 | **Le contrat d'architecture est un élément `contract`**, rattaché comme livrable `architecture_contract`, signé par **sa** revue d'élément (0048) et daté par `valid_from` / `valid_until` (0059). `GET /compliance/contracts` en est une **lecture calculée**, sans table | Tout existe déjà |
| C11 | **Les clés vers `elements` et vers `adm_engagements` sont `ON DELETE SET NULL`, avec le nom recopié** (`subject_name`, `criterion_name`, et `engagement_name` — copié par le magasin dans la transaction qui insère la revue, CHECK `engagement_named`, et compté par `has_subject`) | Un registre survit à la suppression de ce qu'il juge, comme le journal ; `RESTRICT` ferait échouer `delete_element` et la restauration d'une baseline. Sans `engagement_name`, supprimer un engagement qui portait une revue d'engagement seul violait `has_subject` : un 500, régression du lot 3 (relecture B1) |
| C12 | **Aucun trigger de gel** : les quatre tables sont exemptées dans `test_no_table_that_hangs_from_the_model_is_left_unguarded` | On revoit et on dispense précisément ce qui est publié |
| C13 | **Les textes** (résumé, commentaire, justification, conditions, motif) sont du texte brut borné, rendu comme du texte, jamais dans un log ; l'audit n'en garde que la longueur et l'empreinte. Les bornes sont servies par `GET /compliance/levels` (`text_limits`) et lues par le SPA, qui n'en recopie aucune (relecture M4) | [0046](0046-journal-d-audit-append-only.md) |
| C14 | **Règle qualité `dispensation_expired`** (WARNING) : une dérogation accordée dont le dernier jour est passé, sur l'élément **sujet**, le critère en `related_*`. `run_checks` reçoit les faits et le jour ; le domaine ne lit pas l'horloge ; au plus 5000 dérogations lues, une de plus et c'est `scope_too_large` | `Finding` exige un élément : le sujet en est un |
| C15 | **Les livrables de registre deviennent vivants** : l'évaluation de conformité d'un engagement est `accepted` si une de ses revues est approuvée, `in_review` si une est soumise, `draft` s'il en a une, `expected` sinon. `board_of` les lit par un lecteur injecté | Ils restaient « attendus » pour toujours |
| C17 | **Une dérogation ne couvre que ce qu'elle vise, et ce qu'elle cite doit concorder.** À la demande, une revue citée doit juger ce sujet (ou, pour une revue d'engagement seul, un sujet du périmètre de cet engagement) sur ce critère ; un engagement cité doit être celui de la revue et tenir le sujet dans son package de périmètre (sous-arbre compris). Sinon `422 invalid_governance`, rien n'est écrit. Une revue d'élément est couverte par les dérogations de cet élément ; **une revue d'engagement seul, uniquement par celles qui la nomment** (`review_id`) — citer l'engagement ne suffit pas. Sans lecteur de périmètre injecté, le service refuse toute citation d'engagement (fermé par défaut). **Une revue dont l'élément ou l'engagement a été supprimé ne se cite plus** (`422`) : elle ne juge plus rien qui puisse borner une demande (relecture B1). **Une dérogation dont le sujet ou le critère a été supprimé ne s'accorde plus**, elle se refuse : la paire contiendrait un `NULL`, que le remplacement lirait `IS NULL` et appliquerait à d'autres paires (relecture M1) | Correctif d'une revue de sécurité : citer un engagement suffisait à ce qu'une dérogation sur n'importe quel élément excuse toutes les revues de cet engagement |
| C16 | **Aucune décision n'est offerte à un agent** : `/mcp` lit, écrit un brouillon de revue et **demande** une dérogation ; soumettre, approuver, rejeter, accorder, refuser, révoquer passent par l'interface web | Une dérogation accordée par un modèle n'engage personne |

### Ce qui s'écarte du plan

- Un quatrième résultat, `not_assessed` : une revue sans ligne n'est ni conforme ni non conforme.
- `compliance_assessments.position` garde l'ordre des lignes tel qu'écrit ; le plan n'en parlait pas.
- La date limite est vérifiée **dès la demande**, pas seulement à l'octroi : une demande
  impossible à accorder est refusée tôt.
- Le SPA décide (revues, dérogations, demandes de changement) et soumet une demande de
  changement ; il ne **crée** encore ni revue ni demande de dérogation — l'API et `/mcp` le font.
  Les formulaires avec choix de critères sont une suite.
- Le stéréotype « Contrat d'architecture » du profil TOGAF n'est pas ajouté ici.

### Suite non décidée (P3)

Une seconde règle qualité, `non_conformant_uncovered` — une ligne non conforme d'une revue
approuvée, qu'aucune dérogation en vigueur ne couvre — utiliserait la même mécanique. Elle n'est
pas faite : à décider.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Le niveau dans les `properties` de l'élément | Aucune table | Pas d'historique, pas de critère, pas de décision | Écartée (C1) |
| Une colonne `outcome` | Lecture simple | Fausse le lendemain d'une expiration | Écartée (C3) |
| Un état `expired` écrit par une tâche planifiée | Filtrable en SQL pur | Une tâche de plus, en retard d'une nuit | Écartée (C8) |
| `ON DELETE CASCADE` vers les éléments | Pas de nom recopié | Une dérogation disparaît en silence | Écartée (C11) |
| Une table `architecture_contracts` | Un écran dédié | Texte, parties et signature en double de l'élément | Écartée (C10) |

## Conséquences

- Dix-huit actions d'audit nouvelles avec [0087](0087-demandes-de-changement-phase-h.md) :
  `compliance_review.*` (huit) et `dispensation.*` (cinq) ici.
- `/mcp` passe à **97 outils** et **vingt et un fournisseurs** avec 0087 ; ici :
  `list_compliance_reviews`, `get_compliance_review`, `record_compliance_assessment`,
  `list_dispensations`, `request_dispensation`.
- Neuf règles qualité au lieu de huit.
- La migration ne crée que des tables vides ; elle remonte et redescend sur un modèle peuplé.
- Restaurer une baseline qui supprime un élément laisse le registre en place, sous le nom recopié.

## Références

- ADR liés : [0083](0083-engagements-adm.md), [0084](0084-un-livrable-togaf-est-un-element.md),
  [0048](0048-approbation-et-verrouillage-des-elements.md), [0057](0057-controles-de-qualite-du-modele.md),
  [0074](0074-gel-par-package-et-triggers.md), [0087](0087-demandes-de-changement-phase-h.md)
- Code concerné : `backend/src/ea/domain/compliance.py`, `backend/src/ea/services/compliance.py`,
  `backend/src/ea/repositories/compliance_store.py`, `backend/src/ea/api/compliance.py`,
  `frontend/src/features/compliance/`
