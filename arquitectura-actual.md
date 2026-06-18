# Diagnóstico arquitectónico del sistema RAG actual

> Servicio IA del proyecto **Estimador CAG** (`estimador-cag`) en el estado de cierre de la Sesión 08.
> Trace ejecutado el 2026-06-17 contra Postgres 16 + pgvector con el seed de 15 presupuestos / 49 chunks.

**Nota de nomenclatura.** El enunciado asume módulos `ingest/`, `embedding_pipeline/` y `storage/`. Este repo es una adaptación con layout `app/`; el mapeo es:

| Enunciado | En este repo |
| --- | --- |
| `ingest/` | `app/embedding_pipeline/router.py` (`POST /embeddings/ingest`) + `app/embedding_pipeline/chunker.py` |
| `embedding_pipeline/` | `app/embedding_pipeline/embedder.py` (OpenAI `text-embedding-3-small`) |
| `storage/` | `app/db/` (modelos `documents`/`chunks` + sesión async) + Postgres/pgvector |
| endpoints HTTP S08 | `POST /embeddings/ingest`, `POST /search` |

---

## 1. Diagrama de la arquitectura actual

Tres capas. Sombreado azul = implementado y operativo (S06–S08). El recuadro ámbar marca **dónde se queda corto el flujo**: hoy el servicio IA y el generador de estimaciones son **dos islas que no se hablan**, y una transcripción no tiene ningún camino que la convierta en estimación fundamentada.

```mermaid
flowchart TB
    subgraph FE["Frontend"]
        ST["Streamlit client<br/>client/streamlit_app.py"]
    end

    subgraph BE["Backend de negocio - Estimador CAG (FastAPI)"]
        SESS["routers/sessions.py<br/>POST /sessions y /sessions/:id/estimate"]
        MEM["sessions.py<br/>ConversationHistory + ProjectMetadata<br/>SessionStore (en memoria del proceso)"]
        ATT["services/attachment_service.py<br/>PDF / DOCX → texto"]
        LLM["services/llm_service.py<br/>Anthropic · CAG (contexto inyectado)<br/>SIN retrieval"]
        SESS --> MEM
        SESS --> ATT
        SESS --> LLM
        LLM -->|estimación en texto| SESS
    end

    subgraph AIS["Servicio IA - pipeline de embeddings (S06-S08)"]
        direction TB
        CHU["ingest/ · chunker.py<br/>1 componente = 1 chunk (+header contextual)"]
        EMBD["embedding_pipeline/ · embedder.py<br/>OpenAI text-embedding-3-small (1536d)"]
        DB[("storage/ · Postgres + pgvector<br/>documents · chunks · db/models.py")]
        SEED["data/budgets_sample.json<br/>15 presupuestos / 49 chunks"]
        ING["POST /embeddings/ingest<br/>persiste documento+chunks (1 txn)"]
        SEARCH["POST /search<br/>routers/search.py<br/>cosine_distance · ORDER BY · LIMIT k"]
        SEED --> ING --> CHU --> EMBD --> DB
        SEARCH -->|embebe la query| EMBD
        SEARCH -->|distancia coseno| DB
        DB -->|k chunks + distances| SEARCH
    end

    ST -->|transcript multipart| SESS
    ST -.->|"query string"| SEARCH
    SEARCH -->|chunks crudos| GAP{{"⛔ FIN DE LO IMPLEMENTADO<br/>nadie consume los chunks · no hay puente retrieval → generación<br/>el path de estimación (LLM) nunca llama a /search"}}

    classDef impl fill:#dbe9ff,stroke:#3b6fb0,color:#10243e;
    classDef gap fill:#fff3cd,stroke:#e0a800,stroke-width:2px,color:#5c4d00;
    class ST,SESS,MEM,ATT,LLM,CHU,EMBD,DB,SEED,ING,SEARCH impl;
    class GAP gap;
```

**Cómo fluye hoy un dato y dónde se corta.** La ingesta (`data/budgets_sample.json → chunker → embedder → pgvector`) está cerrada y poblada. `POST /search` embebe una query y devuelve los `k` chunks más cercanos por coseno. Pero ahí termina: los chunks salen crudos por HTTP y **nadie los consume**. En paralelo, el path de estimación (`/sessions/{id}/estimate → llm_service`) genera estimaciones por **CAG** (contexto inyectado a mano), **sin** consultar el retriever. No existe transcripción → recuperación → estimación.

---

## 2. Trace anotado de una transcripción

Transcripción: [`examples/transcripts/02_ambiguous.txt`](examples/transcripts/02_ambiguous.txt) — un fundador divaga (historia, equipo, runway, dudas) y solo en dos frases concreta: *"some of them want to get paid through us, like actually move money"* y *"better reports / dashboards"*, más *"an API so other tools can plug in"*. Dos necesidades reales (pagos y reporting) enterradas en ruido.

> Entorno: `docker compose up -d postgres` + `alembic upgrade head` + `python ingest_corpus.py` (15 docs / 49 chunks). El servidor: `uv run uvicorn app.main:app --port 8000`. Los comandos del trace van en inglés; las observaciones en español.

### Paso 1 — Embedding de la transcripción completa

El módulo de embeddings no tiene endpoint que devuelva el vector crudo, así que se invoca directamente (script de cliente [`examples/embed_transcript.py`](examples/embed_transcript.py)):

```bash
uv run python examples/embed_transcript.py examples/transcripts/02_ambiguous.txt
```

```text
embedding_batch_completed   chunks=1  total_tokens=525  model=text-embedding-3-small
file:            examples/transcripts/02_ambiguous.txt
chars:           2323
approx_tokens:   525
model:           text-embedding-3-small
embedding_dim:   1536
l2_norm:         0.999572
first_component: -0.026901
last_component:  0.006779
```

**Comentario.** Los 525 tokens de la conversación entera colapsan en **un único** vector de 1536d (`chunks=1`). La norma ≈ 1.0 confirma que OpenAI lo entrega normalizado (coherente con usar coseno en S08). Pero ese vector es el **promedio** de saludos, divagación, pagos, reporting, API y "duct-taping the spreadsheet": una posición difusa en el espacio, no la representación de *qué hay que construir*. Dado lo que sé del contenido, este vector mezcla dos necesidades distintas en un punto medio que no es fiel a ninguna.

### Paso 2 — Búsqueda semántica con la transcripción (k=5)

`/search` recibe el texto y lo re-embebe en servidor (mismo modelo), así que se le pasa la transcripción tal cual:

```bash
python -c "import json;print(json.dumps({'query':open('examples/transcripts/02_ambiguous.txt',encoding='utf-8').read(),'k':5}))" \
  | curl -s -X POST localhost:8000/search -H "Content-Type: application/json" -d @- \
  | python -m json.tool
```

Respuesta cruda (se omite el campo `query`, que es la transcripción completa):

```json
{
  "k": 5,
  "search_time_ms": 1007,
  "results": [
    { "chunk_id": 40, "document_id": 12, "chunk_type": "budget_component",
      "content": "[Project: SaaS bookkeeping platform for small businesses with bank feed sync] ... Component: Tax-ready reports ... Estimated hours: 240",
      "distance": 0.4675, "metadata": {"client_sector": "saas", "budget_id": "BUD-2024-012", "estimated_hours": 240} },
    { "chunk_id": 38, "document_id": 12, "chunk_type": "budget_component",
      "content": "[Project: SaaS bookkeeping platform ...] ... Component: Double-entry ledger ... Estimated hours: 220",
      "distance": 0.4913, "metadata": {"client_sector": "saas", "budget_id": "BUD-2024-012", "estimated_hours": 220} },
    { "chunk_id": 39, "document_id": 12, "chunk_type": "budget_component",
      "content": "[Project: SaaS bookkeeping platform ...] ... Component: Bank feed sync ... Plaid integration ... Estimated hours: 200",
      "distance": 0.4947, "metadata": {"client_sector": "saas", "budget_id": "BUD-2024-012", "estimated_hours": 200} },
    { "chunk_id": 19, "document_id": 5, "chunk_type": "budget_component",
      "content": "[Project: Card payment orchestrator with multi-acquirer routing] ... Component: Settlement reconciliation ... Estimated hours: 140",
      "distance": 0.5243, "metadata": {"client_sector": "finance", "budget_id": "BUD-2023-005", "estimated_hours": 140} },
    { "chunk_id": 16, "document_id": 4, "chunk_type": "budget_component",
      "content": "[Project: Industrial IoT platform aggregating PLC telemetry across factories] ... Component: Real-time dashboards ... Estimated hours: 200",
      "distance": 0.5273, "metadata": {"client_sector": "industrial", "budget_id": "BUD-2024-004", "estimated_hours": 200} }
  ]
}
```

### Comentario por chunk

| # | chunk | Presupuesto (proyecto) | Sector | dist. | ¿Relevante para lo que pide el cliente? |
| --- | --- | --- | --- | --- | --- |
| 1 | 40 | SaaS bookkeeping for small businesses w/ bank feed sync (BUD-2024-012) | saas | 0.4675 | **Sí.** "Better reports/dashboards" + "small businesses" → Tax-ready reports. El mejor match del facet *reporting*. |
| 2 | 38 | mismo (BUD-2024-012) | saas | 0.4913 | **Parcial.** Mismo presupuesto; un *double-entry ledger* no es lo pedido, pero el proyecto (bookkeeping de pymes) es el más cercano al cliente. |
| 3 | 39 | mismo (BUD-2024-012) | saas | 0.4947 | **Sí.** "Sincroniza con su contabilidad" (competidor) ≈ *Bank feed sync* (Plaid). Buen match del facet *integración/accounting*. |
| 4 | 19 | Card payment orchestrator (BUD-2023-005) | finance | 0.5243 | **Tangencial.** Toca el facet *pagos*, pero es reconciliación back-office, no aceptación de pagos / invoice-pay-link. El facet pagos aparece débil y sesgado. |
| 5 | 16 | Industrial IoT platform (BUD-2024-004) | industrial | 0.5273 | **Falso positivo.** Recuperado solo por la palabra "dashboards". Sector *industrial* (telemetría de fábricas), nada que ver con fintech de pymes. |

**Lectura honesta del trace.** No es un desastre: el presupuesto dominante (*bookkeeping de pymes con bank-feed*) es de verdad el vecino más cercano al cliente. Pero (a) las distancias se comprimen en una banda estrechísima **0.467–0.527** (Δ≈0.06; la query limpia de S08 bajaba a ~0.41 con más separación), (b) **3 de 5** resultados son el mismo documento, (c) la segunda necesidad explícita —*pagos*— solo asoma en el puesto 4 y mal representada, y (d) se cuela un componente de **otro sector** por una sola palabra clave.

---

## 3. Diagnóstico: cinco fallos identificados

### Fallo 1 — Una transcripción multi-tema se colapsa en un solo vector y pierde facetas
- **Problema observado.** El Paso 1 muestra `chunks=1`: los 525 tokens → un vector. En el Paso 2, 3/5 resultados son el presupuesto de *bookkeeping* y la necesidad de *pagos* casi desaparece (solo el chunk 19, back-office). La transcripción pide **dos** cosas; el retrieval solo refleja una.
- **Causa probable.** Se embebe la transcripción entera como una sola query. El promedio diluye los temas minoritarios; gana el facet dominante (reporting/pymes).
- **Propuesta de solución.** Una etapa de **descomposición** de la transcripción en sub-necesidades (o multi-intención) y un retrieval por cada una, fusionando resultados, antes de la búsqueda.

### Fallo 2 — Granularidad asimétrica query/chunk: las distancias se comprimen y el ranking pierde discriminación
- **Problema observado.** Top-5 en banda **0.467–0.527** (Δ≈0.06). Una query difusa de 525 tokens contra chunks de ~80–150 tokens (un componente) aplana los scores: el 1.º y el 5.º casi empatan, así que el ranking aporta poca señal de confianza.
- **Causa probable.** Query (transcripción larga) y corpus (componentes sueltos) viven en granularidades muy distintas; el coseno sobre un vector promedio comprime el rango.
- **Propuesta de solución.** Igualar granularidad: derivar una query **corta y enfocada** (la necesidad extraída) comparable a un chunk, y/o indexar también un nivel de resumen por presupuesto.

### Fallo 3 — Se embebe el texto crudo: ruido conversacional dentro del vector, sin construcción de query
- **Problema observado.** El campo `query` reenviado contiene saludos, etiquetas `CLIENT:`/`CONSULTANT:`, muletillas ("um"), y tangentes de runway/budget ("duct-taping the spreadsheet"). De 525 tokens, la mayoría no dicen *qué* construir.
- **Causa probable.** No hay paso de formulación de query: el endpoint embebe la transcripción literal. (Existe un extractor LLM de metadata en el path CAG —`llm_service`— pero **no** está conectado al retrieval.)
- **Propuesta de solución.** Un **Query Builder / extractor de necesidad** (reutilizando ese extractor) que convierta la transcripción en una necesidad estructurada (sector, tecnologías, alcance) y embeba *eso*.

### Fallo 4 — Sin umbral de relevancia ni conciencia de sector: falsos positivos cross-dominio
- **Problema observado.** El chunk 16 (puesto 5, d=0.527) es de un proyecto **industrial** de telemetría de fábricas, recuperado solo porque la transcripción dice "dashboards". Entra casi empatado con resultados on-topic, y el sistema siempre devuelve `k=5` sin filtrar.
- **Causa probable.** Top-k vectorial puro con `k` fijo, sin umbral de distancia y sin usar la metadata de sector (que existe en `chunk.metadata` pero no se aplica).
- **Propuesta de solución.** Una **compuerta de relevancia** (umbral de distancia / "no tengo precedentes buenos") y, opcionalmente, pre-filtro por sector inferido. *(El filtrado por metadata es además tema del directo; aquí solo se señala.)*

### Fallo 5 — El retrieval es un callejón sin salida: no hay augmentation ni generación, y está desconectado del estimador
- **Problema observado.** `/search` devuelve 5 componentes con horas (240/220/200/140/200) de **3 proyectos distintos**, crudos. Nada los agrega ni los convierte en una estimación. El path que sí genera (`llm_service`) nunca llama a `/search` (ver diagrama §1).
- **Causa probable.** El pipeline vectorial (ingest+embed+search) y la generación (CAG) son dos subsistemas inconexos; falta la etapa de **augmentation** y un **orquestador** que cablee recuperación → generación.
- **Propuesta de solución.** Un **ensamblador de contexto** (agrupa chunks por presupuesto, adjunta horas/metadata) que alimente una etapa de **generación fundamentada**, expuesta por un **orquestador RAG** que encadene query→retrieve→augment→generate.

### Otros (menos críticos)
- **Sin deduplicación por presupuesto.** 3/5 resultados son BUD-2024-012; una estimación ingenua contaría horas del mismo proyecto varias veces.
- **La latencia no es el problema (todavía).** `search_time_ms=1007` está dominado por la llamada de embedding de la query (~0.6–1 s de OpenAI), no por el seq scan sin índice. El índice vectorial (tema del directo) no es el cuello de botella a este volumen.
- **Riesgo cross-lingual.** El corpus está en inglés; transcripciones en español recuperarían peor. No se ejercita aquí (transcripción en inglés) pero acecha en producción.

---

## 4. Propuesta de evolución arquitectónica

Mismas tres capas. **Verde = cajas nuevas** en el servicio IA para cerrar el bucle transcripción → estimación. Lo azul ya existe y se **reutiliza** (embedder, retriever `/search`, pgvector, y `llm_service` ahora en modo RAG).

```mermaid
flowchart TB
    subgraph FE["Frontend"]
        ST["Streamlit client"]
    end

    subgraph AIS["Servicio IA - RAG end-to-end"]
        direction TB
        QB["Need Extractor / Query Builder<br/>LLM: transcripción → necesidad estructurada<br/>(sector, tecnologías, alcance, intenciones)"]
        ORq["Retrieval orchestrator<br/>por intención: embebe + /search<br/>+ umbral de relevancia + filtro sector + dedup"]
        EMBD["embedder.py<br/>text-embedding-3-small (1536d)"]
        SEARCH["POST /search (retriever)<br/>cosine_distance · top-k"]
        DB[("Postgres + pgvector<br/>documents · chunks")]
        AUG["Context Assembler / Augmenter<br/>agrupa chunks por presupuesto<br/>+ horas/metadata → prompt fundamentado"]
        GEN["Estimation Generator<br/>llm_service en modo RAG<br/>→ componentes, rango de horas, supuestos, citas"]
        RAG["POST /estimate (orquestador RAG)<br/>query → retrieve → augment → generate"]

        RAG --> QB --> ORq
        ORq --> EMBD
        ORq --> SEARCH --> DB --> SEARCH
        ORq --> AUG --> GEN --> RAG
    end

    ST -->|"transcript"| RAG
    RAG -->|"estimación fundamentada + precedentes citados"| ST

    classDef impl fill:#dbe9ff,stroke:#3b6fb0,color:#10243e;
    classDef new fill:#d6f5dd,stroke:#2e8b57,stroke-width:2px,color:#14361f;
    class EMBD,SEARCH,DB impl;
    class QB,ORq,AUG,GEN,RAG new;
```

**Responsabilidades, datos y la pieza crítica.** El **Query Builder** convierte la transcripción cruda en una *necesidad estructurada* (sector, tecnologías, alcance, lista de intenciones); ese JSON viaja al **Retrieval orchestrator**, que por cada intención embebe (embedder existente) y llama al **retriever** `/search`, aplica umbral + filtro de sector + dedup, y emite un set de chunks limpio. El **Context Assembler** agrupa esos chunks por presupuesto y arma un prompt fundamentado (evidencia + horas), que el **Estimation Generator** (el `llm_service` actual, ahora en modo RAG) convierte en una estimación con rango de horas, supuestos y precedentes citados; todo lo orquesta `POST /estimate`. **Si solo pudiera construir una pieza, sería el Query Builder/Need Extractor**: el trace localiza la raíz del problema en la *query*, no en el retriever ni en la BD (vector promediado → distancias 0.467–0.527, faceta de pagos perdida, falso positivo industrial). Una query limpia mejora de inmediato el `/search` que **ya funciona**, a coste casi nulo; en cambio, montar la generación sobre un retrieval ruidoso solo produciría estimaciones seguras pero mal fundamentadas (garbage-in, garbage-out con barniz de confianza).
