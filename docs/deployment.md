# Krikbuzz Live — Production Deployment Guide

This guide is provider-neutral and uses Docker Compose (`docker-compose.prod.yml`) with PostgreSQL 16, Redis 7, FastAPI (`uvicorn`), and Nginx serving the built React frontend while proxying `/api/*` and `/ws`.

## 1. Prerequisites

- Docker Engine 24+ and Docker Compose v2.
- A domain pointing to your server with TLS/HTTPS termination (Caddy, Traefik, Nginx + Certbot, or cloud load balancer).

## 2. Configure Environment Variables

```bash
cp .env.example .env
```

Set strong, unique production values in `.env`:

- `APP_ENV=production`
- `DEBUG=false`
- `JWT_SECRET_KEY` — generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`
- `POSTGRES_PASSWORD` — strong random database password
- `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` / `INITIAL_ADMIN_NAME`
- `CORS_ORIGINS` — exact frontend HTTPS origin(s), e.g. `https://krikbuzz.example.com`
- `GEMINI_API_KEY` — optional; leave blank to use deterministic grounded fallbacks

## 3. Build, Migrate, and Start

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

In `docker-compose.prod.yml`, PostgreSQL and Redis are internal-only (no public ports exposed). On startup:
1. PostgreSQL and Redis pass healthchecks.
2. Backend runs `alembic upgrade head && python -m app.db_init`.
3. Backend starts `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
4. Nginx serves the production React build and proxies `/api/` and `/ws` with WebSocket upgrade headers.

## 4. Post-Deployment Verification

```bash
curl -fsS https://your-domain/api/health   # {"status":"ok"}
curl -fsS https://your-domain/api/ready    # {"status":"ready", ...}
```

Then confirm in a browser:
1. Sign up as a fan and log in.
2. Open `/match/demo` and verify the `LIVE` WebSocket badge turns emerald.
3. Verify live score ticks, commentary appears, predictions lock on ball 1, and chat enforces moderation/rate limits.
4. Log in as admin, open `/admin`, and test Pause / Resume / Stop / Start.

## 5. Database Backup & Restore

```bash
# Backup
docker compose -f docker-compose.prod.yml exec -T postgres \
  pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" > backup_$(date +%F).sql

# Restore
cat backup_YYYY-MM-DD.sql | docker compose -f docker-compose.prod.yml exec -T postgres \
  psql -U "$POSTGRES_USER" "$POSTGRES_DB"
```

## 6. Rollback

1. Roll back to the previous container image tag.
2. If reverting a migration, run:
   ```bash
   docker compose -f docker-compose.prod.yml exec backend alembic downgrade -1
   ```
3. Restart services and verify `/api/ready`.
