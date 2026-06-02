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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
