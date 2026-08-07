"""Service-to-service authentication for private AI endpoints."""
from __future__ import annotations

import secrets

from fastapi import Header, HTTPException, status

from app.config import settings


def verify_service_token(
    x_service_token: str | None = Header(None, alias="X-Service-Token"),
) -> None:
    """Allow only callers that know the shared internal service token."""
    if not x_service_token or not secrets.compare_digest(
        x_service_token, settings.ai_service_token
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid service token",
        )
