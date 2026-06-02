# SANITY_CHECK — text-embedding-3-small

Modelo: `text-embedding-3-small` (dimensión 1536, valor por defecto).
Script utilizado: `scripts/compare.py`. Similitud calculada como coseno
del producto escalar dividido por el producto de las normas.

## Resultados de las tres parejas

| Pareja | Texto A | Texto B | Similitud coseno | Expectativa |
|--------|---------|---------|-----------------:|-------------|
| A — semánticamente cercanos | "OAuth 2.0 authentication backend with JWT tokens for fintech mobile app" | "Authorization service using JSON Web Tokens for a banking application" | **0.5957** | > 0.6 (orientativo) |
| B — no relacionados | "OAuth 2.0 authentication backend with JWT tokens for fintech mobile app" | "Database migration from MySQL to PostgreSQL with zero downtime" | **0.1920** | < 0.4 |
| C — genéricos y ambiguos | "Backend services" | "API development" | **0.5407** | sin expectativa fija |

## Lectura

El pipeline discrimina correctamente entre textos cercanos y lejanos: la
pareja B (0.19) está muy por debajo de A (0.60) y de C (0.54), que es lo
mínimo que pedimos al sanity check. Lo más interesante es que la pareja A
cae **justo en la frontera del orientativo > 0.6** (0.5957). Es una señal
que merece anotar: a pesar de que los dos textos hablan literalmente de
"JWT" y "autenticación/autorización para banca", el modelo penaliza los
sinónimos no lexicales (OAuth 2.0 vs Authorization service, fintech mobile
app vs banking application) más de lo que la intuición humana sugeriría.
Resultado a discutir en directo: si nuestros chunks reales se parecen más
a A o a C, un threshold de retrieval fijo en 0.6 corre riesgo de barrer
falsos negativos en consultas con poco solape lexical.

La pareja C (0.54) confirma el otro frente del problema: textos genéricos
y cortos como "Backend services" / "API development" puntúan tan alto
como una pareja temáticamente específica. El modelo no tiene anclaje de
contexto para distinguir genericidad, y eso refuerza la decisión del
chunker estructural de prepender el contexto del presupuesto padre
(project_summary, sector, año, stack) al texto del componente — sin esa
cabecera contextual, un componente llamado "Backend services" colisionaría
con cualquier proyecto similar y la búsqueda perdería precisión.
