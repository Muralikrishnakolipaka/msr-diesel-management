#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
set -a; source .env; set +a
stamp="$(date +%F_%H%M%S)"
file="backups/${POSTGRES_DB}_${stamp}.dump"
docker compose exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$file"
gzip "$file"
find backups -type f -name '*.dump.gz' -mtime +30 -delete
echo "Backup created: ${file}.gz"
