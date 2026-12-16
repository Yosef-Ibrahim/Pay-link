# Deployment comparison (1 page)

Goal: run PayLink (API + PostgreSQL + 3 mock billers) on a public URL with a
health check and a one-step rollback. Cost is for a course demo, not production scale.

| Option | Setup | Monthly cost (small) | Health check | Rollback | Team fit |
|---|---|---|---|---|---|
| A. One Linux VM with Docker Compose | `git clone`, `cp .env.example .env`, `docker compose up -d --build` | one small VM, about $5–12 | `GET /ready` from Compose healthcheck; uptime probe | `git checkout <previous-tag> && docker compose up -d --build` | Best: same commands as local, Postgres volume stays on the VM |
| B. Managed container service (AWS ECS Fargate / Azure Container Apps / Cloud Run) + managed PostgreSQL | push image, set env vars, add a DB instance and a container task | $15–40 (task + managed DB), or $0 on free tiers with limits | HTTP probe on `/ready`, load-balancer health check | redeploy the previous image tag | Medium: more cloud setup, but HA and no server admin |
| C. Kubernetes (EKS / AKS / GKE) | manifests or Helm, ingress, Postgres operator or managed DB | $70+ | liveness/readiness probes on `/ready` | `kubectl rollout undo deployment/api` | Too heavy for a 6-day course project |

## Decision

Use option A for the Phase 2 demo, and keep option B as the next step. The API
image is the same in both options. Only the database URL and the environment
variables change.

## Deploy runbook (local and VM)

1. `cp .env.example .env` and set strong local values for `POSTGRES_PASSWORD`,
   `PAYLINK_ADMIN_TOKEN`, `ELECTROCO_V2_SIGNING_SECRET` and `DATABASE_URL`.
2. `docker compose up --build -d`
3. The `api` container runs `alembic upgrade head`, then starts Uvicorn with
   4 workers. Compose waits for `db` and the three mock billers to be healthy.

## Health check

- `GET /health` -> `{"status":"ok"}`: the API process is alive.
- `GET /ready` -> `{"status":"ready","database":"ok"}`: the API can reach
  PostgreSQL. Returns 503 when the database is down.
- Compose healthchecks call `/ready` every 10 seconds.

## Rollback

```bash
git checkout <previous-tag>        # or the previous commit
docker compose up --build -d       # rebuilds the API image from that commit
docker compose exec api alembic current   # confirm the schema revision
```

If a migration must be reverted, run `docker compose exec api alembic downgrade -1`
before starting the previous version. The PostgreSQL volume (`postgres_data`)
is kept across restarts; `docker compose down --volumes` deletes all local data.
