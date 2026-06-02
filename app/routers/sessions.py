"""Endpoints de sesiones conversacionales con adjuntos."""
from __future__ import annotations

import logging

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.config import settings
from app.services import attachment_service
from app.services.llm_service import extract_metadata_update, generate_estimation
from app.sessions import ProjectMetadata, session_store

logger = logging.getLogger(__name__)

router = APIRouter()


class CreateSessionResponse(BaseModel):
    session_id: str


class SessionEstimateResponse(BaseModel):
    session_id: str
    estimation: str
    project_metadata: ProjectMetadata
    history_length: int
    attachments_processed: list[str]
    model: str
    provider: str


class SessionStateResponse(BaseModel):
    session_id: str
    project_metadata: ProjectMetadata
    history: list[dict]


@router.post("", response_model=CreateSessionResponse, status_code=201)
async def create_session() -> CreateSessionResponse:
    session_id = session_store.create()
    return CreateSessionResponse(session_id=session_id)


@router.get("/{session_id}", response_model=SessionStateResponse)
async def get_session(session_id: str) -> SessionStateResponse:
    state = session_store.get(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="session not found")
    snap = state.snapshot()
    return SessionStateResponse(
        session_id=snap.session_id,
        project_metadata=snap.project_metadata,
        history=[m.model_dump() for m in snap.history],
    )


@router.post("/{session_id}/estimate", response_model=SessionEstimateResponse)
async def estimate_in_session(
    session_id: str,
    transcript: str = Form(...),
    attachments: list[UploadFile] | None = File(default=None),
) -> SessionEstimateResponse:
    state = session_store.get(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="session not found")

    # 1. Procesar adjuntos (camino B: extraccion local).
    extracted = []
    processed_names: list[str] = []
    if attachments:
        for upload in attachments:
            if not upload or not upload.filename:
                continue
            data = await upload.read()
            try:
                extracted.append(attachment_service.extract(upload.filename, data))
                processed_names.append(upload.filename)
            except attachment_service.UnsupportedAttachmentError as exc:
                raise HTTPException(status_code=415, detail=str(exc)) from exc

    attachments_block = attachment_service.render_for_prompt(extracted)
    user_message = transcript
    if attachments_block:
        user_message = f"{transcript}\n\n{attachments_block}"

    # 2. Llamada principal al LLM con historial + system prompt enriquecido.
    history_messages = state.history.to_messages()
    try:
        assistant_text = generate_estimation(
            user_message=user_message,
            history_messages=history_messages,
            metadata=state.project_metadata,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("LLM call failed for session %s", session_id)
        raise HTTPException(status_code=500, detail="LLM call failed") from exc

    # 3. Persistir el turno en el historial (ventana deslizante).
    state.history.append("user", user_message)
    state.history.append("assistant", assistant_text)

    # 4. Extractor de metadata: fusiona sobre lo que ya teniamos.
    delta = extract_metadata_update(user_message, assistant_text)
    state.project_metadata = state.project_metadata.merge(delta)

    return SessionEstimateResponse(
        session_id=session_id,
        estimation=assistant_text,
        project_metadata=state.project_metadata,
        history_length=len(state.history),
        attachments_processed=processed_names,
        model=settings.llm_model,
        provider=settings.llm_provider,
    )


@router.delete("/{session_id}", status_code=204)
async def delete_session(session_id: str) -> None:
    session_store.reset(session_id)
