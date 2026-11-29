---
titre: main est protégée par un ruleset qui exige la CI verte
date: 2026-11-29
statut: Accepté
affects: réglages GitHub du dépôt (ruleset « Protection de main »), .github/workflows/ci.yml, CLAUDE.md
---

# 80. `main` est protégée par un ruleset qui exige la CI verte

Date : 2026-11-29
Statut : Accepté — le ruleset `28331555` est actif depuis le 2026-11-29.

## Contexte

Depuis [0026](0026-la-barriere-qualite.md), la CI vérifie chaque PR, mais
rien n'empêchait de fusionner une PR rouge ni de pousser directement sur
`main`. Trois ADR renvoyaient à une « protection de branche à activer » :
[0026](0026-la-barriere-qualite.md), [0041](0041-portainer-interroge-main.md)
et [0044](0044-un-runner-auto-heberge-deploie-sur-push.md).

L'enjeu a changé avec [0079](0079-images-construites-par-github-tirees-de-ghcr.md).
Un commit sur `main` reçoit une image (workflow Images), et le workflow Deploy
la déploie sur le Mac mini. Ce dernier marche de nouveau depuis le
2026-11-29 (run `46249802957`). **Un merge sur `main` est donc un déploiement
en production.** Sans protection, un commit rouge partait en production comme
un vert.

Le dépôt avait déjà un ruleset « Main » (`24915899`), désactivé. Il vise toutes
les branches (`~ALL`), interdit d'en supprimer aucune et n'exige aucun check. Une
fois activé, il aurait empêché de supprimer les branches fusionnées, celles de
Dependabot comprises, sans protéger `main` d'un merge rouge.

## Décision

Un ruleset de dépôt, **« Protection de main »** (`28331555`), actif et limité à
la branche par défaut (`~DEFAULT_BRANCH`) :

| Règle | Réglage | Pourquoi |
|---|---|---|
| Pull request obligatoire | 0 approbation ; merge commit ou squash | Le dépôt a un seul relecteur humain, qui ne peut pas approuver sa propre PR. La PR sert de point de passage de la CI, pas de relecture forcée. |
| Checks obligatoires | Les cinq jobs de `ci.yml` : `Backend — lint, types, contrat, tests`, `Frontend — types, lint, tests, build`, `Audit — bandit, pip-audit, npm audit`, `Pipelines — lint, types, tests (docs/adr/0028)`, `Intégration — PostgreSQL et MinIO jetables` | C'est la barrière de 0026 au complet. Chaque check doit venir de l'app GitHub Actions (`integration_id` 15368) : un statut posté sous le même nom par un autre outil ne compte pas. |
| Branche à jour avant merge | Non exigé | Avec le flux de PR Dependabot, l'exiger forcerait à rebaser chaque PR après chaque merge. Un conflit sémantique entre deux PR vertes reste possible, et la CI du push sur `main` le signale. |
| Historique | Ni force-push ni suppression de `main` | Les images et les déploiements sont indexés par commit (`sha-<commit>`). Réécrire l'historique les détacherait de leur source. |
| Contournement | Aucun, administrateur compris | Une barrière contournable par son seul utilisateur n'en est pas une. Pour une urgence, on désactive le ruleset, ce qui est un acte visible et volontaire. |

L'ancien ruleset « Main » a été supprimé le même jour : il ne reste que
« Protection de main ».

**Le nom d'un job de `ci.yml` fait partie du contrat.** Renommer un job, en
ajouter un qui doit bloquer ou en retirer un, c'est aussi modifier le ruleset
dans la même PR. Sinon, un check renommé reste requis sous son ancien nom et ne
répond jamais, et toutes les PR restent bloquées.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Activer le ruleset « Main » existant | Déjà écrit | Vise toutes les branches, empêche de supprimer les branches fusionnées, n'exige aucun check | Écartée |
| Protection de branche classique | L'API historique, documentée partout | Le ruleset fait la même chose, se lit et se versionne en JSON, et peut cibler la branche par défaut sans la nommer | Écartée |
| Une approbation obligatoire | Une relecture humaine systématique | Impossible seul : l'auteur ne peut pas approuver sa propre PR, donc tout serait bloqué ou contourné | Écartée |
| Exiger que la branche soit à jour | Teste exactement ce qui sera fusionné | Rebaser chaque PR Dependabot après chaque merge, pour un risque déjà couvert par la CI du push sur `main` | Écartée |
| Contournement pour l'administrateur | Sortie de secours sans changer de réglage | Rend la règle facultative pour la seule personne qui pousse | Écartée |

## Conséquences

- **Un merge rouge est refusé par GitHub**, et Deploy ne voit donc plus
  passer de commit rouge, sauf si la CI du push sur `main` échoue après une
  fusion de deux PR vertes qui se contredisent. Dans ce cas, le correctif passe
  lui aussi par une PR.
- **Une nouvelle faille signalée par `pip-audit` ou `npm audit` bloque tous
  les merges**, y compris la PR Dependabot qui la corrige si l'audit d'une
  autre dépendance reste rouge. Le recours prévu est l'exception datée de
  `frontend/audit-exceptions.json` ([docs/audit-exceptions.md](../audit-exceptions.md)),
  pas la désactivation du ruleset.
- **Le job d'intégration devient bloquant.** S'il dépend de conteneurs lents à
  démarrer sur les runners GitHub, une instabilité de sa part bloque une PR, et
  on la relance plutôt que de le retirer des checks.
- **Le ruleset vit dans GitHub, pas dans le dépôt.** Cet ADR en est la trace.
  `gh api repos/nicolaslallier/EA/rulesets/28331555` affiche l'état réel, et
  c'est lui qui fait foi en cas d'écart.
- **Les agents** (Claude, Dependabot) n'ont jamais eu le droit de pousser sur
  `main`. Désormais, GitHub l'impose aussi.

## Références

- ADR liés : [0026](0026-la-barriere-qualite.md), [0041](0041-portainer-interroge-main.md),
  [0044](0044-un-runner-auto-heberge-deploie-sur-push.md),
  [0079](0079-images-construites-par-github-tirees-de-ghcr.md)
- Code concerné : `.github/workflows/ci.yml` (noms des jobs requis),
  `.github/workflows/deploy.yml`
