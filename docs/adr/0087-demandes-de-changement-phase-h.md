---
titre: Une demande de changement de la phase H se classe, se décide, et conseille sans agir
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/change_requests.py, backend/src/ea/services/change_requests.py, backend/src/ea/repositories/change_request_store.py, backend/src/ea/api/change_requests.py, backend/src/ea/api/schemas.py, backend/src/ea/mcp/server.py, backend/src/ea/db/models/governance.py, backend/migrations/versions/0025_compliance_governance.py, frontend/src/features/compliance/
---

# 87. Une demande de changement de la phase H se classe, se décide, et conseille sans agir

Date : 2026-11-29
Statut : Proposition

## Contexte

La phase H de l'ADM (*Architecture Change Management*) reçoit des demandes de changement et les
classe en trois : **simplification** (traitée par la gestion du changement), **incrémental**
(un cycle partiel de l'ADM), **ré-architecture** (un nouveau cycle). L'engagement ADM
([0083](0083-engagements-adm.md)) attend une « demande de changement » qu'il ne pouvait pas lier.

## Décision

Deux tables (migration `0025`, avec celles de [0086](0086-revues-de-conformite-et-derogations.md)) :
`change_requests` et `change_request_elements`. Les règles sont pures (`domain/change_requests.py`) ;
`ChangeRequestService` les applique sous le verrou de la ligne, avec révision optimiste et audit
dans la même transaction.

| # | Décision | Pourquoi |
|---|---|---|
| H1 | `submitted` → `assessed` (éditeur, la classe et l'analyse ; réévaluable) → `approved` \| `rejected` (**approbateur**) → `closed` (éditeur) | Le parcours de la phase H |
| H2 | **La classe se pose à l'évaluation** et une demande évaluée en a toujours une (CHECK `classified_once_assessed`) | Une demande approuvée sans classe ne dit pas quoi faire |
| H3 | **La conséquence d'une classe est un conseil, affiché, jamais exécuté** : approuver une ré-architecture ne crée aucun engagement. Un éditeur en ouvre un, puis clôt la demande en le nommant (`resulting_engagement_id`, accepté seulement pour une demande approuvée) | Ouvrir un cycle est une décision de gouvernance, pas un effet de bord |
| H4 | Une demande nomme les éléments qu'elle touche (au plus 200) ; **leur suppression les retire** de la demande (`CASCADE` sur la table de liaison), la demande reste | Une demande de changement parle de l'intention, pas d'un inventaire figé |
| H5 | On ne décide pas d'une demande qu'on a faite (`403 self_decision`), sauf `EA_APPROVAL_SEPARATION=false` | Le même réglage que [0048](0048-approbation-et-verrouillage-des-elements.md) |
| H6 | **Le livrable « Demande de changement » d'un engagement** est `accepted` dès qu'une de ses demandes est décidée ou close, `in_review` si une est évaluée, `draft` si une est soumise, `expected` sinon | La phase H a traité la demande, quelle qu'en soit l'issue |
| H7 | `/mcp` liste et **soumet** (`list_change_requests`, `submit_change_request`) ; il n'évalue, ne décide et ne clôt rien | Comme [0086](0086-revues-de-conformite-et-derogations.md) (C16) |
| H8 | Aucun trigger de gel : `change_request_elements` est exemptée | On demande un changement précisément sur ce qui est publié |

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Une demande comme élément ArchiMate (`work_package`) | Aucune table | Pas de machine à états, pas de décision, pas de verrou | Écartée |
| Approuver une ré-architecture crée l'engagement | Un geste de moins | Un effet de bord qu'on n'a pas demandé, et un périmètre deviné | Écartée (H3) |

## Conséquences

- Cinq actions d'audit `change_request.*` ; la description, l'analyse et le motif n'y entrent
  que par leur longueur et leur empreinte.
- `/mcp` : deux outils de plus (97 en tout avec 0086).
- L'onglet *Demandes de changement* de `/conformite` soumet, évalue, décide et clôt, selon le rôle.

## Références

- ADR liés : [0083](0083-engagements-adm.md), [0086](0086-revues-de-conformite-et-derogations.md),
  [0048](0048-approbation-et-verrouillage-des-elements.md)
- Code concerné : `backend/src/ea/domain/change_requests.py`,
  `backend/src/ea/services/change_requests.py`, `backend/src/ea/repositories/change_request_store.py`,
  `backend/src/ea/api/change_requests.py`
