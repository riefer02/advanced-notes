#!/usr/bin/env bash
# One-off encrypted PostgreSQL backup. See docs/incident-runbook.md.
set -euo pipefail

mode="${1:---plan}"
if [[ $# -gt 1 || ( "$mode" != --plan && "$mode" != --run ) ]]; then
  echo "Usage: $0 [--plan|--run]" >&2
  exit 2
fi

if [[ -n "${BACKUP_S3_URI:-}" && "$BACKUP_S3_URI" != s3://* ]]; then
  echo "BACKUP_S3_URI must be an s3:// destination." >&2
  exit 2
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
out="${BACKUP_DIR:-.local/backups}/chisos-${stamp}.pgdump.gpg"

printf 'Encrypted archive: %s\n' "$out"
if [[ -n "${BACKUP_S3_URI:-}" ]]; then
  printf 'Encrypted upload: %s/%s\n' "${BACKUP_S3_URI%/}" "$(basename "$out")"
fi

if [[ "$mode" == --plan ]]; then
  echo "Dry run. Re-run with --run to execute."
  exit 0
fi

if [[ -z "${PGSERVICE:-}" && ( -z "${PGHOST:-}" || -z "${PGDATABASE:-}" ) ]]; then
  echo "Configure PGSERVICE or set both PGHOST and PGDATABASE." >&2
  exit 2
fi
if [[ -z "${BACKUP_RECIPIENT_FILE:-}" || ! -r "$BACKUP_RECIPIENT_FILE" ]]; then
  echo "BACKUP_RECIPIENT_FILE must point to a readable GPG public key." >&2
  exit 2
fi

umask 077
mkdir -p "$(dirname "$out")"
partial="$(mktemp "${out}.tmp.XXXXXX")"
trap 'rm -f -- "$partial"' EXIT
pg_dump --format=custom --no-password --lock-wait-timeout=10s |
  gpg --batch --no-tty --yes --encrypt --recipient-file "$BACKUP_RECIPIENT_FILE" --output "$partial"
ln -- "$partial" "$out"
printf 'Wrote %s\n' "$out"

if [[ -n "${BACKUP_S3_URI:-}" ]]; then
  aws s3 cp --only-show-errors "$out" "${BACKUP_S3_URI%/}/$(basename "$out")"
  printf 'Uploaded to %s/%s\n' "${BACKUP_S3_URI%/}" "$(basename "$out")"
fi
