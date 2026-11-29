---
titre: Un livrable TOGAF est un élément ArchiMate, et son état est la revue de cet élément
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/adm.py, backend/src/ea/repositories/engagement_store.py, backend/src/ea/repositories/architecture_store.py, backend/src/ea/repositories/baseline_store.py, backend/src/ea/domain/audit.py, backend/migrations/versions/0024_adm_engagements.py
---

# 84. Un livrable TOGAF est un élément ArchiMate, et son état est la revue de cet élément

Date : 2026-11-29
Statut : Proposition

## Contexte

Un engagement ADM ([0083](0083-engagements-adm.md)) attend des livrables par phase : la vision
d'architecture, l'énoncé de travail, le document de définition, la feuille de route, le
contrat… Il faut dire **ce qu'est un livrable** ici, et comment on sait qu'il est « présent » ou
« accepté ».

Tout ce qu'un livrable demande existe déjà sur un élément : un texte (les documents markdown,
[0017](0017-documents-markdown-attaches-aux-elements.md)), une recherche par le sens, une revue
qui aboutit à une approbation par `ea-approver`
([0048](0048-approbation-et-verrouillage-des-elements.md)), un historique, un rendu PDF
([0062](0062-generation-de-documents.md)), des références externes. Et ArchiMate a le type :
`deliverable`, et `contract` pour un contrat.

## Décision

**Un livrable est un élément ArchiMate**, rattaché à un engagement par une ligne de
`adm_deliverables(engagement_id, kind, element_id)`.

- **Le type qui le prouve est au catalogue** (`EVIDENCE_TYPES`) : `deliverable` pour tous les
  genres, `contract` pour le contrat d'architecture. Lier un élément d'un autre type est un
  `422 invalid_engagement`.
- **Son état est calculé, jamais stocké** : pas de ligne → `expected` ; l'élément en `draft` →
  `draft` ; en `in_review` → `in_review` ; `approved` → `accepted`. L'état d'un genre est le
  meilleur de ses lignes. Une colonne `state` serait une seconde vérité à côté de
  `approval_state`.
- **Seule la dispense est stockée** : une ligne sans élément, avec un `waived_reason`
  obligatoire (`ck_adm_deliverables_one_of` : exactement un des deux ; une dispense par genre,
  `uq_adm_deliverables_one_waiver`). Une dispense compte comme satisfaite pour le point de
  contrôle. Son motif n'entre dans le journal que par sa longueur et son empreinte.
- Plusieurs éléments peuvent prouver un même genre (un ADD par domaine) ; le même élément ne se
  lie pas deux fois au même genre (`uq_adm_deliverables_engagement_id_kind_element_id`).
- Les genres à `source = register` (`compliance_assessment`, `change_request`) ne se lient pas
  encore : leur registre arrive avec le lot suivant, et aucun attendu ne les exige.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Une table `deliverables` avec son texte et son circuit d'approbation | Indépendante du modèle | Un second 0017 et un second 0048, deux façons d'approuver | Écartée |
| Une colonne `state` sur `adm_deliverables` | Lecture directe | Dérive dès qu'on approuve l'élément sans passer par l'engagement | Écartée |
| Exiger le stéréotype « Principe TOGAF » pour un principe rattaché | Cohérent avec 0082 | Interdit des principes écrits avant le profil ; rien ne l'exige dans l'ADM (O5) | Écartée |

## Conséquences

- **Approuver l'élément, c'est accepter le livrable** : aucun geste de plus dans l'engagement.
  Le rejeter le renvoie en `draft`, et une phase déjà terminée ne se rouvre pas pour autant
  (l'histoire des passages est un fait, pas un calcul).
- **Supprimer l'élément retire le livrable** (`ON DELETE CASCADE`), et l'événement
  `element.deleted` dit les engagements touchés (`cascaded.engagements`), y compris quand une
  restauration de baseline fait la suppression. Dans un sous-arbre publié, l'élément est gelé
  par `elements_frozen` et ne se supprime pas ; le rattachement lui-même n'est pas gelé
  ([0083](0083-engagements-adm.md), D12).
- Le lien n'est **pas** une relation ArchiMate : l'engagement n'est pas un élément, et un export
  ou une baseline n'en dit rien.

## Références

- ADR liés : [0083](0083-engagements-adm.md),
  [0017](0017-documents-markdown-attaches-aux-elements.md),
  [0048](0048-approbation-et-verrouillage-des-elements.md),
  [0062](0062-generation-de-documents.md)
- Code concerné : `backend/src/ea/domain/adm.py` (`EVIDENCE_TYPES`, `deliverable_state`,
  `kind_state`), `backend/src/ea/repositories/engagement_store.py`
