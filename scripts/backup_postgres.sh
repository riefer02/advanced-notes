#!/usr/bin/env bash
# PostgreSQL backup stub.
#
# NOT SCHEDULED. This is a manual escape hatch until backups move to a
# dedicated Railway cron service (postgres:18 image) with S3 lifecycle rules.
# It is intentionally opt-in: without --run it only prints the plan.
#
# Usage:
#   DATABASE_URL=postgres://... ./scripts/backup_postgres.sh
#   DATABASE_URL=postgres://... BACKUP_S3_URI=s3://bucket/chisos ./scripts/backup_postgres.sh --run
#
# Restore drill (run monthly, into a scratch database):
#   aws s3 cp "$BACKUP_S3_URI/<file>.dump" .
#   pg_restore --clean --if-exists --no-owner --no-acl -d "$SCRATCH_DATABASE_URL" <file>.dump
#   then verify counts for notes, meals, vinyl_records, and analytics_events.
set -euo pipefail

mode="${1:---plan}"
if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "DATABASE_URL is required" >&2
  exit 2
fi
if [[ "${DATABASE_URL}" == sqlite* ]]; then
  echo "Refusing: DATABASE_URL points at SQLite; this script is for PostgreSQL." >&2
  exit 2
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
out="${BACKUP_DIR:-.}/chisos-${stamp}.dump"
cmd=(pg_dump --format=custom --no-owner --no-acl --file="$out" "$DATABASE_URL")

echo "Plan:"
echo "  ${cmd[*]}"
if [[ -n "${BACKUP_S3_URI:-}" ]]; then
  echo "  aws s3 cp \"$out\" \"${BACKUP_S3_URI%/}/$(basename "$out")\""
fi

if [[ "$mode" != "--run" ]]; then
  echo "Dry run. Re-run with --run to execute."
  exit 0
fi

mkdir -p "$(dirname "$out")"
"${cmd[@]}"
echo "Wrote $out"

if [[ -n "${BACKUP_S3_URI:-}" ]]; then
  aws s3 cp "$out" "${BACKUP_S3_URI%/}/$(basename "$out")"
  echo "Uploaded to ${BACKUP_S3_URI%/}/$(basename "$out")"
fi
