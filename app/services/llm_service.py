"""Servicio LLM con soporte multi-turno y extractor de project_metadata.

El system prompt se regenera en cada llamada inyectando el bloque
<project_metadata> con los hechos conocidos. Tras la respuesta, una
segunda llamada (extractor) actualiza el ProjectMetadata de la sesion.
"""
from __future__ import annotations

import json
import logging

import anthropic

from app.config import settings
from app.context.examples import ESTIMATION_EXAMPLES
from app.sessions import ProjectMetadata

logger = logging.getLogger(__name__)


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


def generate_estimation(
    user_message: str,
    history_messages: list[dict],
    metadata: ProjectMetadata,
) -> str:
    """Llama al LLM con system + historial previo + nuevo turno del usuario.

    `history_messages` es la salida de ConversationHistory.to_messages() y NO
    incluye el mensaje actual del usuario (se anade aqui).
    """
    client = _client()
    messages = [*history_messages, {"role": "user", "content": user_message}]
    response = client.messages.create(
        model=settings.llm_model,
        max_tokens=1500,
        system=build_system_prompt(metadata),
        messages=messages,
    )
    return response.content[0].text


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
) -> ProjectMetadata:
    """Segunda llamada al LLM para extraer hechos del nuevo turno.

    Si el JSON viene mal, devolvemos un ProjectMetadata vacio en lugar de
    propagar el error: el turno principal ya tuvo exito y no queremos
    romper la respuesta al usuario.
    """
    client = _client()
    prompt = (
        "Conversacion (ultimo turno):\n\n"
        f"[user]\n{user_message}\n\n[assistant]\n{assistant_message}\n\n"
        "Extrae el JSON segun el schema."
    )
    try:
        response = client.messages.create(
            model=settings.llm_model,
            max_tokens=400,
            system=_EXTRACTOR_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
        # Tolerancia a fences accidentales.
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:].strip()
        data = json.loads(raw)
        return ProjectMetadata.model_validate(data)
    except Exception as exc:  # noqa: BLE001
        logger.warning("metadata extractor failed: %s", exc)
        return ProjectMetadata()
