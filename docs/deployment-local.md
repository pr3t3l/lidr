# Local deployment with Docker Compose

The stack contains four isolated services:

- `business-backend`: Rails API and the only host-published entry point.
- `ai-service`: FastAPI estimation service, reachable only through Compose DNS.
- `relational-db`: PostgreSQL datastore for the business service.
- `vector-db`: PostgreSQL + pgvector datastore for retrieval and checkpoints.

## Start

Copy `.env.example` to `.env`, replace every `change-me`, and set the LLM API
key. Never commit `.env`.

```bash
docker compose build
docker compose up -d
docker compose ps
```

The public entry point defaults to port `3000`. If that port is already in use,
set `BUSINESS_PORT=3001` (or another free port) before running Compose and use
that port in the commands below.

On its first start, `ai-service` applies Alembic migrations and idempotently
ingests the sample historical-budget corpus before Uvicorn becomes healthy.

## Five required checks

1. **All four services are running; the AI and both databases are healthy.**

   ```bash
   docker compose ps
   ```

2. **The business backend is the public entry point.**

   ```bash
   curl http://localhost:3000/health
   ```

   Expected: `{"status":"ok","database":"connected"}`.

3. **The AI service is not reachable directly from the host.**

   ```bash
   curl --fail --max-time 3 http://localhost:8000/health
   ```

   Expected: connection failure because `ai-service` has `expose`, not `ports`.

4. **An estimate traverses business backend -> AI service -> pgvector.**

   ```bash
   curl -X POST http://localhost:3000/estimations \
     -H "Content-Type: application/json" \
     -d '{"transcript":"Build an authentication API with PostgreSQL and an admin UI"}'
   ```

   Expected: an estimation response or `awaiting_human_review`; both demonstrate
   the full service-to-service path. The Rails client automatically supplies
   `X-Service-Token` and the AI service rejects missing or invalid tokens.

5. **Volumes survive a restart.**

   ```bash
   docker compose down
   docker compose up -d
   docker compose ps
   ```

   Do not add `-v`: `relational_data` and `vector_data` must be preserved.

## Diagnostics

```bash
docker compose logs --no-color business-backend ai-service relational-db vector-db
docker compose exec business-backend ruby -rnet/http -e \
  "puts Net::HTTP.get(URI(ENV.fetch('AI_SERVICE_URL') + '/health'))"
```

Only `business-backend` publishes a host port. Requests to protected AI
estimation endpoints must include the shared `AI_SERVICE_TOKEN`; `/health`
remains public inside the Compose network for liveness checks.
