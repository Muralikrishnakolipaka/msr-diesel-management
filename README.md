# MSR Diesel Management – initial production-oriented foundation

This package is a starting implementation for VirtualBox testing. It includes Flask login, admin site/user creation, site-scoped manager access, daily HSD stock and multi-vehicle entry, PostgreSQL, Docker Compose and backup/restore scripts.

## Before starting
1. Install Docker Engine and Compose plugin on Ubuntu.
2. Copy `.env.example` to `.env`.
3. Set unique long random secrets and passwords. Do not use example values.
4. Keep `.env` out of Git and restrict permissions: `chmod 600 .env`.
5. This initial build is not yet a complete production release: add tested edit/deactivate workflows, audit log UI, rate limiting, HTTPS reverse proxy, monitoring, offsite backup, automated restore tests and Superset Guest Token service before real company use.

## Start
```bash
cp .env.example .env
# Edit .env and set all secrets
chmod 600 .env
docker compose build
docker compose up -d
docker compose exec web flask --app wsgi:app db init
docker compose exec web flask --app wsgi:app db migrate -m "initial schema"
docker compose exec web flask --app wsgi:app db upgrade
docker compose exec web flask --app wsgi:app create-admin
```
Open `http://VM-IP:5000`.

## Backup
```bash
chmod +x scripts/*.sh
./scripts/backup.sh
```
Restore only after taking a fresh backup:
```bash
./scripts/restore.sh backups/your-file.dump.gz
```

## Important design note
One HSD stock row per site/date is enforced. Vehicle HSD is summed as used HSD. This assumes vehicle HSD quantities represent all site diesel used that day. Confirm this operational rule with the company before production. The next day's opening stock must be derived/validated from the prior closing balance; the current foundation records the entered opening and does not yet implement automatic carry-forward or historical cascading recalculation.

SMR, CMR and HRS/KLM are stored as text until their meanings and units are confirmed. Superset embedding is intentionally not enabled until a secure server-side Guest Token integration and row-level access policy are configured.
