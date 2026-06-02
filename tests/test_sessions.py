"""Tests de integracion del Paso 7 del ejercicio."""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.sessions import DEFAULT_MAX_TURNS, session_store


pytestmark = pytest.mark.asyncio


async def _create(client: AsyncClient) -> str:
    resp = await client.post("/sessions")
    assert resp.status_code == 201
    return resp.json()["session_id"]


async def test_session_metadata_updates_across_turns(
    client: AsyncClient, fake_llm: dict
) -> None:
    session_id = await _create(client)

    r1 = await client.post(
        f"/sessions/{session_id}/estimate",
        data={
            "transcript": (
                "Hola, somos FintechCorp y queremos construir un backend en FastAPI "
                "con PostgreSQL. Asumimos tres desarrolladores."
            )
        },
    )
    assert r1.status_code == 200, r1.text
    body1 = r1.json()
    assert body1["project_metadata"]["project_name"] == "FintechCorp"
    assert "FastAPI" in body1["project_metadata"]["mentioned_technologies"]
    assert body1["project_metadata"]["assumed_team_size"] == 3

    r2 = await client.post(
        f"/sessions/{session_id}/estimate",
        data={
            "transcript": "Anadimos React en el frontend. El proyecto sigue siendo FintechCorp."
        },
    )
    assert r2.status_code == 200, r2.text
    md2 = r2.json()["project_metadata"]
    # Tecnologias acumuladas sin perder las anteriores.
    assert "React" in md2["mentioned_technologies"]
    assert "FastAPI" in md2["mentioned_technologies"]
    assert "PostgreSQL" in md2["mentioned_technologies"]
    assert md2["project_name"] == "FintechCorp"
    assert md2["assumed_team_size"] == 3


async def test_pdf_attachment_changes_output(
    client: AsyncClient, fake_llm: dict, sample_pdf_bytes: bytes
) -> None:
    session_id = await _create(client)

    r_plain = await client.post(
        f"/sessions/{session_id}/estimate",
        data={"transcript": "Necesitamos un backend de autenticacion."},
    )
    assert r_plain.status_code == 200
    plain_text = r_plain.json()["estimation"]
    assert "[ATTACHMENT-AWARE]" not in plain_text

    session_id2 = await _create(client)
    r_pdf = await client.post(
        f"/sessions/{session_id2}/estimate",
        data={"transcript": "Necesitamos un backend de autenticacion."},
        files=[("attachments", ("spec.pdf", sample_pdf_bytes, "application/pdf"))],
    )
    assert r_pdf.status_code == 200, r_pdf.text
    body = r_pdf.json()
    assert "spec.pdf" in body["attachments_processed"]
    assert "[ATTACHMENT-AWARE]" in body["estimation"]


async def test_sliding_window_caps_history(
    client: AsyncClient, fake_llm: dict
) -> None:
    session_id = await _create(client)

    for i in range(8):
        resp = await client.post(
            f"/sessions/{session_id}/estimate",
            data={"transcript": f"Turno {i}: pequena iteracion mas."},
        )
        assert resp.status_code == 200, resp.text

    # El historial servido a la API LLM en cada llamada incluye los
    # turnos anteriores + el nuevo user. Tras 8 turnos, el ultimo prompt
    # debe haber visto a lo sumo MAX_TURNS*2 + 1 mensajes (los pares
    # almacenados + el user del turno actual).
    primary_lengths = [
        n for n in fake_llm["primary_messages_lengths"]
    ]
    assert primary_lengths, "no se registraron llamadas primarias"
    max_allowed = DEFAULT_MAX_TURNS * 2 + 1
    assert max(primary_lengths) <= max_allowed, (
        f"se enviaron {max(primary_lengths)} mensajes, max permitido {max_allowed}"
    )

    # Estado final tambien respeta el cap.
    state = session_store.require(session_id)
    assert len(state.history) <= DEFAULT_MAX_TURNS * 2
