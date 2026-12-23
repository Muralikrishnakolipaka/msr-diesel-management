#!/usr/bin/env bash
set -Eeuo pipefail
if [[ $# -ne 1 || ! -f "$1" ]]; then echo "Usage: $0 backups/file.dump.gz"; exit 1; fi
echo "WARNING: restore overwrites the target database. Take a fresh backup first."
read -r -p "Type RESTORE to continue: " confirm
[[ "$confirm" == "RESTORE" ]] || exit 1
cd "$(dirname "$0")/.."
set -a; source .env; set +a
gunzip -c "$1" | docker compose exec -T db pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists
