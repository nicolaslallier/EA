#!/usr/bin/env bash
# Pilote la stack « ea » (deploy/ea.stack.yml) par l'API du Portainer de
# l'Infra. Portainer clone GitHub main pour le fichier de stack et tire les trois
# images de GHCR, construites par le workflow Images (docs/adr/0079) : rien de
# ce poste n'est monté, seules les variables de deploy/ea.env partent avec la
# requête, plus les digests des images que `up` résout. Même mécanique que
# scripts/portainer-stack.sh du dépôt Infra — voir docs/adr/0027.
#
# La stack ne se pilote que sur le Mac mini, environnement 7 (docs/adr/0078).
# Seule la variable PORTAINER_ENDPOINT_ID du terminal change la cible, jamais le
# fichier de la clé, qui peut être celui de l'Infra. Une stack « ea » déclarée sur
# un autre environnement fait échouer toute commande, sauf `delete` quand la cible
# en a une aussi.
#
# Usage : scripts/portainer-stack.sh up|down|restart|delete|selftest
#   up      crée la stack, ou la redéploie depuis main, avec les images que
#           EA_IMAGE_TAG désigne sur GHCR (`latest` par défaut), épinglées par
#           digest ; EA_BACKEND_DIGEST / EA_FRONTEND_DIGEST / EA_PIPELINES_DIGEST
#           les imposent
#   down    arrête la stack (elle reste déclarée dans Portainer)
#   restart arrête puis relance la stack : les conteneurs sont recréés depuis la
#           définition que Portainer détient déjà — ni clone de main, ni autre
#           image, donc rien de deploy/ea.env que `up` n'y ait mis
#   delete  retire la stack de Portainer
set -euo pipefail
cd "$(dirname "$0")/.."

STACK=ea
REPO_URL=https://github.com/nicolaslallier/EA
REF=refs/heads/main
DEFAULT_ENDPOINT_ID=7 # le Mac mini dans Portainer
COMPOSE_FILE=deploy/ea.stack.yml
# Les trois images, construites par .github/workflows/images.yml (docs/adr/0079) :
# l'API, le SPA et le worker des pipelines (docs/adr/0090). Publiques : le mini
# les tire sans identifiants, et ce script lit leurs digests avec un jeton anonyme.
REGISTRY=ghcr.io
IMAGE=nicolaslallier/ea
COMPONENTS=(backend frontend pipelines)
STACK_ENV="${EA_STACK_ENV:-deploy/ea.env}"
PORTAINER_ENV="${PORTAINER_ENV_FILE:-.portainer.env}"
CURL_IMAGE=curlimages/curl:8.5.0@sha256:08e466006f0860e54fc299378de998935333e0e130a15f6f98482e9f8dab3058

die() { printf 'portainer-stack.sh : %b\n' "$*" >&2; exit 1; }

# Fichier d'environnement → [{name,value}], le format des variables d'une stack.
# Rien n'est interprété : ni `$`, ni commentaire de fin de ligne — un mot de
# passe généré contient les deux. Tolérés : `export `, et une paire de
# guillemets autour de la valeur. Les PORTAINER_* ne partent jamais vers un
# conteneur : la clé est un jeton root sur le démon Docker.
env_parse() { # <fichier> — toutes les variables, PORTAINER_* comprises
  jq -Rn '
    [inputs
     | sub("^export +"; "")
     | select(test("^[A-Za-z_][A-Za-z0-9_]*="))
     | capture("^(?<name>[^=]+)=(?<value>.*)$")
     | .value |= (if test("^\".*\"$") or test("^'"'"'.*'"'"'$") then .[1:-1] else . end)]' <"$1"
}
env_json() { env_parse "$1" | jq '[.[] | select(.name | startswith("PORTAINER_") | not)]'; }
# Même lecture pour .portainer.env : celui de l'Infra, sourcé par le shell là-bas,
# met sa clé entre guillemets — lue brute, elle partait avec, et Portainer répondait 401.
env_get() { env_parse "$1" | jq -r --arg n "$2" '[.[] | select(.name == $n)] | last | .value // empty'; }

# Une variable que la stack a déjà par défaut et que le fichier d'environnement
# redéclare passe quand même, et gagne, sans que rien ne le dise : c'est ainsi
# que `deploy/ea.env` a pu pointer un embedder — un Mac, LM Studio — que le repo
# ne nommait plus nulle part, et le rester d'un déploiement à l'autre
# (docs/adr/0038). On les nomme donc à chaque `up`, avec la valeur remplacée en
# regard. Seules les `:-` y figurent : une `:?` n'a pas de défaut à contredire,
# et ce sont les secrets. Une `:-` vide non plus : ce n'est pas un défaut, c'est
# un réglage facultatif — un secret parfois (EA_EXTERNAL_TOKENS,
# PIPELINES_INVENTORY_TOKEN), que ce journal du Deploy imprimerait en clair.
overrides() { # <env-json> <fichier-compose>
  grep -oE '\$\{[A-Za-z_][A-Za-z0-9_]*:-[^}]+\}' "$2" \
    | sed -E 's/^\$\{([^:]+):-(.*)\}$/\1 \2/' | sort -u \
    | while read -r n d; do
        v="$(jq -r --arg n "$n" \
          'first(.[] | select(.name == $n and .value != "")) | .value' <<<"$1")"
        [ -z "$v" ] || [ "$v" = "$d" ] || printf '  %s=%s (la stack a %s)\n' "$n" "$v" "$d"
      done
}

selftest() {
  local tmp got want
  tmp="$(mktemp -d)"
  printf '%s\n' '# commentaire' '' 'A=1' 'export B="x y"' "C='p\$w#d'" 'EMPTY=' \
    'PORTAINER_API_KEY=secret' '  INDENTED=no' >"$tmp/env"
  got="$(env_json "$tmp/env" | jq -c .)"
  want='[{"name":"A","value":"1"},{"name":"B","value":"x y"},{"name":"C","value":"p$w#d"},{"name":"EMPTY","value":""}]'
  [ "$got" = "$want" ] || die "selftest : env_json\n  obtenu : $got\n  attendu : $want"
  printf '%s\n' "PORTAINER_API_KEY='ptr_x'" 'PORTAINER_API_KEY="ptr_y"' >"$tmp/portainer"
  got="$(env_get "$tmp/portainer" PORTAINER_API_KEY)$(env_get "$tmp/portainer" PORTAINER_ENDPOINT_ID)"
  [ "$got" = ptr_y ] || die "selftest : env_get\n  obtenu : $got\n  attendu : ptr_y"
  rm -rf "$tmp"

  # overrides : ne nomme que ce qui contredit un défaut de la stack — pas une
  # variable absente, pas une variable qui répète le défaut, pas une `:?`.
  tmp="$(mktemp -d)"
  printf '%s\n' '    EA_EMBEDDINGS_BASE_URL: ${EA_EMBEDDINGS_BASE_URL:-http://192.168.2.10:11434/v1}' \
    '    EA_S3_BUCKET: ${EA_S3_BUCKET:-ea-catalogue}' \
    '    EA_S3_ENDPOINT: ${EA_S3_ENDPOINT:-minio:9000}' \
    '    EA_S3_ACCESS_KEY: ${EA_S3_ACCESS_KEY:?obligatoire}' \
    '    PIPELINES_INVENTORY_TOKEN: ${PIPELINES_INVENTORY_TOKEN:-}' >"$tmp/stack.yml"
  got="$(overrides '[{"name":"EA_EMBEDDINGS_BASE_URL","value":"http://192.168.2.35:1234/v1"},
                     {"name":"EA_S3_BUCKET","value":"ea-catalogue"},
                     {"name":"EA_S3_ACCESS_KEY","value":"ea-api"},
                     {"name":"PIPELINES_INVENTORY_TOKEN","value":"jeton-secret"}]' "$tmp/stack.yml")"
  rm -rf "$tmp"
  want='  EA_EMBEDDINGS_BASE_URL=http://192.168.2.35:1234/v1 (la stack a http://192.168.2.10:11434/v1)'
  [ "$got" = "$want" ] || die "selftest : overrides\n  obtenu : $got\n  attendu : $want"

  echo "portainer-stack.sh : selftest ok"
}

# Deux façons de joindre Portainer (docs/adr/0027, docs/adr/0045).
# - PORTAINER_URL absent : curl tourne dans un conteneur jetable sur infra-net et
#   parle à portainer:9443 directement (poste qui héberge l'Infra, `make app-up`).
# - PORTAINER_URL=https://… : curl tourne ici, sans Docker — le cas du runner
#   GitHub, qui n'est pas sur l'hôte de l'Infra. Le certificat est vérifié contre
#   PORTAINER_CA_CERT ou INFRA_CA_CERT ; sans CA, seul PORTAINER_INSECURE=1 lève
#   la vérification, avec un avertissement.
# Dans les deux cas la clé arrive à curl par -K (un fichier), jamais en argument,
# donc jamais dans une liste de processus. Ce script ne s'exécute jamais sous
# `set -x`, qui l'afficherait.
CURL_CFG=""
CURL_TLS=()
direct_setup() {
  case "$PORTAINER_URL" in
    https://*) ;;
    *) die "PORTAINER_URL doit être en https:// (la clé d'API voyagerait en clair)" ;;
  esac
  PORTAINER_URL="${PORTAINER_URL%/}"
  local ca="${PORTAINER_CA_CERT:-${INFRA_CA_CERT:-}}"
  if [ -n "$ca" ]; then
    [ -r "$ca" ] || die "certificat d'autorité illisible : $ca"
    CURL_TLS=(--cacert "$ca")
  elif [ "${PORTAINER_INSECURE:-}" = 1 ]; then
    echo "portainer-stack.sh : AVERTISSEMENT — certificat de $PORTAINER_URL NON vérifié (PORTAINER_INSECURE=1)" >&2
    CURL_TLS=(-k)
  else
    die "aucune CA pour vérifier $PORTAINER_URL — PORTAINER_CA_CERT=<infra-ca.crt> (ou INFRA_CA_CERT), ou PORTAINER_INSECURE=1 pour renoncer à la vérification"
  fi
}
direct_key() { # écrit la config curl (mode 600) ; supprimée à la sortie
  CURL_CFG="$(umask 077 && mktemp)"
  trap 'rm -f "$CURL_CFG"' EXIT
  # Un secret collé garde souvent un saut de ligne ou un CR de fin : dans la
  # config curl, il casse l'en-tête et Portainer répond « Invalid JWT token ».
  PORTAINER_API_KEY="${PORTAINER_API_KEY//[[:space:]]/}"
  printf 'header = "X-API-Key: %s"\n' "$PORTAINER_API_KEY" >"$CURL_CFG"
}
api_direct() { # <méthode> <chemin> [corps-json]
  local out
  out="$(printf '%s' "${3:-}" | curl -sS "${CURL_TLS[@]}" -K "$CURL_CFG" --fail-with-body -X "$1" \
    -H "Content-Type: application/json" --data-binary @- "$PORTAINER_URL/api$2" 2>&1)" \
    || { printf '%s\n' "${out//$PORTAINER_API_KEY/***}" >&2; die "$1 $2 a échoué (Portainer joignable à $PORTAINER_URL ? clé de ${#PORTAINER_API_KEY} caractères)"; }
  printf '%s' "$out"
}
# La clé entre par la première ligne de stdin, le corps suit — pas par
# `-e PORTAINER_API_KEY` : depuis WSL, le docker.exe de Windows ne voit pas
# l'environnement du shell, et une clé vide ne se signale que par « A valid
# authorization token is missing ».
api() { # <méthode> <chemin> [corps-json]
  if [ -n "${PORTAINER_URL:-}" ]; then api_direct "$@"; return; fi
  printf '%s\n%s' "$PORTAINER_API_KEY" "${3:-}" | docker run --rm -i --network infra-net \
    --entrypoint sh "$CURL_IMAGE" -c '
      IFS= read -r key
      printf "header = \"X-API-Key: %s\"\n" "$key" >/tmp/curl.cfg
      out="$(curl -sSk -K /tmp/curl.cfg --fail-with-body -X "$1" \
        -H "Content-Type: application/json" \
        --data-binary @- "https://portainer:9443/api$2" 2>&1)" \
        || { printf "%s\n" "$out" >&2; exit 1; }
      printf "%s" "$out"' sh "$1" "$2" \
    || die "$1 $2 a échoué (Portainer tourne ? make portainer-up dans l'Infra)"
}

# Le digest de l'index multi-architecture que <tag> désigne, par l'API du
# registre et un jeton anonyme (paquet public) : ni Docker, ni identifiants.
ghcr_digest() { # <dépôt> <tag>
  local token
  token="$(curl -sSf "https://$REGISTRY/token?scope=repository:$1:pull" | jq -r '.token // empty')" || return 1
  [ -n "$token" ] || return 1
  curl -sSfI -H "Authorization: Bearer $token" \
    -H "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json" \
    "https://$REGISTRY/v2/$1/manifests/$2" \
    | tr -d '\r' | sed -n 's/^[Dd]ocker-[Cc]ontent-[Dd]igest: *//p' | grep -E '^sha256:[0-9a-f]{64}$'
}

cmd="${1:-}"
case "$cmd" in
  selftest) selftest; exit 0 ;;
  up|down|restart|delete) ;;
  *) die "usage : scripts/portainer-stack.sh up|down|restart|delete|selftest" ;;
esac

# Refus de l'URL ou du TLS avant tout le reste : rien ne part vers Portainer.
[ -z "${PORTAINER_URL:-}" ] || direct_setup

# Avant tout appel à Portainer : un fichier incomplet se refuse ici, en clair,
# plutôt que dans une réponse d'API. Les variables marquées `:?` sont lues dans
# la stack même, pour que la liste ne puisse pas diverger.
if [ "$cmd" = up ]; then
  [ -f "$STACK_ENV" ] || die "$STACK_ENV introuvable — cp deploy/ea.env.example $STACK_ENV, puis le remplir"
  env="$(env_json "$STACK_ENV")"

  # Ce que ce fichier impose par-dessus la stack, en clair : un défaut corrigé
  # dans le repo ne sert à rien tant qu'une ligne d'ici le recouvre.
  redefined="$(overrides "$env" "$COMPOSE_FILE")"
  [ -z "$redefined" ] || printf 'portainer-stack.sh : %s redéfinit des valeurs par défaut de la stack :\n%s' \
    "$STACK_ENV" "$redefined"

  # Les images : un digest donné (terminal, puis fichier) est gardé tel quel —
  # c'est un retour arrière ; sinon celui que le tag désigne sur GHCR, lu ici,
  # pour que la stack tourne sur des octets nommés et non sur un tag qui bouge.
  tag="${EA_IMAGE_TAG:-$(jq -r 'first(.[] | select(.name == "EA_IMAGE_TAG")) | .value // empty' <<<"$env")}"
  tag="${tag:-latest}"
  [[ "$tag" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]] || die "EA_IMAGE_TAG n'est pas un tag d'image : $tag"
  env="$(jq --arg v "$tag" '[.[] | select(.name != "EA_IMAGE_TAG")] + [{name: "EA_IMAGE_TAG", value: $v}]' <<<"$env")"
  for c in "${COMPONENTS[@]}"; do
    var="EA_$(tr '[:lower:]' '[:upper:]' <<<"$c")_DIGEST"
    digest="${!var:-$(jq -r --arg n "$var" 'first(.[] | select(.name == $n)) | .value // empty' <<<"$env")}"
    if [ -z "$digest" ]; then
      digest="$(ghcr_digest "$IMAGE-$c" "$tag")" \
        || die "aucun digest pour $REGISTRY/$IMAGE-$c:$tag sur GHCR (image poussée par le workflow Images ? paquet public ?)"
      echo "portainer-stack.sh : $REGISTRY/$IMAGE-$c:$tag = $digest"
    fi
    [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || die "$var n'a pas la forme sha256:<64 hexadécimaux> : $digest"
    env="$(jq --arg n "$var" --arg v "$digest" '[.[] | select(.name != $n)] + [{name: $n, value: $v}]' <<<"$env")"
  done

  missing="$(grep -oE '\$\{[A-Za-z_][A-Za-z0-9_]*:\?' "$COMPOSE_FILE" | sed -E 's/^\$\{(.*):\?$/\1/' | sort -u |
    while read -r n; do
      jq -e --arg n "$n" 'any(.[]; .name == $n and .value != "")' <<<"$env" >/dev/null || printf '%s ' "$n"
    done)"
  [ -z "$missing" ] || die "à renseigner dans $STACK_ENV : $missing"
fi

# La clé vient de l'environnement, ou à défaut de .portainer.env (ignoré par
# git). Le Portainer est celui de l'Infra : son .portainer.env convient aussi,
# PORTAINER_ENV_FILE=~/OpenCode/Infra/.portainer.env.
if [ -z "${PORTAINER_API_KEY:-}" ]; then
  [ -f "$PORTAINER_ENV" ] \
    || die "$PORTAINER_ENV introuvable — y mettre PORTAINER_API_KEY=… (Portainer → My account → Access tokens)"
  PORTAINER_API_KEY="$(env_get "$PORTAINER_ENV" PORTAINER_API_KEY)"
fi
[ -n "$PORTAINER_API_KEY" ] || die "PORTAINER_API_KEY vide dans $PORTAINER_ENV"
export PORTAINER_API_KEY
[ -z "${PORTAINER_URL:-}" ] || direct_key

eid="${PORTAINER_ENDPOINT_ID:-$DEFAULT_ENDPOINT_ID}"
[[ "$eid" =~ ^[0-9]+$ ]] || die "PORTAINER_ENDPOINT_ID doit être un nombre : $eid"
stacks="$(api GET /stacks)"
# Portainer accepte le même nom sur deux environnements : deux « ea » migreraient
# la même base.
elsewhere="$(jq -r --arg n "$STACK" --argjson e "$eid" \
  'first(.[] | select(.Name == $n and .EndpointId != $e) | .EndpointId) // empty' <<<"$stacks")"
stack="$(jq -c --arg n "$STACK" --argjson e "$eid" \
  'first(.[] | select(.Name == $n and .EndpointId == $e)) // empty' <<<"$stacks")"
# En double, `delete` retire celle de la cible : sans cela, aucune commande ne
# sortirait de cet état.
[ -z "$elsewhere" ] || { [ "$cmd" = delete ] && [ -n "$stack" ]; } \
  || die "stack '$STACK' déclarée sur l'environnement $elsewhere, la cible est $eid — l'y retirer d'abord : PORTAINER_ENDPOINT_ID=$elsewhere scripts/portainer-stack.sh delete"
sid=""
[ -z "$stack" ] || sid="$(jq -r .Id <<<"$stack")"

case "$cmd" in
  up)
    # Portainer déploie GitHub main, pas cette copie de travail : on le dit.
    remote="$(git ls-remote origin "$REF" 2>/dev/null | cut -c1-7)" || true
    echo "portainer-stack.sh : déploie $REPO_URL main${remote:+ @ $remote} (un commit non poussé n'y est pas)"

    if [ -z "$sid" ]; then
      # Sans AutoUpdate : un polling de main redéploierait avec les digests que
      # Portainer détient déjà, donc l'ancien code sous le nouveau fichier
      # (docs/adr/0079). Déployer, c'est ce `up`, ou le workflow Deploy.
      body="$(jq -n --arg name "$STACK" --arg url "$REPO_URL" --arg ref "$REF" --arg file "$COMPOSE_FILE" --argjson env "$env" \
        '{Name: $name, RepositoryURL: $url, RepositoryReferenceName: $ref,
          ComposeFile: $file, RepositoryAuthentication: false, Env: $env}')"
      api POST "/stacks/create/standalone/repository?endpointId=$eid" "$body" >/dev/null
      echo "portainer-stack.sh : stack '$STACK' créée"
    else
      if [ "$(jq -r .Status <<<"$stack")" = 2 ]; then
        api POST "/stacks/$sid/start?endpointId=$eid" >/dev/null
      fi
      # Les réglages Git d'abord, sans AutoUpdate : Portainer arrête alors le
      # polling qu'un `up` d'avant la 0079 avait posé.
      body="$(jq -n --arg ref "$REF" --argjson env "$env" \
        '{RepositoryReferenceName: $ref, RepositoryAuthentication: false, Env: $env,
          Prune: false}')"
      api POST "/stacks/$sid/git?endpointId=$eid" "$body" >/dev/null
      body="$(jq -n --arg ref "$REF" --argjson env "$env" \
        '{RepositoryReferenceName: $ref, RepositoryAuthentication: false, Env: $env,
          Prune: false, RepullImageAndRedeploy: false}')"
      api PUT "/stacks/$sid/git/redeploy?endpointId=$eid" "$body" >/dev/null
      echo "portainer-stack.sh : stack '$STACK' redéployée"
    fi
    ;;
  down)
    [ -n "$sid" ] || die "aucune stack '$STACK' dans Portainer"
    if [ "$(jq -r .Status <<<"$stack")" = 2 ]; then
      echo "portainer-stack.sh : stack '$STACK' déjà arrêtée"; exit 0
    fi
    api POST "/stacks/$sid/stop?endpointId=$eid" >/dev/null
    echo "portainer-stack.sh : stack '$STACK' arrêtée"
    ;;
  # Portainer arrête une stack compose par un `down` et la relance par un
  # `up -d` : les conteneurs sont donc recréés, et relisent la configuration et
  # sondent leurs magasins comme à tout démarrage (docs/adr/0037). Une stack
  # déjà arrêtée est simplement relancée — `stop` sur elle répondrait une
  # erreur, et le résultat demandé est le même.
  restart)
    [ -n "$sid" ] || die "aucune stack '$STACK' dans Portainer"
    if [ "$(jq -r .Status <<<"$stack")" = 2 ]; then
      echo "portainer-stack.sh : stack '$STACK' arrêtée, relance seule"
    else
      api POST "/stacks/$sid/stop?endpointId=$eid" >/dev/null
    fi
    api POST "/stacks/$sid/start?endpointId=$eid" >/dev/null
    echo "portainer-stack.sh : stack '$STACK' relancée"
    ;;
  delete)
    [ -n "$sid" ] || { echo "portainer-stack.sh : aucune stack '$STACK' dans Portainer"; exit 0; }
    api DELETE "/stacks/$sid?endpointId=$eid" >/dev/null
    echo "portainer-stack.sh : stack '$STACK' retirée de Portainer"
    ;;
esac
