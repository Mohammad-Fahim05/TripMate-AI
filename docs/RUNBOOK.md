# TripMate AI — Operations Runbook

## 1. Deployment Architecture Summary
- **Runtime Topology:** Single Docker Compose host running `backend` (FastAPI + LangGraph + 1 Uvicorn worker) and `frontend` (`nginx:alpine` serving the static Vite SPA + reverse proxying `/api/*` to `backend:8000`).
- **Container Registry:** `ghcr.io/<owner>/tripmate-ai-backend:<sha>` and `ghcr.io/<owner>/tripmate-ai-frontend:<sha>`.
- **Persistence:** Named Docker volume `tripmate_sqlite` mounted at `/data/db` (`DB_PATH=/data/db/tripmate.db`). Alembic runs `alembic upgrade head` automatically at container startup.
- **Catalog Mount:** `./data:/app/data:ro` (plus baked copy in image `/app/data`).

---

## 2. Production Secret & Environment Prerequisites

When `APP_ENV=production` (or `ENVIRONMENT=production`), backend startup **fails fast** unless `SECRET_KEY` is at least 32 random characters and not an insecure default:

```bash
# Generate a strong secret for Staging / Production
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Minimum production `.env` additions on the host:

```env
APP_ENV=production
SECRET_KEY=<generated-48-byte-token>
SESSION_COOKIE_SECURE=true
CORS_ORIGINS=https://tripmate.example.com
LLM_PROVIDER=fake
RAILRADAR_ENABLED=false
```

---

## 3. Staging & Production Deployment Steps

### Automated CI/CD (`.github/workflows/deploy.yml`)
1. Merging or pushing to `main` builds and pushes SHA-tagged images to `ghcr.io`.
2. `deploy-staging` creates a pre-deploy SQLite backup, pulls the exact `IMAGE_TAG` (`github.sha`), restarts Compose, and runs `python scripts/smoke_test.py --base-url "$STAGING_URL"`.
3. If Staging smoke tests fail, the workflow automatically restores `.previous_image_tag` and blocks Production promotion.
4. `deploy-production` pauses behind the GitHub `production` Environment manual approval gate, then promotes the verified SHA with automatic rollback on failure.

### Manual Deploy Verification
```bash
export IMAGE_TAG=<verified-commit-sha>
docker compose pull
docker compose up -d
python3 scripts/smoke_test.py --base-url https://tripmate.example.com
```

---

## 4. SQLite Hot Backup & Restore

### Nightly Backup (Zero Downtime via `sqlite3 .backup`)
TripMate AI runs SQLite in WAL mode. Never copy a live `.db` file with `cp` while writes are occurring; always use `scripts/backup_sqlite.py` or `scripts/backup_sqlite.sh` (which uses SQLite's online `.backup` API + `PRAGMA quick_check`).

```bash
# From inside the running backend container:
docker exec tripmate-backend \
  python /app/scripts/backup_sqlite.py --db-path /data/db/tripmate.db --backup-dir /data/backups --keep 14

# Or directly via host cron / shell:
DB_PATH=/var/lib/docker/volumes/tripmate_sqlite/_data/tripmate.db \
BACKUP_DIR=/var/backups/tripmate \
./scripts/backup_sqlite.sh
```

Recommended cron entry (`02:00 UTC` nightly):
```cron
0 2 * * * docker exec tripmate-backend python /app/scripts/backup_sqlite.py --db-path /data/db/tripmate.db --backup-dir /data/backups --keep 14 >> /var/log/tripmate-backup.log 2>&1
```

### Restore from Backup
```bash
# 1. Stop writes cleanly
docker compose stop backend

# 2. Verify backup file integrity before replacing
sqlite3 /var/backups/tripmate/tripmate-<TIMESTAMP>.db "PRAGMA integrity_check;"

# 3. Restore database into the tripmate_sqlite volume and remove stale WAL/SHM sidecars
docker run --rm -v tripmate_sqlite:/data/db -v /var/backups/tripmate:/backups:ro alpine \
  sh -c "rm -f /data/db/tripmate.db-wal /data/db/tripmate.db-shm && cp /backups/tripmate-<TIMESTAMP>.db /data/db/tripmate.db"

# 4. Restart backend (runs alembic upgrade head automatically) and smoke-test
docker compose start backend
python3 scripts/smoke_test.py --base-url http://localhost:3000
```

---

## 5. One-Command Rollback (Exact Image SHA)

To roll back immediately to a previously verified Git SHA:

```bash
IMAGE_TAG=<previous-verified-sha> docker compose up -d --pull always && python3 scripts/smoke_test.py --base-url http://localhost:3000
```

Or using the deploy host's `.previous_image_tag` pointer:

```bash
IMAGE_TAG="$(cat .previous_image_tag)" docker compose up -d && python3 scripts/smoke_test.py --base-url http://localhost:3000
```
