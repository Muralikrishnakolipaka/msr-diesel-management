# MSR Diesel Management

A Flask and PostgreSQL web application for managing diesel operations and Plant & Machinery records across project sites.

## 1. Project overview

The application provides:

- User login and role-based access.
- Administrator management of project sites and users.
- Site-scoped access for site managers.
- Daily HSD stock and vehicle-wise diesel entries.
- Daily report printing and Excel export.
- HSD stock ledger with balance tracking.
- Plant & Machinery asset register.
- Plant & Machinery overview with site-wise and asset-wise summaries.
- Insurance expiry overview and machinery status summaries.
- PostgreSQL database persistence.
- Docker-based deployment using Gunicorn.

## 2. Technology stack

| Component | Technology |
|---|---|
| Backend | Python 3.12, Flask 3.1 |
| Database | PostgreSQL 16 |
| ORM | Flask-SQLAlchemy |
| Migrations | Flask-Migrate / Alembic |
| Authentication | Flask-Login |
| CSRF protection | Flask-WTF |
| Web server | Gunicorn |
| Containers | Docker and Docker Compose |
| Excel export | OpenPyXL |
| Charts | Chart.js |

## 3. Application architecture

The application runs as two Docker services:

- `web`: Flask application served by Gunicorn.
- `db`: PostgreSQL database.

PostgreSQL data is stored in the persistent Docker volume `diesel_pgdata`.

The database is accessible to the Flask container through the internal Docker network. It is not published on a public database port.

## 4. Requirements

For local or cloud deployment:

- Ubuntu 22.04 or 24.04 recommended.
- Docker Engine.
- Docker Compose plugin.
- Git.
- SSH access to the server.
- Sufficient disk space for application files, database and backups.

For production deployment, use a server with adequate RAM and disk capacity for the expected number of users and records.

## 5. Clone the project

On the Ubuntu server:

```bash
sudo apt update
sudo apt install -y git
git clone https://github.com/Muralikrishnakolipaka/msr-diesel-management.git
cd msr-diesel-management
```

Install Docker Engine and the Docker Compose plugin using the official Docker instructions:

https://docs.docker.com/engine/install/ubuntu/

Verify:

```bash
docker --version
docker compose version
```

## 6. Configure environment variables

Create the environment file:

```bash
cp .env.example .env
nano .env
```

Configure the values:

```dotenv
FLASK_SECRET_KEY=REPLACE_WITH_A_LONG_RANDOM_SECRET
POSTGRES_DB=diesel_management
POSTGRES_USER=diesel_user
POSTGRES_PASSWORD=REPLACE_WITH_A_STRONG_DATABASE_PASSWORD
DATABASE_URL=postgresql+psycopg://diesel_user:REPLACE_WITH_URL_ENCODED_PASSWORD@db:5432/diesel_management
BOOTSTRAP_ADMIN_USERNAME=admin
BOOTSTRAP_ADMIN_PASSWORD=REPLACE_WITH_A_STRONG_ADMIN_PASSWORD
APP_BASE_URL=https://your-domain.example
COOKIE_SECURE=1
LOG_LEVEL=INFO
```

Important:

- Generate a unique, long `FLASK_SECRET_KEY`.
- Use a strong database password.
- Use the same database name and username in `POSTGRES_DB`, `POSTGRES_USER` and `DATABASE_URL`.
- URL-encode special characters in the database password when placing it inside `DATABASE_URL`.
- Never commit `.env` to Git.
- Keep the environment file readable only by the deployment administrator.

Set permissions:

```bash
chmod 600 .env
```

Generate a random Flask secret if required:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

`COOKIE_SECURE=1` should be used when the website is served through HTTPS. For local HTTP testing only, use `COOKIE_SECURE=0`.

## 7. Database migration strategy

The repository currently contains a baseline migration named:

`ee01dc74c7b1_baseline_existing_schema.py`

Its upgrade function is intentionally empty because the existing VirtualBox database already contains the application tables.

**Important:** Running `flask db upgrade` against a completely empty database will not create the application's tables with this baseline migration.

The recommended deployment procedure for the current application is therefore:

1. Take a full PostgreSQL backup from the working environment.
2. Transfer the backup to the cloud server securely.
3. Start PostgreSQL on the cloud server.
4. Restore the complete backup.
5. Start the Flask application.
6. Verify records and login.

Do not run `flask db init` or generate a new migration against the existing production database as part of routine deployment.

A separate initial schema migration must be generated and tested before supporting a brand-new empty database installation.

## 8. Backup the existing database

Run these commands on the currently working server:

```bash
cd ~/msr-diesel-management

chmod +x scripts/*.sh

./scripts/backup.sh
```

The backup script:

- Uses PostgreSQL `pg_dump`.
- Creates a PostgreSQL custom-format dump.
- Compresses the dump using gzip.
- Stores the result in `backups/`.
- Removes local backup files older than 30 days.

Check the generated backup:

```bash
ls -lh backups/
```

Keep a separate copy of the backup outside the original VM.

For example, transfer it to your computer or directly to the cloud server using SCP.

## 9. Cloud server deployment using the existing database

### 9.1 Clone the repository

```bash
git clone https://github.com/Muralikrishnakolipaka/msr-diesel-management.git
cd msr-diesel-management
```

### 9.2 Configure the environment

```bash
cp .env.example .env
nano .env
chmod 600 .env
```

Use the cloud server's own strong secrets and credentials.

Keep the database username and database name consistent with the transferred backup. If changing the PostgreSQL username, additional ownership and restore configuration may be necessary.

### 9.3 Transfer the backup

From the machine holding the backup:

```bash
scp backups/your-database-backup.dump.gz \
    CLOUD_USER@CLOUD_SERVER_IP:~/msr-diesel-management/backups/
```

Create the backup directory on the cloud server first if needed:

```bash
mkdir -p ~/msr-diesel-management/backups
```

### 9.4 Start PostgreSQL only

On the cloud server:

```bash
cd ~/msr-diesel-management

docker compose up -d db
docker compose ps
```

Wait until the database reports healthy:

```bash
docker compose exec db pg_isready
```

### 9.5 Restore the database

Take care: restoring a backup overwrites objects with matching names in the target database.

Run:

```bash
chmod +x scripts/*.sh

./scripts/restore.sh backups/your-database-backup.dump.gz
```

The restore script requires typing `RESTORE` before continuing.

Do not restore into a database containing important data unless that data has first been backed up.

### 9.6 Build and start the website

```bash
docker compose build web
docker compose up -d web
```

Check service status:

```bash
docker compose ps
```

View application logs:

```bash
docker compose logs --tail=100 web
```

The website listens on port 5000.

For initial testing, open:

```text
http://CLOUD_SERVER_IP:5000
```

For production, configure a domain and HTTPS reverse proxy before allowing normal company access.

## 10. Verify restored database records

Run:

```bash
docker compose exec db sh -c \
'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
SELECT
    (SELECT COUNT(*) FROM sites) AS sites,
    (SELECT COUNT(*) FROM users) AS users,
    (SELECT COUNT(*) FROM daily_hsd) AS daily_hsd,
    (SELECT COUNT(*) FROM vehicle_entries) AS vehicle_entries,
    (SELECT COUNT(*) FROM plant_machinery) AS plant_machinery,
    (SELECT COUNT(*) FROM plant_machinery_staging) AS plant_machinery_staging;
"'
```

Compare these counts with the source database backup.

Also verify:

- Administrator login.
- Site manager login.
- Site-wise access restrictions.
- Daily HSD entries.
- Vehicle entries.
- Stock ledger.
- Plant & Machinery asset records.
- Overview charts and site drill-down.
- Print and Excel export.

Do not create a new administrator account if the existing users were restored successfully. The restored database already contains the user accounts and password hashes.

## 11. Production security

Before production use:

- Use HTTPS with a valid TLS certificate.
- Set `COOKIE_SECURE=1` when HTTPS is active.
- Keep PostgreSQL off public network interfaces.
- Do not expose port 5432 to the internet.
- Allow only required inbound ports in the cloud firewall.
- Use strong administrator and database passwords.
- Keep `.env` out of Git.
- Restrict SSH access.
- Maintain separate off-server database backups.
- Test restoration periodically.

The Flask application container listens on port 5000. In production, place an HTTPS reverse proxy in front of it.

The current Compose file does not configure a domain, TLS certificate or reverse proxy. These must be configured on the cloud server separately.

## 12. Backup and restore operations

### Create a backup

```bash
cd ~/msr-diesel-management
./scripts/backup.sh
```

### List backups

```bash
ls -lh backups/
```

### Restore a backup

```bash
./scripts/restore.sh backups/your-database-backup.dump.gz
```

A restore replaces database objects with matching names. Take a fresh backup before restoring.

Keep copies of important backups outside the cloud server. The automatic 30-day cleanup in the backup script applies only to local backup files.

## 13. Updating the application from GitHub

Before updating production:

1. Take a database backup.
2. Review the Git changes.
3. Pull the intended code version.
4. Rebuild the web image.
5. Restart the web service.
6. Verify application functionality.

Commands:

```bash
cd ~/msr-diesel-management

./scripts/backup.sh

git status
git pull --ff-only origin main

docker compose build web
docker compose up -d web

docker compose ps
docker compose logs --tail=100 web
```

Database migrations must be reviewed and applied separately whenever a future code update changes the database schema. Never assume that pulling code automatically updates the database.

Do not use `docker compose down -v` during routine updates. The `-v` option can delete persistent database volumes.

## 14. Useful Docker commands

Check containers:

```bash
docker compose ps
```

View web logs:

```bash
docker compose logs -f web
```

View database logs:

```bash
docker compose logs -f db
```

Restart the web service:

```bash
docker compose restart web
```

Restart the database:

```bash
docker compose restart db
```

Open a PostgreSQL shell:

```bash
docker compose exec db sh -c \
'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Check Docker disk usage:

```bash
docker system df
```

## 15. Troubleshooting

### Website is not opening

```bash
docker compose ps
docker compose logs --tail=100 web
```

Check whether port 5000 is allowed by the server firewall and cloud security rules.

### Database connection error

```bash
docker compose ps
docker compose logs --tail=100 db
docker compose exec db pg_isready
```

Verify that `DATABASE_URL` uses the Docker service hostname `db`, the correct database name, username and password.

### Login is not working

Check that the database was restored successfully and that the original user records are present.

Do not create a replacement administrator until the database restore and user records have been verified.

### Website returns an internal server error

```bash
docker compose logs --tail=200 web
```

Check application logs for the underlying exception.

### Container changes are not visible

Rebuild the web image:

```bash
docker compose build web
docker compose up -d web
```

## 16. Important data protection rules

- Never delete the `diesel_pgdata` Docker volume during routine deployment.
- Never run `docker compose down -v` as a normal update command.
- Never overwrite the working database without a verified backup.
- Never assume a code-only Git clone includes database records.
- Always verify record counts after a database restore.
- Keep at least one independent copy of important database backups.

## 17. Project repository

GitHub:

https://github.com/Muralikrishnakolipaka/msr-diesel-management

---

**MSR Diesel Management**

Application deployment and database operations documentation.
