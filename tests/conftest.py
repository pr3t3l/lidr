"""Fixtures comunes. Stubea la API de Anthropic para que los tests corran
offline y sin gastar tokens.
"""
from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pypdf import PdfWriter


@pytest.fixture
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Sustituye el cliente Anthropic por un fake deterministico.

    El generador principal devuelve un texto que incluye el numero de
    mensajes que recibio, para que los tests puedan verificar cuantos
    turnos viajaron a la API (validacion de ventana deslizante).
    El extractor devuelve un JSON parseable derivado del prompt.
    """
    state: dict[str, Any] = {
        "primary_messages_lengths": [],
        "extract_calls": 0,
    }

    class _FakeContent:
        def __init__(self, text: str) -> None:
            self.text = text

    class _FakeUsage:
        def __init__(self, tin: int, tout: int) -> None:
            self.input_tokens = tin
            self.output_tokens = tout

    class _FakeResponse:
        def __init__(self, text: str, tin: int = 100, tout: int = 50) -> None:
            self.content = [_FakeContent(text)]
            self.usage = _FakeUsage(tin, tout)

    class _FakeMessages:
        def create(self, *, model: str, max_tokens: int, system: str,
                   messages: list[dict]) -> _FakeResponse:
            is_extractor = "extractor estructurado" in system
            if is_extractor:
                state["extract_calls"] += 1
                user_text = messages[-1]["content"].lower()
                project_name = None
                if "fintechcorp" in user_text:
                    project_name = "FintechCorp"
                elif "acme" in user_text:
                    project_name = "Acme"
                tech_canonical = {
                    "react": "React",
                    "postgresql": "PostgreSQL",
                    "fastapi": "FastAPI",
                    "python": "Python",
                    "stripe": "Stripe",
                }
                techs = [name for kw, name in tech_canonical.items() if kw in user_text]
                payload = {
                    "project_name": project_name,
                    "assumed_team_size": 3 if "tres desarrolladores" in user_text else None,
                    "mentioned_technologies": techs,
                    "agreed_scope": None,
                }
                import json
                return _FakeResponse(json.dumps(payload))
            state["primary_messages_lengths"].append(len(messages))
            last_user = messages[-1]["content"]
            tail = ""
            if "attachment:" in last_user:
                tail = " [ATTACHMENT-AWARE]"
            return _FakeResponse(
                f"## Estimacion generada (fake)\nTurnos recibidos: {len(messages)}.{tail}"
            )

    class _FakeAnthropic:
        def __init__(self, *, api_key: str) -> None:  # noqa: D401
            self.messages = _FakeMessages()

    monkeypatch.setattr(
        "app.services.llm_service.anthropic.Anthropic", _FakeAnthropic
    )
    return state


@pytest.fixture
def reset_store() -> Iterator[None]:
    from app.sessions import session_store

    session_store._sessions.clear()  # noqa: SLF001
    yield
    session_store._sessions.clear()  # noqa: SLF001


@pytest.fixture
async def client(
    reset_store: None,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncClient:
    # app.main creates the embedding chunker at import time. Keep the API tests
    # fully offline instead of letting tiktoken download cl100k_base on a fresh
    # machine; token-count accuracy is outside these session tests.
    class _OfflineEncoding:
        @staticmethod
        def encode(text: str) -> list[str]:
            return text.split()

    monkeypatch.setattr(
        "tiktoken.encoding_for_model",
        lambda _model: _OfflineEncoding(),
    )
    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
def sample_pdf_bytes() -> bytes:
    """Un PDF minimo con texto extraible (1 pagina, sin texto real).

    pypdf necesita un PDF estructuralmente valido. Para que `extract_text`
    devuelva algo, generamos un PDF con una pagina en blanco y luego
    insertamos texto usando un PDF prefabricado en bytes.
    """
    # PDF minimo valido con la cadena "FintechCorp PSD2 OAuth" extraible.
    # Construido a mano para no depender de reportlab.
    pdf = (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
        b"/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
        b"4 0 obj<</Length 78>>stream\n"
        b"BT /F1 12 Tf 72 720 Td (FintechCorp PSD2 OAuth specification) Tj ET\n"
        b"endstream endobj\n"
        b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        b"xref\n0 6\n"
        b"0000000000 65535 f \n"
        b"0000000010 00000 n \n"
        b"0000000053 00000 n \n"
        b"0000000098 00000 n \n"
        b"0000000183 00000 n \n"
        b"0000000291 00000 n \n"
        b"trailer<</Size 6/Root 1 0 R>>\n"
        b"startxref\n350\n%%EOF\n"
    )
    return pdf
