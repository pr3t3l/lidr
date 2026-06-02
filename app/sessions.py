"""Estado de sesion conversacional en memoria del proceso.

Volatilidad aceptada: en esta fase del programa la memoria vive en un dict
del proceso de FastAPI. Si el servicio reinicia, las sesiones se pierden.
Se asume aceptable porque el objetivo del ejercicio es separar conceptual-
mente historial vs memoria (project_metadata), no construir persistencia.
La persistencia entra en sesiones posteriores.
"""
from __future__ import annotations

import uuid
from threading import RLock
from typing import Literal

from pydantic import BaseModel, Field

Role = Literal["user", "assistant"]

DEFAULT_MAX_TURNS = 6


class Message(BaseModel):
    role: Role
    content: str


class ProjectMetadata(BaseModel):
    """Hechos conocidos del proyecto en curso.

    Vive aparte del historial: se inyecta en el system prompt en cada turno
    y se actualiza tras cada respuesta del LLM mediante un extractor.
    """

    project_name: str | None = None
    assumed_team_size: int | None = None
    mentioned_technologies: list[str] = Field(default_factory=list)
    agreed_scope: str | None = None

    def merge(self, other: "ProjectMetadata") -> "ProjectMetadata":
        """Fusiona campos no-vacios de `other` sobre self.

        Las tecnologias se acumulan sin duplicados preservando orden.
        """
        techs = list(self.mentioned_technologies)
        for tech in other.mentioned_technologies:
            if tech and tech not in techs:
                techs.append(tech)
        return ProjectMetadata(
            project_name=other.project_name or self.project_name,
            assumed_team_size=other.assumed_team_size or self.assumed_team_size,
            mentioned_technologies=techs,
            agreed_scope=other.agreed_scope or self.agreed_scope,
        )

    def is_empty(self) -> bool:
        return (
            self.project_name is None
            and self.assumed_team_size is None
            and not self.mentioned_technologies
            and self.agreed_scope is None
        )


class ConversationHistory:
    """Historial conversacional con ventana deslizante.

    Un "turno" = un par user+assistant. Cuando el numero de turnos supera
    `max_turns`, se descartan los pares mas antiguos. El system prompt NO
    se almacena aqui: se regenera en cada llamada a `to_messages()` a
    partir del `ProjectMetadata` actual de la sesion.
    """

    def __init__(self, max_turns: int = DEFAULT_MAX_TURNS) -> None:
        self.max_turns = max_turns
        self._messages: list[Message] = []

    def append(self, role: Role, content: str) -> None:
        self._messages.append(Message(role=role, content=content))
        self._truncate()

    def _truncate(self) -> None:
        # Conserva los ultimos `max_turns` pares user+assistant. Si por algun
        # motivo el ultimo turno esta incompleto (solo user), tambien se
        # mantiene para no perder el mensaje en vuelo.
        max_messages = self.max_turns * 2
        if len(self._messages) > max_messages:
            overflow = len(self._messages) - max_messages
            # Recorta de a pares para no romper la alternancia user/assistant.
            if overflow % 2 == 1:
                overflow += 1
            self._messages = self._messages[overflow:]

    def to_messages(self) -> list[dict]:
        """Devuelve la lista para la API del LLM (sin el system prompt)."""
        return [m.model_dump() for m in self._messages]

    def __len__(self) -> int:
        return len(self._messages)


class Session(BaseModel):
    session_id: str
    history: list[Message] = Field(default_factory=list)
    project_metadata: ProjectMetadata = Field(default_factory=ProjectMetadata)

    # Pydantic no serializa ConversationHistory directamente; en runtime
    # usamos `_history` y exponemos snapshots a traves del campo `history`.
    class Config:
        arbitrary_types_allowed = True


class _SessionState:
    """Wrapper interno que asocia ConversationHistory y ProjectMetadata."""

    def __init__(self, session_id: str, max_turns: int = DEFAULT_MAX_TURNS) -> None:
        self.session_id = session_id
        self.history = ConversationHistory(max_turns=max_turns)
        self.project_metadata = ProjectMetadata()
        # Observabilidad: contador y ultimo turn_observed (para el stress test
        # leer el ultimo evento sin necesidad de parsear logs).
        self.turn_index = 0
        self.last_turn_observation: dict | None = None

    def snapshot(self) -> Session:
        return Session(
            session_id=self.session_id,
            history=[Message(**m) for m in self.history.to_messages()],
            project_metadata=self.project_metadata,
        )

    # Stubs minimos para campos que el enunciado del stress test asume
    # pero que esta baseline (post-sesion 5 minimalista) aun no calcula.
    # El reporte explica honestamente que estos valores son fijos.
    @property
    def anchors_count(self) -> int:
        return 0

    @property
    def summary_chars(self) -> int:
        return 0

    @property
    def last_resolved_tier(self) -> str:
        return "default"

    @property
    def last_tier_rule(self) -> str:
        return "n/a"


class SessionStore:
    """Diccionario thread-safe de sesiones, en memoria del proceso."""

    def __init__(self, max_turns: int = DEFAULT_MAX_TURNS) -> None:
        self._lock = RLock()
        self._sessions: dict[str, _SessionState] = {}
        self._max_turns = max_turns

    def create(self) -> str:
        session_id = str(uuid.uuid4())
        with self._lock:
            self._sessions[session_id] = _SessionState(
                session_id, max_turns=self._max_turns
            )
        return session_id

    def get(self, session_id: str) -> _SessionState | None:
        with self._lock:
            return self._sessions.get(session_id)

    def require(self, session_id: str) -> _SessionState:
        state = self.get(session_id)
        if state is None:
            raise KeyError(session_id)
        return state

    def reset(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)


session_store = SessionStore()
