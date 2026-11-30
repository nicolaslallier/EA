#!/usr/bin/env bash
# Rend les SECRETS de deploy/ea.env depuis OpenBao (KV v2) : la source du mot de
# passe de la base et du secret S3 devient le coffre, plus une copie faite à la
# main. Deux chemins : infra/env, partagé avec l'Infra (base, S3), et infra/ea,
# propre à EA (le worker des pipelines, docs/adr/0090). Les autres lignes du
# fichier (clé d'accès…) sont laissées telles quelles. Même jeton que
# `make vault-env` de l'Infra ; sa politique `ea-deploy` doit lire les deux.
#
# Une clé obligatoire absente arrête tout, en la nommant, et rien n'est écrit.
# Une clé facultative (celle d'une flow que la stack ne sert pas par défaut)
# est rendue si le coffre la porte ; sinon la stack applique son défaut, et le
# worker refuse de démarrer en la nommant si une flow servie l'exige.
#
# Usage : scripts/vault-render-env.sh   (EA_STACK_ENV, INFRA_DIR, VAULT_URL)
# Dans GitHub Actions (docs/adr/0044) : BAO_TOKEN vient d'un secret du dépôt et
# VAULT_CA_CERT est la CA montée dans le runner ; .openbao.env n'est pas lu.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."

OUT="${EA_STACK_ENV:-deploy/ea.env}"
INFRA_DIR="${INFRA_DIR:-$HOME/OpenCode/Infra}"
VAULT_URL="${VAULT_URL:-https://vault.infra.famillelallier.net}"
# variable de la stack EA <- clé du coffre, par chemin
ENV_REQUIRED="EA_POSTGRES_PASSWORD=EA_DB_PASSWORD EA_S3_SECRET_KEY=EA_S3_SECRET_KEY"
# Réglages facultatifs (docs/adr/0082) : rendus si le coffre les porte, sinon la
# stack applique son défaut. Une valeur objet (JSON) s'écrit sur une ligne.
ENV_OPTIONAL="EA_QUALITY_REQUIRED=EA_QUALITY_REQUIRED EA_APPROVAL_SEPARATION=EA_APPROVAL_SEPARATION"
# Le worker et son serveur Prefect (docs/adr/0090) : utiles à toute flow servie.
# Les réglages propres à une flow vont dans EA_OPTIONAL : sans eux, c'est le
# registre du worker qui refuse une flow servie, en les nommant.
# decouvrir-homelab (docs/adr/0092) : le jeton de la façade d'inventaire, et de
# quoi basculer le passage planifié du passage à blanc au vrai sans commit.
# PIPELINES_FLOWS : la liste des flows servies, choisie dans le coffre ; absente,
# la pile garde son défaut (rafraichir-references). PIPELINES_DISCOVERY_IGNORE :
# ce que decouvrir-homelab laisse de côté, `cible:glob` séparés par des virgules ;
# absente, rien n'est exclu.
EA_REQUIRED="PIPELINES_EA_CLIENT_SECRET=PIPELINES_EA_CLIENT_SECRET EA_PREFECT_AUTH_STRING=EA_PREFECT_AUTH_STRING"
EA_OPTIONAL="PIPELINES_INVENTORY_TOKEN=PIPELINES_INVENTORY_TOKEN PIPELINES_DISCOVERY_DRY_RUN=PIPELINES_DISCOVERY_DRY_RUN PIPELINES_DRIFT_GRACE_DAYS=PIPELINES_DRIFT_GRACE_DAYS PIPELINES_DRIFT_MAX_RATIO=PIPELINES_DRIFT_MAX_RATIO PIPELINES_FLOWS=PIPELINES_FLOWS PIPELINES_DISCOVERY_IGNORE=PIPELINES_DISCOVERY_IGNORE"

die() { echo "vault-render-env.sh: $*" >&2; exit 1; }
CA="${VAULT_CA_CERT:-$INFRA_DIR/certs/infra-ca.crt}"
if [ -z "${BAO_TOKEN:-}" ]; then
  [ -f "$INFRA_DIR/.openbao.env" ] || die "$INFRA_DIR/.openbao.env introuvable (make vault-init dans l'Infra)."
  # shellcheck disable=SC1091
  BAO_TOKEN="$(. "$INFRA_DIR/.openbao.env" && printf %s "${BAO_TOKEN:?BAO_TOKEN absent}")"
fi
command -v jq >/dev/null || die "jq est requis."

# Le jeton de Deploy est périodique : 32 jours sans renouvellement et il expire
# (celui du 2026-10-12 l'a fait, et Deploy a lu un 403). Chaque passage le
# renouvelle donc. Un jeton sans bail (root) refuse : la lecture seule tranche.
printf 'header = "X-Vault-Token: %s"\n' "$BAO_TOKEN" \
  | curl -fsS -m 10 --cacert "$CA" -K - -X POST -o /dev/null "$VAULT_URL/v1/auth/token/renew-self" \
  || echo "vault-render-env.sh: jeton non renouvelé (pas de bail ?) — lecture quand même." >&2

# Le jeton passe par un fichier de config curl lu sur stdin, jamais par argv.
read_path() { # <chemin KV, ex. infra/env> — ses clés, en JSON
  printf 'header = "X-Vault-Token: %s"\n' "$BAO_TOKEN" \
    | curl -fsS -m 10 --cacert "$CA" -K - "$VAULT_URL/v1/${1%%/*}/data/${1#*/}" \
    | jq -c .data.data
}

[ -f "$OUT" ] || : > "$OUT"
chmod 600 "$OUT"
tmpdir="$(mktemp -d)"; trap 'rm -rf "$tmpdir"' EXIT
tmp="$tmpdir/env"
cp "$OUT" "$tmp"

put() { # <variable> <valeur> — remplace la ligne de la variable dans $tmp
  grep -v "^$1=" "$tmp" > "$tmpdir/env.n" || true
  printf '%s=%s\n' "$1" "$2" >> "$tmpdir/env.n"; mv "$tmpdir/env.n" "$tmp"
}

render() { # <chemin> <obligatoires> <facultatives>
  local path="$1" secret pair var key val
  secret="$(read_path "$path")" || die "$path illisible (scellé ? jeton expiré ? chemin absent ? politique ea-deploy ?)."
  for pair in $2; do
    var="${pair%%=*}"; key="${pair#*=}"
    val="$(jq -er --arg k "$key" '.[$k]' <<<"$secret")" || die "clé $key absente de $path."
    put "$var" "$val"
    echo "  $var <- $path:$key"
  done
  for pair in $3; do
    var="${pair%%=*}"; key="${pair#*=}"
    jq -e --arg k "$key" 'has($k)' <<<"$secret" >/dev/null || continue
    val="$(jq -r --arg k "$key" '.[$k] | if type == "string" then . else tojson end' <<<"$secret")"
    case "$val" in *$'\n'*) die "clé $key de $path sur plusieurs lignes.";; esac
    put "$var" "$val"
    echo "  $var <- $path:$key"
  done
}

render infra/env "$ENV_REQUIRED" "$ENV_OPTIONAL"
render infra/ea "$EA_REQUIRED" "$EA_OPTIONAL"
# Une liste de flows vide ou mal écrite arrêterait le worker au démarrage, après
# le Deploy : on l'arrête ici, en la nommant, et rien n'est écrit.
if grep -q '^PIPELINES_FLOWS=' "$tmp"; then
  flows="$(grep '^PIPELINES_FLOWS=' "$tmp" | tail -n 1)"; flows="${flows#PIPELINES_FLOWS=}"
  [[ "$flows" =~ ^[a-z0-9-]+(,[a-z0-9-]+)*$ ]] \
    || die "PIPELINES_FLOWS vide ou mal écrite (noms en minuscules séparés par des virgules)."
fi
# De même pour les exclusions de decouvrir-homelab (docs/adr/0092) : vide, rien
# n'est exclu ; sinon des `cible:glob` (network, volume, service, image), un glob
# non vide et sans espace, séparés par des virgules. Le worker relit la même règle.
if grep -q '^PIPELINES_DISCOVERY_IGNORE=' "$tmp"; then
  ignore="$(grep '^PIPELINES_DISCOVERY_IGNORE=' "$tmp" | tail -n 1)"
  ignore="${ignore#PIPELINES_DISCOVERY_IGNORE=}"
  rule='(network|volume|service|image):[^,[:space:]]+'
  [[ -z "$ignore" || "$ignore" =~ ^\ *$rule\ *(,\ *$rule\ *)*$ ]] \
    || die "PIPELINES_DISCOVERY_IGNORE mal écrite (cible:glob séparés par des virgules, cibles network, volume, service, image)."
fi
cat "$tmp" > "$OUT"
