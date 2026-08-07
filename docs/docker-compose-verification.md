# Docker Compose verification

Verified locally on 2026-08-06. Port `3001` was used because another local
application already occupied the default public port `3000`; the Compose file
still defaults to `3000`.

## Results

1. `docker compose ps` showed all four services running. `ai-service`,
   `business-backend`, `relational-db`, and `vector-db` reported healthy.
2. `GET http://localhost:3001/` returned HTTP 200 and the Rails estimation UI;
   `GET /health` returned `{"status":"ok","database":"connected"}`.
3. `GET http://localhost:8000/health` timed out from the host, while the same
   health endpoint returned `{"status":"ok"}` from `business-backend` over
   Compose DNS. Only Rails had a published port.
4. `POST /estimations` traversed Rails -> authenticated FastAPI -> pgvector and
   returned estimation `137b7f36875b`, status `awaiting_human_review`, with an
   estimate and review payload. A direct request without `X-Service-Token`
   returned HTTP 401.
5. Before `docker compose down`, pgvector contained 15 documents and 11 graph
   checkpoints. After `docker compose up -d` (without `-v`), both counts were
   unchanged and the Rails health endpoint returned HTTP 200.

The Python test suite also completed with `17 passed`.
