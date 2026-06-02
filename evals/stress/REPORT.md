# Stress test del CAG — REPORT

**Modelo:** `claude-haiku-4-5`. **Proveedor:** Anthropic. **Pricing aplicado:** $1.00 / $5.00 por 1M tokens (input/output).
**SLA bajo prueba:** `latency_budget = 6000 ms`, `cost_budget = $0.02 / turno`.
**Volumen ejecutado:** 75 filas en la matriz principal (3 escenarios × 5 tamaños de adjunto × 1 repetición × 5 turnos) + 10 filas en un run profundo de `growing` (size=0, 10 turnos). Total **85 filas reales sobre Anthropic**, coste agregado **$4.36**.
**Repeticiones:** `repeats=1`. Se asume que la varianza de `latency_ms` por turno es de ±20% (observada en el smoke run) y se discute en la lectura final. Con `repeats=3` el coste subiría a ≈$13 sin cambiar la forma de las curvas.

> El baseline al que se aplica este stress test es el de la sesión 5 *minimalista* (rama `pre-session-05`): historial con ventana deslizante (`MAX_TURNS=6` → 12 mensajes) y `ProjectMetadata` extraído turno a turno por una segunda llamada al LLM. **No hay anchors, summarizer acumulativo, cache, tier dinámico ni Actor-Critic-Boss.** Por eso `anchors_count`, `summary_chars` y `cache_hit_kind` aparecen siempre en `0`/`"none"` y `last_resolved_tier="default"`. El reporte mide lo que sí existe: latencia, tokens, coste, ventana, drift.

## 1. Tabla resumen

`P50/P95 lat` en ms. `sum$` = coste acumulado del bloque (escenario × tamaño × 5 turnos). `lat_ok` y `cost_ok` = fracción de turnos que pasan el presupuesto. `drift` = score medio de `MemoryDriftMetric` sobre todos los facts acumulados del escenario.

| scenario       | kb  | P50 lat | P95 lat | sum $  | lat_ok | cost_ok | drift |
|----------------|-----|--------:|--------:|-------:|-------:|--------:|------:|
| growing        | 0   |   6 250 |   9 709 | 0.0352 |   0.20 |    1.00 |  1.00 |
| growing        | 5   |   6 463 |   9 506 | 0.0616 |   0.20 |    1.00 |  1.00 |
| growing        | 20  |   7 041 |   8 402 | 0.1642 |   0.20 |    0.00 |  1.00 |
| growing        | 50  |   7 331 |   8 276 | 0.3700 |   0.00 |    0.00 |  1.00 |
| growing        | 100 |  12 427 |  15 819 | 0.7213 |   0.00 |    0.00 |  1.00 |
| pivot          | 0   |  12 609 |  14 873 | 0.0619 |   0.00 |    1.00 |  1.00 |
| pivot          | 5   |   9 444 |  14 568 | 0.0801 |   0.00 |    0.80 |  1.00 |
| pivot          | 20  |  10 196 |  17 900 | 0.1845 |   0.00 |    0.00 |  1.00 |
| pivot          | 50  |  12 827 |  15 275 | 0.3914 |   0.00 |    0.00 |  1.00 |
| pivot          | 100 |  14 908 |  15 842 | 0.7294 |   0.00 |    0.00 |  1.00 |
| contradiction  | 0   |   8 138 |  12 090 | 0.0464 |   0.00 |    1.00 |  1.00 |
| contradiction  | 5   |   5 914 |   7 101 | 0.0583 |   0.60 |    1.00 |  1.00 |
| contradiction  | 20  |  14 485 |  75 873 | 0.1864 |   0.00 |    0.00 |  1.00 |
| contradiction  | 50  |  15 118 |  16 642 | 0.3887 |   0.00 |    0.00 |  1.00 |
| contradiction  | 100 |  16 932 |  20 126 | 0.7404 |   0.00 |    0.00 |  1.00 |

**Cache hit rate (exact y semantic): 0%** en toda la matriz. La baseline no implementa cache; se reporta como invariante para hacer explícito que **la totalidad del coste reportado se paga al proveedor**. Cualquier sesión que introduzca cache moverá esta línea base de forma drástica.

## 2. Las tres curvas

### Curva A — latencia vs `tokens_in`

Cubetas equiprobables de 9 turnos (las 75 filas de la matriz, ordenadas por `tokens_in`).

| `tokens_in` (rango)   |   n |  P50 ms |  P95 ms |
|-----------------------|----:|--------:|--------:|
| 1 554 — 4 260         |   9 |   8 138 |  12 090 |
| 4 618 — 7 601         |   9 |   7 695 |  13 352 |
| 7 858 — 11 570        |   9 |   7 031 |  14 873 |
| 11 620 — 25 856       |   9 |   8 258 |  14 568 |
| 26 125 — 45 833       |   9 |  12 373 |  75 873 |
| 58 233 — 61 487       |   9 |   9 934 |  16 642 |
| 61 747 — 115 506      |   9 |  12 427 |  16 259 |
| 116 017 — 120 639     |   9 |  15 683 |  20 126 |
| 225 403 — 226 350     |   3 |  15 842 |  19 226 |

La latencia P50 crece de **~8 s con 2 k tokens** a **~16 s con 225 k tokens**. Hay un outlier en la cubeta 26 k–46 k (P95 = 75 873 ms): el turno 1 de `contradiction` con 20 KB de adjunto sufrió un reintento transitorio del cliente Anthropic.

### Curva B — coste acumulado vs `turn_index` (size=0, aísla el efecto del historial)

Sin adjunto. Los tres escenarios divergen ligeramente en pendiente porque la longitud media de transcript por turno difiere, pero la forma es la misma: **crece de forma aproximadamente cuadrática** mientras el historial llena la ventana.

| scenario      | turn | cum $   |
|---------------|-----:|--------:|
| growing       |    1 | 0.0046  |
| growing       |    2 | 0.0107  |
| growing       |    3 | 0.0177  |
| growing       |    4 | 0.0258  |
| growing       |    5 | 0.0352  |
| pivot         |    1 | 0.0075  |
| pivot         |    2 | 0.0179  |
| pivot         |    3 | 0.0310  |
| pivot         |    4 | 0.0456  |
| pivot         |    5 | 0.0619  |
| contradiction |    1 | 0.0065  |
| contradiction |    2 | 0.0148  |
| contradiction |    3 | 0.0263  |
| contradiction |    4 | 0.0352  |
| contradiction |    5 | 0.0464  |

Extendiendo `growing` a 10 turnos (run profundo `results_deep_growing.csv`):

| turn | msgs ventana | tokens_in | cost $ | cum $  | latency ms |
|-----:|-------------:|----------:|-------:|-------:|-----------:|
|    1 |            2 |     1 660 | 0.0054 | 0.0054 |      7 631 |
|    2 |            4 |     2 544 | 0.0072 | 0.0126 |      6 302 |
|    3 |            6 |     3 596 | 0.0093 | 0.0219 |      9 092 |
|    4 |            8 |     5 017 | 0.0127 | 0.0346 |     12 072 |
|    5 |           10 |     6 540 | 0.0147 | 0.0493 |     12 774 |
|    6 |           12 |     8 072 | 0.0165 | 0.0658 |     12 624 |
|    7 |           12 |     9 618 | 0.0180 | 0.0838 |     12 391 |
|    8 |           12 |    10 488 | 0.0189 | 0.1027 |     11 606 |
|    9 |           12 |    11 208 | 0.0197 | 0.1224 |     12 389 |
|   10 |           12 |    11 716 | 0.0206 | 0.1430 |     17 201 |

**El cost_budget de $0.02/turno se rompe en el turno 10** (`cost_usd = $0.0206`). El coste del turno 10 multiplica por **3.8×** al del turno 1, aun con la ventana ya saturada al cap de 12 mensajes desde el turno 6 — la diferencia la pone el `ProjectMetadata` que crece con la conversación.

### Curva C — `MemoryDriftMetric` vs N (run profundo growing, 10 turnos)

| N (turn) | drift score |
|---------:|------------:|
|        1 |        1.00 |
|        2 |        1.00 |
|        3 |        1.00 |
|        4 |        1.00 |
|        5 |        1.00 |
|        6 |        1.00 |
|        7 |        1.00 |
|        8 |        1.00 |
|        9 |        1.00 |
|       10 |        1.00 |

**El drift score se mantiene en 1.00 a lo largo de los 10 turnos.** Hay dos razones distintas y conviene separarlas:
1. El `LLM extractor` de `ProjectMetadata` acumula tecnologías sin descartarlas (ver `ProjectMetadata.merge` en `app/sessions.py`). Cualquier fact que aparezca una vez sobrevive.
2. La ventana, aunque ya saturada a 12 mensajes, sigue conteniendo el último user+assistant donde se mencionan los facts recientes. Y el snapshot incluye `history` como fallback, lo que hace que `MemoryDriftMetric` los encuentre allí.

Este 1.00 es **degradación silenciosa, no fortaleza del sistema**. En los escenarios `pivot` y `contradiction` la métrica reporta `drift = 1.00` aunque sabemos por el diseño que el LLM debería *desplazar* el dato anterior (React → Flutter, 30K → 80K). El test pasa porque ambos quedan en metadata. Una métrica más estricta — “el dato vigente desplaza al obsoleto” — requeriría un *LLM-as-judge* o tracking explícito de `superseded_by`, deliberadamente fuera del scope (el enunciado prioriza determinismo).

## 3. Lectura — ¿dónde empieza a romperse mi CAG?

**Dominante de degradación: coste, no memoria ni latencia pura.** El cost_budget de $0.02/turno se rompe ya en el turno 1 con cualquier adjunto ≥20 KB (el primer turno con 100 KB de PDF cuesta $0.23 — 11× el presupuesto), y se rompe *sin adjuntos* en el turno 10 del escenario `growing`. La latencia es secundaria: P50 va de 8 s a 16 s al pasar de 2 k a 225 k tokens, así que un SLA realista de 20 s es perfectamente sostenible incluso saturando contexto. El recall de hechos, paradójicamente, “no falla nunca” en mi métrica binaria — y esa es la observación más cara del estudio: estoy **degradando silenciosamente** en el peor sentido del enunciado (`drift = 1.0` aunque el sistema está acumulando contradicciones en `mentioned_technologies` y dejando que el LLM elija). Una métrica binaria de “appears in haystack” disfraza el problema; un test rojo no salta cuando el sistema deja de discriminar entre lo vigente y lo obsoleto.

**Caso límite que justifica saltar a RAG.** Concretamente, los datos sugieren tres umbrales prácticos: (1) cualquier conversación con adjunto ≥20 KB sobrepasa el cost_budget desde el turno 1 y permanece sobre él en cada turno siguiente porque el PDF vive en el historial (turno 2 de growing/100KB sigue costando $0.12); (2) sin adjunto, el coste por turno se duplica entre turno 1 y turno 5 y multiplica por 3.8× entre turno 1 y turno 10 — proyectos de >20 turnos en CAG son inviables económicamente con esta configuración; (3) la métrica de drift no es suficiente: necesito **un test que el sistema pueda fallar** (un “fact vigente vs obsoleto” con LLM-judge, o una fact-table con TTL), porque hoy mi observabilidad me ciega frente al peor escenario. RAG resuelve los tres: el adjunto no entra en la ventana sino en el retriever, el historial efectivo se mantiene corto, y el chunk recuperado puede priorizarse por recency. Antes del directo me llevo este baseline cuantitativo: **mi CAG es estable hasta 5 turnos sin adjunto o 1 turno con adjunto < 20 KB; fuera de eso, RAG no es una mejora estética sino una decisión económica.**
