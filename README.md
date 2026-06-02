# Estimador CAG

Servicio de estimacion de software con arquitectura CAG (contexto inyectado en cada llamada al LLM).

Ramas con entregables:

- `pre-session-05` — memoria conversacional + adjuntos.
- `pre-session-06` — observabilidad por turno (`turn_observed`), stress test del CAG, framework de metricas extendido y `evals/stress/REPORT.md`.
- `session-07/pre-exercise` — pipeline minimo de embeddings y chunking estructural sobre presupuestos JSON.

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
