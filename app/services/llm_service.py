"""Servicio LLM con soporte multi-turno, extractor de metadata y
observabilidad por llamada (latency, tokens, cost).
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import anthropic

from app.config import settings
from app.context.examples import ESTIMATION_EXAMPLES
from app.sessions import ProjectMetadata

logger = logging.getLogger(__name__)


# Precio por 1M tokens en USD. Fuente: tabla publica Anthropic.
# Mantenido como constante de modulo - cambia con el tiempo.
MODEL_COSTS: dict[str, dict[str, float]] = {
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00},
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00},
    "claude-opus-4-7": {"input": 15.00, "output": 75.00},
    # Fallback aproximado para variantes desconocidas.
    "_default": {"input": 1.00, "output": 5.00},
}


@dataclass
class LLMCall:
    """Resultado observable de una llamada al LLM."""

    text: str
    model: str
    provider: str
    latency_ms: float
    tokens_in: int
    tokens_out: int
    cost_usd: float


def _price(model: str) -> dict[str, float]:
    return MODEL_COSTS.get(model, MODEL_COSTS["_default"])


def _cost_for(model: str, tokens_in: int, tokens_out: int) -> float:
    price = _price(model)
    return (tokens_in * price["input"] + tokens_out * price["output"]) / 1_000_000.0


def _render_metadata_block(metadata: ProjectMetadata) -> str:
    if metadata.is_empty():
        return "<project_metadata>\n(no facts captured yet)\n</project_metadata>"
    techs = ", ".join(metadata.mentioned_technologies) or "n/a"
    return (
        "<project_metadata>\n"
        f"- project_name: {metadata.project_name or 'n/a'}\n"
        f"- assumed_team_size: {metadata.assumed_team_size if metadata.assumed_team_size is not None else 'n/a'}\n"
        f"- mentioned_technologies: {techs}\n"
        f"- agreed_scope: {metadata.agreed_scope or 'n/a'}\n"
        "</project_metadata>"
    )


def build_system_prompt(metadata: ProjectMetadata) -> str:
    examples_text = ""
    for i, example in enumerate(ESTIMATION_EXAMPLES, 1):
        examples_text += (
            f"\n### Ejemplo {i}:\n"
            f"**Resumen de reunion:** {example['meeting_summary']}\n"
            f"**Estimacion generada:**\n{example['estimation']}\n---\n"
        )

    metadata_block = _render_metadata_block(metadata)

    return f"""Eres un estimador de software experto con 10 anos de experiencia.
Tu tarea es analizar transcripciones de reuniones con clientes y generar estimaciones detalladas de proyectos de software.

Estos son los hechos conocidos del proyecto en curso (memoria persistente entre turnos):

{metadata_block}

Aqui tienes ejemplos de estimaciones previas que debes usar como referencia de formato y nivel de detalle:

{examples_text}

Instrucciones:
- Mantente coherente con los hechos del bloque <project_metadata>. Si el cliente cambia algo, asume el nuevo dato y refleja el cambio en la respuesta.
- Genera estimaciones en el mismo formato que los ejemplos.
- Desglosa las tareas con horas especificas.
- Incluye equipo recomendado y duracion.
- Se realista y conservador en las estimaciones.
- Si falta informacion clave, indicalo al final.
"""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def _call(
    *, system: str, messages: list[dict], max_tokens: int
) -> LLMCall:
    client = _client()
    started = time.perf_counter()
    # Retry simple ante 5xx / rate limit transitorios de la API.
    response = None
    for attempt in range(3):
        try:
            response = client.messages.create(
                model=settings.llm_model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
            )
            break
        except (anthropic.InternalServerError, anthropic.RateLimitError,
                anthropic.APITimeoutError) as exc:
            if attempt == 2:
                raise
            wait = 2 ** attempt
            logger.warning("llm transient error attempt=%s wait=%ss: %s", attempt, wait, exc)
            time.sleep(wait)
    assert response is not None
    latency_ms = (time.perf_counter() - started) * 1000.0
    text = response.content[0].text
    usage = getattr(response, "usage", None)
    tokens_in = int(getattr(usage, "input_tokens", 0) or 0)
    tokens_out = int(getattr(usage, "output_tokens", 0) or 0)
    cost = _cost_for(settings.llm_model, tokens_in, tokens_out)
    return LLMCall(
        text=text,
        model=settings.llm_model,
        provider=settings.llm_provider,
        latency_ms=latency_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost,
    )


def generate_estimation(
    user_message: str,
    history_messages: list[dict],
    metadata: ProjectMetadata,
) -> LLMCall:
    """Llama al LLM con system + historial previo + nuevo turno del usuario."""
    messages = [*history_messages, {"role": "user", "content": user_message}]
    return _call(
        system=build_system_prompt(metadata),
        messages=messages,
        max_tokens=1500,
    )


_EXTRACTOR_SYSTEM = """Eres un extractor estructurado. Lees una conversacion
entre un cliente y un estimador de software y devuelves UNICAMENTE un JSON
valido con los hechos confirmados o razonablemente inferidos del proyecto.

Schema (todos los campos opcionales, omite los que no tengas claros):
{
  "project_name": string | null,
  "assumed_team_size": integer | null,
  "mentioned_technologies": [string, ...],
  "agreed_scope": string | null
}

Reglas:
- No inventes. Si no aparece explicito ni se deduce claramente, usa null o lista vacia.
- `agreed_scope` es una frase corta (max 200 chars) resumiendo el alcance acordado.
- `mentioned_technologies` solo nombres concretos (React, PostgreSQL, AWS, ...), no categorias vagas.
- Devuelve SOLO el JSON, sin markdown, sin comentarios.
"""


def extract_metadata_update(
    user_message: str,
    assistant_message: str,
) -> tuple[ProjectMetadata, LLMCall | None]:
    prompt = (
        "Conversacion (ultimo turno):\n\n"
        f"[user]\n{user_message}\n\n[assistant]\n{assistant_message}\n\n"
        "Extrae el JSON segun el schema."
    )
    try:
        call = _call(
            system=_EXTRACTOR_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=400,
        )
        raw = call.text.strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:].strip()
        data = json.loads(raw)
        return ProjectMetadata.model_validate(data), call
    except Exception as exc:  # noqa: BLE001
        logger.warning("metadata extractor failed: %s", exc)
        return ProjectMetadata(), None
