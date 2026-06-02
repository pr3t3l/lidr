"""Endpoint legacy stateless (sesion 04).

Se mantiene para no romper integraciones previas. Para conversaciones
multi-turno y adjuntos usar el router de /sessions.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import settings
from app.services.llm_service import generate_estimation
from app.sessions import ProjectMetadata

router = APIRouter()


class EstimationRequest(BaseModel):
    transcription: str


class EstimationResponse(BaseModel):
    estimation: str
    model: str
    provider: str


@router.post("/estimate", response_model=EstimationResponse)
async def create_estimation(request: EstimationRequest):
    try:
        text = generate_estimation(
            user_message=request.transcription,
            history_messages=[],
            metadata=ProjectMetadata(),
        )
        return EstimationResponse(
            estimation=text,
            model=settings.llm_model,
            provider=settings.llm_provider,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
