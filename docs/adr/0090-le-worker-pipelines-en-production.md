---
titre: Le worker pipelines/ en production — deux services de la pile ea, un registre de flows, les secrets par OpenBao
date: 2026-11-29
statut: Proposition
affects: pipelines/src/pipelines/registry.py, pipelines/src/pipelines/settings.py, pipelines/src/pipelines/__main__.py, pipelines/Dockerfile, deploy/ea.stack.yml, deploy/ea.env.example, scripts/vault-render-env.sh, scripts/portainer-stack.sh, .github/workflows/images.yml, .github/dependabot.yml
---

# 90. Le worker `pipelines/` en production

Date : 2026-11-29
Statut : Proposition — amende la partie déploiement de [`0028`](0028-pipelines-python-dans-le-depot-ea.md) ;
les deux passent à *Accepté* après le premier artefact de `rafraichir-references` en production

Lot 7.0 de la vague 4 du programme « EA au standard TOGAF ». Socle des lots 7 (découverte du
homelab), 8 (dépôts) et 9 (digest), dont les flows viendront chacune par une entrée du registre
décidé ici.

## Contexte

[`0028`](0028-pipelines-python-dans-le-depot-ea.md) a posé `pipelines/` — Prefect 3, LiteLLM, un
worker qui écrit dans EA par l'API REST seulement — et n'a jamais été déployée : `docker-compose.yml`
y est une pile locale (`build: .`, ports sur `127.0.0.1`, état de Prefect dans une base `prefect`
du PostgreSQL de l'Infra). Les flows qui arrivent (vague 4) doivent tourner seules, planifiées, sur
le Mac mini où tourne déjà la pile `ea` ([`0078`](0078-ea-tourne-sur-le-mac-mini.md)). Quatre faits
empêchaient de reprendre la pile locale telle quelle :

1. `Settings` exigeait sans défaut la clé LiteLLM et les deux clés S3 : un worker qui ne sert que
   `rafraichir-references` — qui ne parle qu'à EA — ne démarrait pas sans une clé LiteLLM inutile.
2. `__main__.py` servait deux déploiements `manuel`, sans planification, toujours les deux.
3. La base `prefect` du PostgreSQL de l'Infra est déjà celle du Prefect de l'Infra ; et le
   `PREFECT_AUTH_STRING` de ce dernier vaut root sur le démon Docker du laptop
   (`prefect-flows` tient le socket) : un worker d'EA ne doit ni partager sa base ni recevoir son jeton.
4. **L'image du worker ne se construisait plus** : Dependabot avait monté `python:3.14-slim` puis
   `3.15-slim`, et `asyncpg` (tiré par `prefect`) n'a pas de roue pour 3.15, ni l'image slim de
   compilateur. Rien ne construisait cette image, donc rien ne l'a vu.

## Décision

**Deux services de plus dans la pile `ea`, plutôt qu'une pile `ea-pipelines`.** Un seul
`scripts/portainer-stack.sh`, un seul workflow Deploy, une seule résolution de digests : le script
boucle déjà sur ses composants, `pipelines` en devient le troisième (`EA_PIPELINES_DIGEST`).
Coût accepté : un `:?` manquant bloque tout `make app-up` et tout Deploy, donc les secrets du worker
entrent dans OpenBao **avant** la fusion (la fusion déploie, [`0079`](0079-images-construites-par-github-tirees-de-ghcr.md)).

| Service | Image | Réseau | Port | État |
|---|---|---|---|---|
| `prefect` | `prefecthq/prefect:<version du lock>-python3.12@sha256:…`, la même que la pile locale | `default` seulement, alias `ea-prefect` | aucun | SQLite, `PREFECT_HOME=/var/lib/prefect` sur le volume `ea-prefect-data` |
| `worker` | `ghcr.io/nicolaslallier/ea-pipelines:${EA_IMAGE_TAG}@${EA_PIPELINES_DIGEST:?}` | `default` + `infra-net` (joint l'API sous `ea-api`) | aucun | aucun |

- **Un serveur Prefect propre à EA, en SQLite.** L'état de Prefect (déploiements, passages,
  artefacts) est jetable : le perdre ne perd rien du modèle, et la flow suivante, idempotente, refait
  le travail. Aucun port publié, aucun vhost, interface coupée (`PREFECT_UI_ENABLED=false`) ; un
  passage à la main est `docker exec <worker> prefect deployment run <flow>/<déploiement>`, et ce
  qu'il a fait se lit dans l'artefact tableau de la flow. `PREFECT_SERVER_API_AUTH_STRING` ferme
  l'API même aux conteneurs de la pile.
- **Le worker ne reçoit que ses `PIPELINES_*`, plus `PREFECT_API_URL` et
  `PREFECT_API_AUTH_STRING`** — jamais `EA_POSTGRES_PASSWORD`, `EA_S3_*`, ni `EA_EXTERNAL_TOKENS`.
  Il passe par l'API, jamais à côté. `pipelines/tests/test_stack.py` lit la pile déployée et le
  vérifie, contre la liste des champs de `Settings`.
- **`PIPELINES_FLOWS` choisit les flows servies, et un registre dit comment.**
  `pipelines/registry.py` tient une entrée par flow : la flow, le nom de son déploiement, son cron
  (fuseau `America/Toronto`), les réglages qu'elle exige et les paramètres d'un passage planifié ;
  chaque déploiement a `concurrency_limit=1`. Ajouter une flow au worker est une entrée là, plus son
  nom dans `PIPELINES_FLOWS`. Au démarrage, un nom inconnu ou un réglage manquant d'une flow servie
  arrête `python -m pipelines` en nommant **chaque** variable — pas le premier passage planifié,
  des heures plus tard, dans un journal.

  | Flow | Déploiement | Planification | Exige |
  |---|---|---|---|
  | `rafraichir-references` | `quotidien` | `0 5 * * *` | (le seul secret commun) |
  | `alimenter-catalogue` | `manuel` | aucune | `PIPELINES_LITELLM_API_KEY`, `PIPELINES_S3_ACCESS_KEY`, `PIPELINES_S3_SECRET_KEY` |

  La pile déployée sert `PIPELINES_FLOWS=${PIPELINES_FLOWS:-rafraichir-references}`.
  `alimenter-catalogue` reste hors production : la brancher sur le LiteLLM de l'Infra demande les
  alias `smart`/`fast` là-bas, hors de ce lot.
- **`Settings` n'exige plus que le secret commun** (`PIPELINES_EA_CLIENT_SECRET`) ; les clés propres
  à une flow sont facultatives, et `Settings.require(nom)` les rend ou lève `MissingSettingError` en
  nommant la variable — c'est ce qu'appellent `llm_client` et `s3_client`. Une variable vide est une
  variable absente (`env_ignore_empty`) : la pile écrira `${VAR:-}` pour une flow qu'elle ne sert pas.
  `PIPELINES_S3_CA_CERT` devient `PIPELINES_CA_CERT` (l'ancien nom reste lu) : la CA de l'Infra
  vérifie Keycloak et l'API, pas seulement S3. Dans la pile, c'est le `configs: infra-ca` que l'API
  monte déjà.
- **Les secrets par OpenBao, chemin `infra/ea`.** `scripts/vault-render-env.sh` lit `infra/env`
  (inchangé) puis `infra/ea` : `PIPELINES_EA_CLIENT_SECRET` et `EA_PREFECT_AUTH_STRING`, obligatoires
  — absente, une clé arrête le rendu en la nommant, et rien n'est écrit ; chemin illisible, même
  arrêt. Une clé propre à une flow (lots suivants : `PIPELINES_GITHUB_TOKEN`…) ira dans la liste
  facultative du même chemin : rendue si le coffre la porte, et c'est alors le registre qui refuse
  une flow servie sans elle.
- **L'image est construite par `images.yml`** comme les deux autres (amd64 et arm64, runners
  natifs) : `pipelines` entre dans la matrice. Son Python suit celui de l'image du serveur Prefect
  (3.12), pour lequel les roues du lock existent ; `test_stack.py` lie les deux, et Dependabot ne
  monte plus le Python mineur de `pipelines/` seul (comme pour `backend/`).

### Ordre du premier passage

GHCR crée un nouveau paquet **privé** : le mini ne peut pas le tirer et `portainer-stack.sh` ne lit
pas son digest anonymement. À la fusion, Images construit les trois composants puis `publish` les
réunit ; Deploy ne part qu'après le succès d'Images (`workflow_run`) et résout `sha-<commit>` des
trois. Le paquet doit donc exister **et être public avant la fusion** :

1. `gh workflow run images.yml --ref <branche de la PR>` : pousse `ea-*:sha-<commit de la branche>`
   sans toucher `latest` (`ON_MAIN` faux) et sans Deploy (qui ne suit que `main` et un `push`).
2. Rendre public le paquet `ea-pipelines` (GitHub → Packages → Package settings).
3. Mettre `PIPELINES_EA_CLIENT_SECRET` et `EA_PREFECT_AUTH_STRING` dans `infra/ea`, et donner à la
   politique `ea-deploy` la lecture de `infra/data/ea`.
4. Fusionner : Images, puis Deploy, recrée la pile avec deux services de plus.

Un oubli de 2 ou 3 fait échouer Deploy **avant** Portainer, avec un message qui le nomme : la pile
en ligne reste celle d'avant.

**Deploy attend que `prefect` soit sain** (le worker en dépend, `condition: service_healthy`) : le
healthcheck lui laisse `start_period` 30 s puis 10 essais à 10 s, soit **jusqu'à 130 s** de plus
qu'avant au redéploiement, et un `prefect` qui ne devient jamais sain fait échouer le redéploiement.

### Retour arrière

- **Vers un tag d'avant cette décision** : `ea-pipelines` n'y existe pas, et `make app-up` ne résout
  les digests que pour le tag demandé. Un retour arrière vers un `sha-<commit>` antérieur donne donc
  `EA_BACKEND_DIGEST` et `EA_FRONTEND_DIGEST` explicitement (terminal ou `deploy/ea.env`), et
  `EA_PIPELINES_DIGEST` celui d'une image `ea-pipelines` existante, tant que la pile la déclare.
- **Un revert de ce commit** redéploie une pile sans `prefect` ni `worker`, mais `portainer-stack.sh`
  redéploie avec `Prune: false` : les deux conteneurs restent, **orphelins**, et continuent de
  tourner. Ils se retirent à la main dans Portainer (environnement 7), avec le volume
  `ea-prefect-data` si on n'en veut plus.

## Alternatives envisagées et écartées

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| Une pile `ea-pipelines` séparée | Un worker cassé ne bloque pas un déploiement de l'API | Un second script, un second Deploy, une seconde résolution de digests ; deux piles sur une même version du code | Écarté |
| Le Prefect de l'Infra | Rien à déployer | Son jeton vaut root sur le laptop ; ses flows et les nôtres mêlées | Écarté |
| Prefect sur le PostgreSQL de l'Infra | État durable | La base `prefect` est prise ; une base de plus à provisionner pour un état jetable | Écarté |
| Publier le port ou un vhost de Prefect | L'interface pour suivre les passages | Une surface de plus pour un besoin qui n'existe pas encore ; l'artefact suffit | Remis à plus tard (point ouvert 7) |
| Rendre tous les secrets obligatoires dans `Settings` | Simple | Le worker de production exigerait une clé LiteLLM qu'il n'utilise pas | Écarté |

## Conséquences

- **Un `:?` de plus bloque tout déploiement** : sans `infra/ea`, Deploy échoue au rendu des secrets,
  l'API et le SPA ne sont plus redéployés non plus. C'est le coût de la pile unique, payé une fois.
- **Un worker en boucle de redémarrage n'arrête pas l'API**, mais bruite Portainer : un
  `PIPELINES_FLOWS` qui nomme une flow sans ses réglages en est la cause attendue, et son journal
  nomme la variable. **Deploy reste vert** dans ce cas : Portainer a démarré le conteneur, il ne
  surveille pas qu'il reste debout. La vérification après fusion se fait donc dans Portainer, pas
  dans le statut du workflow.
- **Une construction ratée d'`ea-pipelines` fait échouer Images**, donc aucun Deploy : le couplage
  de la pile unique vaut aussi pour la construction.
- **Un cron manqué n'est pas rattrapé** (le mini s'arrête parfois) : les flows sont idempotentes, la
  suivante suffit.
- **Le Python de `pipelines/` est désormais 3.12, comme celui du serveur Prefect** ; le changer se
  fait à la main, avec le tag du serveur.
- **Vérification après la fusion** (ce qui fera passer `0028` et cette décision à *Accepté*) : dans Portainer,
  environnement 7, `worker` est `running` et son journal liste `rafraichir-references/quotidien` ;
  `/health` de l'API reste `ok` ; le lendemain 5 h, l'artefact `rafraichir-references` existe.
  Vérifié avant la fusion sur une copie locale (image construite ici, Prefect SQLite, mêmes
  variables) : déploiement servi, cron `0 5 * * *` en `America/Toronto`, limite 1, API Prefect
  refusée sans la chaîne d'auth (401), environnement du worker limité à ses `PIPELINES_*` et à Prefect.
- **Ce qui reste de `0028` hors production** : la pile locale `pipelines/docker-compose.yml`
  (Prefect sur PostgreSQL, LiteLLM, le worker construit ici) reste l'outil de développement
  d'`alimenter-catalogue`.

## Références

- ADR liés : [0028](0028-pipelines-python-dans-le-depot-ea.md) (amendé),
  [0032](0032-authentification-par-keycloak.md), [0044](0044-un-runner-auto-heberge-deploie-sur-push.md),
  [0078](0078-ea-tourne-sur-le-mac-mini.md),
  [0079](0079-images-construites-par-github-tirees-de-ghcr.md),
  [0080](0080-main-protegee-par-un-ruleset.md)
- Code concerné : `pipelines/src/pipelines/registry.py`, `pipelines/src/pipelines/settings.py`,
  `deploy/ea.stack.yml`, `scripts/vault-render-env.sh`, `scripts/portainer-stack.sh`,
  `.github/workflows/images.yml`
