"""Declarative base compartida por los modelos ORM.

Vive en su propio modulo para que Alembic (`alembic/env.py`) pueda importar
`Base.metadata` sin arrastrar la app FastAPI entera, y para evitar imports
circulares entre los modelos y la fabrica de sesiones.
"""
from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
