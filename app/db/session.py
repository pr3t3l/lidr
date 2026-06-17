"""Engine async y fabrica de sesiones de SQLAlchemy.

El engine se crea a nivel de modulo (un unico pool por proceso). asyncpg conecta
de forma perezosa, asi que importar este modulo no abre conexiones; el pool se
materializa la primera vez que se usa una sesion dentro de un event loop.

`get_session` es la dependencia FastAPI: cede una sesion y la cierra al final
del request. No hace commit por su cuenta — cada endpoint decide cuando hacer
commit, de modo que la ingesta completa (documento + chunks) cabe en una sola
transaccion y un fallo a mitad deja la BD intacta.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import settings

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
