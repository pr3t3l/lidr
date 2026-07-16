"""Configuracion de la app.

`load_dotenv(override=True)` se invoca al importar este modulo: en algunos
entornos (notablemente Windows) `ANTHROPIC_API_KEY=''` esta presente en
la sesion del shell heredada, y pydantic-settings da prioridad al env
sobre el `.env`. Forzar override garantiza que el valor del fichero gana.
"""
from __future__ import annotations

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv(override=True)


class Settings(BaseSettings):
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    llm_provider: str = "anthropic"
    llm_model: str = "claude-haiku-4-5"
    embeddings_model: str = "text-embedding-3-small"
    # Sesion 11: modelo OpenAI del generador estructurado de estimaciones
    # (Responses API, structured outputs) y juez por defecto de RAGAS.
    generation_model: str = "gpt-4o-mini"
    # Sesion 12: modelo del agente (Responses API, reasoning). gpt-5 para la
    # ejecucion real; gpt-5-mini para depurar la mecanica del bucle (mas barato).
    agent_model: str = "gpt-5"

    # Sesion 08. En docker-compose el host es `postgres` (nombre del servicio);
    # el default apunta a localhost para ejecutar la app/scripts con `uv run`
    # contra el Postgres dockerizado expuesto en el 5432.
    database_url: str = (
        "postgresql+asyncpg://estimator:estimator@localhost:5432/estimator"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
