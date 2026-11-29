#!/usr/bin/env bash
# Rend les SECRETS de deploy/ea.env depuis OpenBao (KV v2, infra/env) : la base
# du mot de passe de la base et du secret S3 devient le coffre, plus une copie
# faite à la main. Les autres lignes du fichier (chemin du CA, clé d'accès…)
# sont laissées telles quelles. Même jeton que `make vault-env` de l'Infra.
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
# variable de la stack EA <- clé du coffre
MAP="EA_POSTGRES_PASSWORD=EA_DB_PASSWORD EA_S3_SECRET_KEY=EA_S3_SECRET_KEY"
# Réglages facultatifs (docs/adr/0082) : rendus si le coffre les porte, sinon la
# stack applique son défaut. Une valeur objet (JSON) s'écrit sur une ligne.
OPTIONAL="EA_QUALITY_REQUIRED=EA_QUALITY_REQUIRED EA_APPROVAL_SEPARATION=EA_APPROVAL_SEPARATION"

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
secret="$(printf 'header = "X-Vault-Token: %s"\n' "$BAO_TOKEN" \
  | curl -fsS -m 10 --cacert "$CA" -K - "$VAULT_URL/v1/infra/data/env" \
  | jq -c .data.data)" || die "coffre illisible (scellé ? jeton expiré ?)."

[ -f "$OUT" ] || : > "$OUT"
chmod 600 "$OUT"
tmpdir="$(mktemp -d)"; trap 'rm -rf "$tmpdir"' EXIT
tmp="$tmpdir/env"
cp "$OUT" "$tmp"
for pair in $MAP; do
  var="${pair%%=*}"; key="${pair#*=}"
  val="$(jq -er --arg k "$key" '.[$k]' <<<"$secret")" || die "clé $key absente de infra/env."
  grep -v "^$var=" "$tmp" > "$tmpdir/env.n" || true
  printf '%s=%s\n' "$var" "$val" >> "$tmpdir/env.n"; mv "$tmpdir/env.n" "$tmp"
  echo "  $var <- infra/env:$key"
done
for pair in $OPTIONAL; do
  var="${pair%%=*}"; key="${pair#*=}"
  jq -e --arg k "$key" 'has($k)' <<<"$secret" >/dev/null || continue
  val="$(jq -r --arg k "$key" '.[$k] | if type == "string" then . else tojson end' <<<"$secret")"
  case "$val" in *$'\n'*) die "clé $key de infra/env sur plusieurs lignes.";; esac
  grep -v "^$var=" "$tmp" > "$tmpdir/env.n" || true
  printf '%s=%s\n' "$var" "$val" >> "$tmpdir/env.n"; mv "$tmpdir/env.n" "$tmp"
  echo "  $var <- infra/env:$key"
done
cat "$tmp" > "$OUT"
