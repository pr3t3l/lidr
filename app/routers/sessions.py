"""Endpoints de sesiones conversacionales con adjuntos y telemetria por turno."""
from __future__ import annotations

import structlog
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.config import settings
from app.services import attachment_service
from app.services.llm_service import extract_metadata_update, generate_estimation
from app.sessions import ProjectMetadata, session_store

log = structlog.get_logger(__name__)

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
    turn_observed: dict


class SessionStateResponse(BaseModel):
    session_id: str
    project_metadata: ProjectMetadata
    history: list[dict]
    turn_index: int
    anchors_count: int
    summary_chars: int
    last_resolved_tier: str
    last_tier_rule: str
    last_turn_observation: dict | None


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
        turn_index=state.turn_index,
        anchors_count=state.anchors_count,
        summary_chars=state.summary_chars,
        last_resolved_tier=state.last_resolved_tier,
        last_tier_rule=state.last_tier_rule,
        last_turn_observation=state.last_turn_observation,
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
    attachments_total_chars = 0
    if attachments:
        for upload in attachments:
            if not upload or not upload.filename:
                continue
            data = await upload.read()
            try:
                att = attachment_service.extract(upload.filename, data)
                extracted.append(att)
                attachments_total_chars += att.char_count
                processed_names.append(upload.filename)
            except attachment_service.UnsupportedAttachmentError as exc:
                raise HTTPException(status_code=415, detail=str(exc)) from exc

    attachments_block = attachment_service.render_for_prompt(extracted)
    user_message = transcript
    if attachments_block:
        user_message = f"{transcript}\n\n{attachments_block}"

    enriched_transcript_chars = len(user_message)

    # 2. Llamada principal al LLM.
    history_messages = state.history.to_messages()
    try:
        call = generate_estimation(
            user_message=user_message,
            history_messages=history_messages,
            metadata=state.project_metadata,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("llm_call_failed", session_id=session_id)
        raise HTTPException(status_code=500, detail="LLM call failed") from exc

    # 3. Persistir el turno en el historial (ventana deslizante).
    state.history.append("user", user_message)
    state.history.append("assistant", call.text)

    # 4. Extractor de metadata (segunda llamada, opcional, suma al coste).
    delta, extractor_call = extract_metadata_update(user_message, call.text)
    state.project_metadata = state.project_metadata.merge(delta)

    # 5. Agregar observacion: cost/tokens combinan principal + extractor.
    total_tokens_in = call.tokens_in + (extractor_call.tokens_in if extractor_call else 0)
    total_tokens_out = call.tokens_out + (extractor_call.tokens_out if extractor_call else 0)
    total_cost = call.cost_usd + (extractor_call.cost_usd if extractor_call else 0.0)
    total_latency = call.latency_ms + (extractor_call.latency_ms if extractor_call else 0.0)

    state.turn_index += 1
    turn_observed = {
        "turn_index": state.turn_index,
        "session_id": session_id,
        "enriched_transcript_chars": enriched_transcript_chars,
        "attachments_total_chars": attachments_total_chars,
        "messages_in_window": len(state.history),
        "anchors_count": state.anchors_count,
        "summary_chars": state.summary_chars,
        "tokens_in": total_tokens_in,
        "tokens_out": total_tokens_out,
        "cost_usd": round(total_cost, 8),
        "latency_ms": round(total_latency, 3),
        "cache_hit_kind": "none",  # no hay cache en esta baseline
        "last_resolved_tier": state.last_resolved_tier,
    }
    state.last_turn_observation = turn_observed
    log.info("turn_observed", **turn_observed)

    return SessionEstimateResponse(
        session_id=session_id,
        estimation=call.text,
        project_metadata=state.project_metadata,
        history_length=len(state.history),
        attachments_processed=processed_names,
        model=call.model,
        provider=call.provider,
        turn_observed=turn_observed,
    )


@router.delete("/{session_id}", status_code=204)
async def delete_session(session_id: str) -> None:
    session_store.reset(session_id)
