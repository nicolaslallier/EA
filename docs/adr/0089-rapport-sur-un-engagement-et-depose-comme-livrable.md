---
titre: Un rapport porte sur un engagement ADM, lit sa gouvernance, et se dépose comme son livrable — le fichier d'abord, le lien ensuite
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/reports.py, backend/src/ea/services/reports.py, backend/src/ea/services/engagements.py, backend/src/ea/services/compliance.py, backend/src/ea/repositories/compliance_store.py, backend/src/ea/api/reports.py, backend/src/ea/api/schemas.py, backend/src/ea/api/errors.py, backend/src/ea/mcp/server.py, backend/src/ea/main.py, backend/src/ea/domain/togaf_reports.py, frontend/src/features/engagements/EngagementBoard.vue, frontend/src/features/reports/ReportDialog.vue
---

# 89. Un rapport porte sur un engagement ADM, lit sa gouvernance, et se dépose comme son livrable — le fichier d'abord, le lien ensuite

Date : 2026-11-29
Statut : Proposition

Lot 5b du programme « EA au standard TOGAF » (vague 3). Complète la génération de rapports
([`0062`](0062-generation-de-documents.md)) et les gabarits TOGAF sur un paquet
([`0088`](0088-gabarits-de-livrables-togaf.md)) par ce que la vague 2 a rendu possible : les
engagements ADM ([`0083`](0083-engagements-adm.md), [`0084`](0084-un-livrable-togaf-est-un-element.md))
et le registre de conformité ([`0086`](0086-revues-de-conformite-et-derogations.md),
[`0087`](0087-demandes-de-changement-phase-h.md)).

## Contexte

Le plan supposait (hypothèse H3) un livrable d'engagement auquel on rattache un **fichier**. Le
lot 3 en a décidé autrement : un livrable est un **élément** `deliverable` (ou `contract`) lié à
l'engagement par `adm_deliverables`, et son état est la revue de cet élément (ADR 0084). Il n'y a
aucune table qui relie un fichier à un livrable, et il n'en faut pas : la pièce est l'élément.
L'hypothèse H4 (une gouvernance lisible par engagement) est vraie à une exception près : le
registre des dérogations ne se filtrait que par élément.

## Décision

1. **Le sujet `engagement`** rejoint `package` et `diagram` (`SubjectKind`). `_engagement_scope`
   lit l'engagement (`EngagementService.get`, un 404 avant toute autre lecture), puis **délègue à
   `_package_scope`** sur son paquet de périmètre : mêmes plafonds, un seul chemin (décision 7 du
   plan). Le rapport prend le nom et la description de l'engagement, et son tableau (`Board` :
   phases, livrables attendus) dans `ReportScope.engagement`. Aucun engagement n'est sans paquet
   (`scope_package_id` est `NOT NULL`, ADR 0083 D9) : le cas « engagement sans paquet » du plan
   n'existe pas.
2. **Deux sections de plus, aucun bloc de plus.** `PhasesSection` (les phases et leur état, ou les
   livrables attendus et ce qui les prouve — l'élément, ou « Dispensé : » et le motif) et
   `ComplianceSection` (`reviews`, `dispensations`, `contracts`, `change_requests`, `quality`).
   Elles produisent des `Heading`, `Paragraph` et `Table`. Sur un paquet, le chapitre des phases
   est **omis**, titre compris — un paquet n'a pas de phases, rien ne manque au modèle — et une
   section de gouvernance dit « Non lu » (aucun gabarit livré ne l'y met). Les libellés sont ceux du SPA
   (`admLabels.ts`, `complianceLabels.ts`, `quality/labels.ts`), recopiés comme tables de
   traduction et non comme règles.
3. **La gouvernance se lit par les services du lot 4, jamais par un dépôt** : `ComplianceService`
   (`list_reviews` puis `get_review` pour le résultat de chaque revue, calculé au jour du rapport,
   une revue supprimée pendant la construction étant omise ; `list_dispensations` ;
   `list_contracts`), `ChangeRequestService.list_requests`, et
   `AnalysisService.check` sur le paquet de l'engagement pour les constats qualité comptés par
   règle (avec la mention « écourtée » quand la recherche des doublons l'a été ; si les analyses
   refusent ce contrôle, `ScopeTooLargeError` ou `InvalidAnalysisError`, le rapport est
   `report_too_large` et le dit, comme pour la couverture). Chaque registre
   est lu **entier**, jusqu'à `MAX_GOVERNANCE_PAGE` (200) : au-delà, `report_too_large`, jamais
   une coupe — une évaluation de conformité qui omet des revues se lit comme propre. Chaque
   lecture passe par `_within_time`, la lecture de chaque revue comprise. Un gabarit qui lit la gouvernance sur un déploiement qui ne
   la sert pas est refusé (`422 unsupported_subject`) avant toute lecture.
4. **Le chapitre « Dérogations » liste toutes celles que les revues imprimées comptent**, pas
   seulement celles demandées dans l'engagement. Le résultat d'une revue (`granted_for_review`)
   compte aussi une dérogation qui nomme la revue par `review_id` — elle ne porte alors aucun
   `engagement_id` — et, pour une revue d'élément, toutes les dérogations de cet élément. Filtrer
   sur `engagement_id` seul faisait lire « conforme avec dérogations » puis « Aucune dérogation »
   dans le même document. `list_dispensations` prend donc un `DispensationCover` (domaine :
   l'engagement, les revues imprimées, les sujets de ses revues d'élément ; un `OR` des trois en
   SQL, `covers()` pour le double en mémoire), quel que soit l'état de la dérogation — le tableau
   dit lequel. Même plafond (`MAX_GOVERNANCE_PAGE`), même refus. Pas d'exposition HTTP ni MCP
   nouvelle : le rapport en est le seul appelant.
5. **Déposer comme livrable : le fichier d'abord, le lien ensuite** (décision 8 du plan, recalée
   sur ADR 0084). `POST /reports` et `generate_report` prennent un `deliverable` facultatif
   (`element_id`, `expected_revision`) ; le genre de livrable est celui du gabarit
   (`ReportTemplate.deliverable_kind`), jamais un second paramètre. Dans l'ordre :
   - **avant la construction**, `ReportService` exige un sujet `engagement` et un gabarit qui
     produit un livrable, puis demande à `EngagementService.ready_to_link` — `require_editor`,
     type de l'élément (`check_evidence` : un genre du registre comme `compliance_assessment` ne
     se lie pas), révision optimiste (`409 engagement_stale`), engagement ouvert et place libre
     (`plan_link`, jugé sans écrire). Rien n'est construit si le lien serait refusé ;
   - le fichier est écrit par `FileService.upload` sous `reports/`, sa description nommant le
     genre et l'élément, son étiquette `livrable` en plus ;
   - puis **l'écriture du lot 3**, `link_deliverable`, avec la même révision : toutes ses règles
     (verrou de ligne, révision, audit `engagement.deliverable_linked`) s'appliquent telles
     quelles ;
   - si l'élément prouvait déjà ce genre, rien n'est lié : le nouveau fichier en est la nouvelle
     version (régénérer un livrable ne doit pas buter sur un `409 duplicate`) ;
   - **un lien qui échoue après le dépôt** est `409 deliverable_link_failed`, dont le message
     **nomme la clé du fichier** et dit de lier l'élément à la main, sur le modèle
     d'`external_link_failed` (ADR 0076). Le motif d'un refus du domaine (une révision dépassée)
     est repris ; une panne ne l'est pas, elle va au journal (`report_deliverable_orphaned`).
6. **Les gabarits.** Les quatre gabarits de l'ADR 0088 prennent aussi un engagement (version 2) :
   leur introduction ne dit plus « du paquet », la vision et le plan de migration gagnent les
   phases de l'engagement (la vision, aussi ses livrables attendus). Un cinquième,
   **`togaf-compliance-assessment`** (Évaluation de conformité), ne prend qu'un engagement : la
   synthèse de couverture et ses écarts, puis les revues de conformité avec leur résultat du jour,
   les dérogations, les contrats, les demandes de changement et les constats qualité par règle.
   Son `deliverable_kind` est `compliance_assessment`, un genre que le registre alimente : il ne
   se dépose donc **pas** comme livrable (`check_evidence` le refuse, avant toute construction) —
   on le télécharge ou on le dépose comme simple fichier ; la pièce reste le registre.
7. **Le SPA** : un bouton « Rapport… » sur le tableau d'un engagement ouvre le dialogue de
   rapport sur le sujet `engagement` (téléchargement pour tous, dépôt pour un éditeur) ; un
   livrable lié dont un gabarit écrit le genre, et sur lequel l'API offre encore un geste
   (`actions` non vide, comme pour « Lier ou dispenser »), offre « Générer le document », qui dépose ce
   gabarit (PDF si le serveur le sert) avec la révision lue, puis relit le tableau. Le SPA ne
   décide rien : quel gabarit écrit quel genre est le `deliverable_kind` que `/report-templates`
   annonce.
8. **Les règles du lot 3 restent les siennes.** Lier un livrable est un geste d'éditeur
   (`needs_approver` ne le réserve pas à l'approbateur), et déposer un rapport aussi. Le lien n'est
   pas gelé par un paquet publié (ADR 0083 D12) ; l'élément l'est, et le dépôt ne l'écrit pas.
   L'état du livrable reste la revue de l'élément : déposer un rapport ne l'accepte pas.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Une table « fichier d'un livrable » | Le fichier serait lisible depuis l'engagement | Une seconde pièce à côté de l'élément que l'ADR 0084 a choisi ; une migration | Écarté : la description du fichier nomme l'élément |
| Créer l'élément `deliverable` au dépôt | Un clic de moins | Une écriture du modèle cachée dans un rapport, sous revue, sous gel | Écarté : l'élément est nommé par l'appelant |
| Lier d'abord, déposer ensuite | — | Un livrable qui pointe vers un fichier jamais écrit, que rien ne répare (ADR 0039) | Écarté |
| Refuser un second dépôt pour le même élément (`409 duplicate`) | Strictement le lot 3 | Régénérer un livrable deviendrait impossible sans délier | Écarté : le second dépôt ne lie rien |
| Lire la gouvernance par les dépôts | Moins d'appels | Contourne les services (et leur garde d'appelant) | Écarté |
| Un plafond de revues propre au rapport | Rapports plus petits | Un second chiffre à garder égal à `MAX_GOVERNANCE_PAGE` | Écarté |

## Conséquences

- L'OpenAPI gagne `engagement` dans `SubjectKind`, `deliverable` dans `ReportCreate`
  (`ReportDeliverableBody`) et une réponse 409 sur `POST /reports` ; client régénéré.
  `generate_report` gagne deux arguments facultatifs (`deliverable_element_id`,
  `expected_revision`, ce dernier borné par le même `EngagementRevision` que l'API), sans outil de
  plus : `/mcp` reste à 97 outils.
- Une évaluation de conformité fait au plus 200 lectures de revue de plus (une par revue, pour son
  résultat du jour) ; c'est borné, et chaque lecture est soumise au délai de 30 s.
- La couverture des exigences prend une place des analyses (ADR 0088) ; le contrôle qualité en
  prend une aussi, l'une après l'autre : un appelant qui a déjà deux analyses en vol reçoit
  `429 analysis_busy`.
- Un fichier déposé dont le lien a échoué reste dans le seau : c'est voulu, et le message le dit.
- **Cas accepté** : si l'élément est délié de l'engagement entre le jugement (`ready_to_link`,
  qui l'a trouvé déjà lié) et la fin du dépôt, le fichier est déposé sans lien et sans erreur. Le
  fichier nomme l'élément dans sa description ; relier l'élément, ou redéposer, répare. Rejuger
  après le dépôt ajouterait une lecture pour une course qu'un éditeur provoque lui-même.
- `_attach_reports` est appelé après `_attach_engagements` et `_attach_governance`, puisqu'un
  rapport sur un engagement les lit.

## Références

- ADR liés : [0062](0062-generation-de-documents.md), [0076](0076-references-externes-sous-revue.md),
  [0083](0083-engagements-adm.md), [0084](0084-un-livrable-togaf-est-un-element.md),
  [0086](0086-revues-de-conformite-et-derogations.md),
  [0087](0087-demandes-de-changement-phase-h.md), [0088](0088-gabarits-de-livrables-togaf.md)
- Code concerné : `backend/src/ea/services/reports.py` (`_engagement_scope`, `_governance_of`,
  `deposit`), `backend/src/ea/services/engagements.py` (`ready_to_link`),
  `backend/src/ea/domain/reports.py` (`PhasesSection`, `ComplianceSection`)
