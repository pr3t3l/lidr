"""Extraccion local de texto de adjuntos (camino B del ejercicio).

Soporta PDF (pypdf) y Word (python-docx). El texto extraido se concatena
al transcript con un separador claro:

    --- attachment: filename.ext ---
    <texto extraido>
    --- end attachment ---

Eleccion del camino B: independencia del proveedor, control sobre el
preprocesado y preparacion del terreno para chunking/RAG en sesiones
posteriores. Trade-off: perdemos fidelidad de layout (tablas, imagenes,
diagramas) que un modelo multimodal si podria interpretar.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

from docx import Document
from pypdf import PdfReader

SUPPORTED_PDF = {".pdf"}
SUPPORTED_DOCX = {".docx"}


class UnsupportedAttachmentError(ValueError):
    pass


@dataclass
class ExtractedAttachment:
    filename: str
    text: str
    char_count: int


def _extract_pdf(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            # Una pagina ilegible no debe tirar todo el adjunto.
            parts.append("")
    return "\n".join(p.strip() for p in parts if p and p.strip())


def _extract_docx(data: bytes) -> str:
    document = Document(io.BytesIO(data))
    paragraphs = [p.text for p in document.paragraphs if p.text and p.text.strip()]
    # Incluimos texto de celdas de tabla.
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                text = cell.text.strip()
                if text:
                    paragraphs.append(text)
    return "\n".join(paragraphs)


def extract(filename: str, data: bytes) -> ExtractedAttachment:
    lower = filename.lower()
    if any(lower.endswith(ext) for ext in SUPPORTED_PDF):
        text = _extract_pdf(data)
    elif any(lower.endswith(ext) for ext in SUPPORTED_DOCX):
        text = _extract_docx(data)
    else:
        raise UnsupportedAttachmentError(
            f"Formato no soportado: {filename}. Soportados: .pdf, .docx"
        )
    return ExtractedAttachment(filename=filename, text=text, char_count=len(text))


def render_for_prompt(extracted: list[ExtractedAttachment]) -> str:
    if not extracted:
        return ""
    blocks = []
    for att in extracted:
        blocks.append(
            f"--- attachment: {att.filename} ---\n{att.text}\n--- end attachment ---"
        )
    return "\n\n".join(blocks)
