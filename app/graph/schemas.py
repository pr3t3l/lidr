"""Structured outputs for the LLM-backed graph nodes (Responses API parse)."""
from __future__ import annotations

from pydantic import BaseModel, Field


class RequirementsOut(BaseModel):
    requirements: list[str] = Field(
        description="Atomic functional requirements extracted from the transcript, "
        "one clear capability per string."
    )


class ComponentOut(BaseModel):
    name: str = Field(description="Short component name, e.g. 'payments backend'.")
    category: str = Field(
        description="One of: backend, frontend, mobile, integration, data, payments, "
        "infrastructure, other."
    )


class ComponentsOut(BaseModel):
    components: list[ComponentOut] = Field(
        description="Requirements grouped into distinct, estimable components."
    )
