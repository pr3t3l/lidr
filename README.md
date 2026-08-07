# Estimador CAG

Servicio de estimacion de software con arquitectura CAG (contexto inyectado en cada llamada al LLM).

Despliegue local de los cuatro contenedores: [`docs/deployment-local.md`](docs/deployment-local.md).
Resultados de la verificación: [`docs/docker-compose-verification.md`](docs/docker-compose-verification.md).

## Sistema multi-agente + human-in-the-loop (Sesion 14)

La rama `session-14/pre-work` reorganiza el grafo de la Sesion 13 como una
topologia supervisor/workers sin cambiar la infraestructura:

- `supervisor` decide en runtime el siguiente especialista mediante `Command` y
  guarda cada decision en el reducer `routing_history`.
- `requirements_extractor` usa solo el modelo; `budget_searcher` solo puede usar
  `search_budgets`; `estimate_generator`, `calculate_estimate`; y
  `coherence_validator`, `validate_estimate`.
- `agent_contributions`, `budget_matches`, `routing_history` y `errors` son
  canales acumuladores del estado tipado compartido.
- El validador calcula confianza a partir de cobertura de precedentes y errores.
  Los resultados del reranker con logit inferior a `PRECEDENT_SCORE_THRESHOLD`
  no cuentan como precedentes fiables.
- Una confianza inferior a `CONFIDENCE_THRESHOLD` (0.75 por defecto), o una
  validacion fallida, enruta a `human_review_gate`, que pausa con `interrupt()`.
  `AsyncPostgresSaver` conserva el estado hasta recibir `approve`, `adjust` o
  `reject`.

Iniciar una estimacion:

```bash
curl -X POST http://localhost:8000/estimate/graph \
  -H "Content-Type: application/json" \
  -d '{"transcript":"Build an authentication API"}'
```

Si la respuesta contiene `"status":"awaiting_human_review"`, se reanuda con
el mismo `estimation_id`:

```bash
curl -X POST http://localhost:8000/estimate/graph/ESTIMATION_ID/resume \
  -H "Content-Type: application/json" \
  -d '{"action":"approve","notes":"Risk accepted by reviewer"}'
```

Para `adjust`, el body debe incluir `estimate`; `reject` deja la estimacion en
`null`. La demostracion que debe producir una pausa se ejecuta con:

```bash
uv run python run_graph.py examples/transcripts/sample_transcript_edge_case.txt
```

Evidencia de la ejecucion de entrega (`thread_id=s14-edge-delivery-20260806`,
`confidence=0.0`, `status=awaiting_human_review`):

- [Traza publica en Logfire](https://logfire-us.pydantic.dev/public-trace/6828aff0-bdb3-4113-b088-e56dd416fb79?spanId=a5df1c1a648534fd)
- Resumen local: `graph_trace_edge_case_logfire.txt`.

Ramas con entregables:

- `pre-session-05` — memoria conversacional + adjuntos.
- `pre-session-06` — observabilidad por turno (`turn_observed`), stress test del CAG, framework de metricas extendido y `evals/stress/REPORT.md`.
- `session-07/pre-exercise` — pipeline minimo de embeddings y chunking estructural sobre presupuestos JSON.
- `session-08/pgvector-search` — persistencia en Postgres + pgvector (Alembic) y endpoint `POST /search` de busqueda semantica.

## Persistencia + busqueda semantica (rama `session-08/pgvector-search`)

Persiste el pipeline de la Sesion 07 en **Postgres + pgvector** y expone busqueda
semantica sobre los presupuestos historicos.

- `docker-compose.yml` — Postgres 16 con pgvector (`pgvector/pgvector:pg16`) + servicio `ai_service`.
- `Dockerfile` / `.dockerignore` — imagen del servicio IA (uv).
- `alembic/`, `alembic.ini` — migraciones async. `0001_initial_schema` crea la extension `vector`, las tablas `documents` y `chunks` y sus indices **no** vectoriales (btree + GIN).
- `app/db/` — `Base`, modelos ORM (`Document`, `Chunk`) y engine/sesion async.
- `app/embedding_pipeline/router.py` — `POST /embeddings/ingest` refactorizado: persiste documento + chunks en **una transaccion**; `409` si el `source_path` ya existe.
- `app/routers/search.py` — `POST /search`: top-k por distancia coseno (operador `<=>`).
- `ingest_corpus.py` — carga los 15 presupuestos de `data/budgets_sample.json` via el endpoint de ingesta.
- `query_examples.py` — 5 queries representativas contra `/search` (reemplaza `scripts/compare.py`).
- `output_examples.txt` — salida de `query_examples.py` contra el corpus.

### Puesta en marcha

```bash
# 0. .env con OPENAI_API_KEY (ver .env.example)
cp .env.example .env

# 1. Postgres con pgvector
docker compose up -d postgres
docker compose exec postgres psql -U estimator -d estimator -c "SELECT version();"

# 2. Migraciones: extension vector + tablas + indices
docker compose run --rm ai_service alembic upgrade head

# 3. Ingesta del corpus (15 presupuestos -> documents + chunks con embeddings)
docker compose run --rm ai_service python ingest_corpus.py

# 4. Demo de busqueda (5 queries, top-5 cada una)
docker compose run --rm ai_service python query_examples.py | tee output_examples.txt
```

Los pasos 2-4 tambien corren en local con `uv run` (Postgres dockerizado, expuesto en `localhost:5432`): `uv run alembic upgrade head`, `uv run python ingest_corpus.py`, `uv run python query_examples.py`.

### Contrato de los endpoints

`POST /embeddings/ingest` — request `{ "source_path": "...", "document_type": "historical_budget", "content": { /* presupuesto */ } }`; response `{ "document_id", "chunks_created", "embedding_dimension", "ingestion_time_ms" }`; `409 { "detail": "Document already ingested", "document_id" }` si el `source_path` ya estaba ingestado.

`POST /search` — request `{ "query": "...", "k": 5 }`; response `{ "query", "k", "search_time_ms", "results": [ { "chunk_id", "document_id", "chunk_type", "content", "distance", "metadata" } ] }`, ordenado por distancia coseno ascendente.

### Decisiones de schema (se defienden en directo)

**(a) Dos tablas (`documents` + `chunks`), no una.** Un presupuesto produce N chunks (uno por componente). Una sola tabla duplicaria la metadata del documento (cliente, sector, año, `project_summary`) en cada fila de chunk: redundancia y riesgo de inconsistencia. Con dos tablas y `ON DELETE CASCADE`, esa metadata vive una sola vez y borrar un presupuesto elimina automaticamente todos sus chunks, preservando integridad referencial. Es la normalizacion 1:N estandar.

**(b) `metadata` como JSONB, no columnas.** Metadata estable y consultada por igualdad/orden (`document_type`, `chunk_type`, fechas) va en columnas tipadas; metadata variable o que el chunker puede enriquecer (tags, scope, tecnologias, sector) va en JSONB. Asi no migramos el schema cada vez que el chunker añade una clave nueva, y el indice **GIN** sobre el JSONB permite consultar por claves arbitrarias (p. ej. `metadata->>'sector' = 'fintech'`) sin re-migrar. Trade-off: menos garantias de tipo que una columna dedicada; aceptable para metadata exploratoria.

**(c) `cosine_distance` (`<=>`), no L2 ni inner product.** Los embeddings de `text-embedding-3-small` vienen L2-normalizados, asi que coseno, inner product y L2 producen el **mismo ranking**. Elegimos coseno por dos razones: (1) es la convencion dominante en literatura RAG, y (2) alinea el operador de la query con la *operator class* del futuro indice HNSW (`vector_cosine_ops`). Esa alineacion es critica: si el indice se construye con una operator class distinta a la del operador de la query, Postgres **ignora el indice en silencio** y cae a sequential scan. Mantener coseno desde ahora evita esa trampa cuando se añada el indice en directo.

**(d) Sin indice vectorial todavia (deliberado).** Con decenas de documentos y cientos de chunks, el sequential scan responde en pocos cientos de ms — suficiente. Y mas importante: el seq scan es el **baseline** contra el que se medira el impacto del indice (HNSW/IVFFlat) en la sesion en directo; añadirlo ahora ocultaria ese punto de partida. Por eso el `embedding` es `nullable` y solo creamos indices btree (`document_id`, `chunk_type`) y GIN (metadata), ninguno vectorial.

## Pipeline de embeddings (rama `session-07/pre-exercise`)

- `app/embedding_pipeline/schemas.py` — modelos Pydantic v2 (`Budget`, `BudgetComponent`, `Chunk`, `EmbeddedChunk`, `IngestRequest`/`Response`).
- `app/embedding_pipeline/chunker.py` — `JSONStructuralChunker`: un componente = un chunk, con cabecera contextual del presupuesto padre.
- `app/embedding_pipeline/embedder.py` — `OpenAIEmbedder` sobre `text-embedding-3-small` con batching (100) y retry exponencial ante `RateLimitError`.
- `app/embedding_pipeline/router.py` — `POST /embeddings/ingest`, expuesto en `/docs`.
- `app/embedding_pipeline/SANITY_CHECK.md` — 3 parejas de validacion con cifras reales.
- `data/budgets_sample.json` — 15 presupuestos sinteticos (sectores y stacks variados).
- `scripts/compare.py` — CLI de similitud coseno (implementada a mano, sin numpy).

Variables necesarias en `.env`: `OPENAI_API_KEY`.

### Ejecucion

```bash
# Servidor
uv run uvicorn app.main:app --reload --port 8000
# POST /embeddings/ingest disponible en http://localhost:8000/docs

# CLI fuera del contenedor
uv run python scripts/compare.py \
    --text-a "OAuth 2.0 authentication backend for fintech" \
    --text-b "JWT-based authorization service for banking app"

# CLI dentro del contenedor (si /usa docker compose)
docker compose exec servicio_ia \
    python scripts/compare.py --text-a "..." --text-b "..."
```

### Ejemplo de request al endpoint

```bash
curl -X POST http://localhost:8000/embeddings/ingest \
    -H 'Content-Type: application/json' \
    --data @data/budgets_sample.json | jq '.stats'
# (el body real es {"budgets": [...]}; usar:)
jq '{budgets: .}' data/budgets_sample.json | curl ... --data @-
```

## Stress test (rama `pre-session-06`)

- `evals/stress/scenarios.py` — 3 perfiles multi-turno (growing / pivot / contradiction) con fact-tracker.
- `evals/stress/fixtures/build_pdfs.py` — generador determinista de PDFs de 5/20/50/100 KB.
- `evals/stress/metrics.py` — `LatencyBudgetMetric`, `CostBudgetMetric`, `MemoryDriftMetric`.
- `evals/stress/run.py` — runner end-to-end (HTTP o in-process ASGI).
- `evals/stress/results.csv` y `results_deep_growing.csv` — datos crudos (75 + 10 filas, $4.36 en Anthropic).
- `evals/stress/REPORT.md` — deliverable.

Ejecucion completa del stress test:

```bash
uv run python -m evals.stress.run \
    --scenarios growing,pivot,contradiction \
    --attachment-sizes 0,5,20,50,100 \
    --repeats 1 \
    --max-turns 5 \
    --output evals/stress/results.csv
```

Sin `--http`, el runner usa `httpx.ASGITransport` y monta la app FastAPI in-process.

## Que hay nuevo en `pre-session-05`

- `app/sessions.py`: `ConversationHistory` (ventana deslizante), `ProjectMetadata` (Pydantic) y `SessionStore` en memoria del proceso.
- `app/routers/sessions.py`: `POST /sessions`, `POST /sessions/{id}/estimate` (multipart), `GET /sessions/{id}`, `DELETE /sessions/{id}`.
- `app/services/attachment_service.py`: extraccion local de PDF (`pypdf`) y Word (`python-docx`).
- `app/services/llm_service.py`: system prompt con bloque `<project_metadata>`, multi-turno y extractor LLM de metadata.
- `client/streamlit_app.py`: chat con creacion de sesion, panel de `project_metadata` y boton "Nueva conversacion".
- `tests/test_sessions.py`: tres tests de integracion del Paso 7.

## Decisiones del ejercicio

**Camino de adjuntos: B (extraccion local).** Usamos `pypdf` para PDF y `python-docx` para Word. El texto extraido se concatena al `transcript` con el separador `--- attachment: <filename> ---` antes de enviarse al LLM. Motivo: independencia del proveedor (Anthropic/OpenAI no condicionan el formato), control sobre el preprocesado y preparacion del terreno para chunking/RAG en el modulo siguiente. Trade-off: perdemos fidelidad de layout (tablas complejas, diagramas) que un modelo multimodal interpretaria mejor.

**Extraccion de `project_metadata`: extractor LLM.** Tras cada turno, una segunda llamada al modelo con un system prompt que exige JSON-only devuelve los hechos detectados (`project_name`, `assumed_team_size`, `mentioned_technologies`, `agreed_scope`). El delta se fusiona con el `ProjectMetadata` previo (las tecnologias se acumulan sin duplicados). Motivo: una heuristica con regex es fragil para texto libre del cliente; el coste extra de una llamada se asume aceptable en esta fase, y el extractor tolera fallos (devuelve metadata vacia si el JSON viene mal) para no romper el turno principal.

**Volatilidad aceptada.** Las sesiones viven en un `dict` del proceso de FastAPI. Reiniciar el servicio borra todo. Aceptable en esta fase: el objetivo del ejercicio es separar **historial** (lista de mensajes con ventana deslizante) de **memoria** (`project_metadata` regenerada en el system prompt cada turno). La persistencia entra en sesiones posteriores.

**Ventana deslizante.** `MAX_TURNS = 6` por defecto (12 mensajes user+assistant). El system prompt no se almacena en el historial: se regenera en cada llamada inyectando el `project_metadata` actual, por lo que la memoria sobrevive aunque se descarten turnos antiguos.

## Levantar el servicio

```bash
# 1. Variables de entorno
cp .env.example .env
# editar .env con ANTHROPIC_API_KEY

# 2. Instalar dependencias
uv sync

# 3. API
uv run uvicorn app.main:app --reload --port 8000
# Swagger: http://localhost:8000/docs

# 4. Cliente Streamlit (en otra terminal)
uv run streamlit run client/streamlit_app.py
```

## Endpoints

| Metodo | Ruta | Descripcion |
| --- | --- | --- |
| `POST` | `/sessions` | Crea una sesion vacia y devuelve `session_id` (UUID v4). |
| `GET`  | `/sessions/{id}` | Devuelve el `project_metadata` y el historial actual. |
| `POST` | `/sessions/{id}/estimate` | `multipart/form-data` con `transcript: str` y `attachments: list[UploadFile]` opcional. Devuelve la estimacion, el `project_metadata` actualizado y la lista de adjuntos procesados. |
| `DELETE` | `/sessions/{id}` | Elimina la sesion. |
| `POST` | `/api/v1/estimate` | Endpoint legacy stateless (sesion 04). Sigue funcionando. |
| `POST` | `/embeddings/ingest` | (sesion 08) Persiste un presupuesto como `document` + `chunks` con embeddings en una transaccion. `409` si el `source_path` ya existe. |
| `POST` | `/search` | (sesion 08) Busqueda semantica: top-k chunks por distancia coseno. |
| `GET` | `/health` | Healthcheck. |

### Ejemplo `curl`

```bash
SESSION=$(curl -s -X POST http://localhost:8000/sessions | jq -r .session_id)

curl -X POST "http://localhost:8000/sessions/$SESSION/estimate" \
  -F 'transcript=FintechCorp necesita un backend PSD2 con OAuth 2.0' \
  -F 'attachments=@spec.pdf'
```

## Tests

```bash
uv run pytest
```

Tres tests con la API de Anthropic mockeada (no se consume cuota):
1. `test_session_metadata_updates_across_turns`: `project_metadata` se actualiza entre turnos y acumula tecnologias.
2. `test_pdf_attachment_changes_output`: un PDF adjunto se procesa y altera la salida del LLM.
3. `test_sliding_window_caps_history`: tras 8 turnos, el historial enviado a la API LLM no supera `MAX_TURNS * 2 + 1` mensajes.

## Estructura

```
app/
  config.py
  main.py
  sessions.py                # ConversationHistory + ProjectMetadata + SessionStore
  routers/
    estimations.py           # /api/v1/estimate (legacy)
    sessions.py              # /sessions/*
  services/
    attachment_service.py    # extraccion PDF/DOCX (camino B)
    llm_service.py           # multi-turno + extractor de metadata
  context/
    examples.py
client/
  streamlit_app.py
tests/
  conftest.py                # fake Anthropic + PDF de prueba
  test_sessions.py
```
