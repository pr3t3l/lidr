"""Generador de PDFs sinteticos de tamanos calibrados para el stress test.

No comiteamos los PDFs: este script los regenera de forma deterministica.
Tamanos objetivo (en KB del fichero resultante):

    5, 20, 50, 100

Cada PDF contiene paginas de Lorem Ipsum repetido. La cantidad de paginas
se ajusta empiricamente hasta acercarse al tamano objetivo. Como el PDF
incluye overhead fijo, los tamanos son aproximados (+/- 20%).
"""
from __future__ import annotations

import argparse
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

LOREM = (
    "Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed do eiusmod "
    "tempor incididunt ut labore et dolore magna aliqua. Ut enim ad minim "
    "veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea "
    "commodo consequat. Duis aute irure dolor in reprehenderit in voluptate "
    "velit esse cillum dolore eu fugiat nulla pariatur. Excepteur sint occaecat "
    "cupidatat non proident, sunt in culpa qui officia deserunt mollit anim id "
    "est laborum. "
)

# Marcador unico por tamano para que MemoryDriftMetric/recall pueda
# localizar el contenido del adjunto en la respuesta del LLM.
MARKER_TEMPLATE = "ATTACHMENT-MARKER-{kb}KB-NIMBUS-{kb}"


def _write_pdf(path: Path, target_kb: int, pages: int) -> int:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    marker = MARKER_TEMPLATE.format(kb=target_kb)
    for page in range(pages):
        c.setFont("Helvetica", 10)
        y = 750
        # Marcador en la primera linea para que cualquier extractor lo
        # encuentre tanto al principio como por busqueda de subcadena.
        if page == 0:
            c.drawString(72, y, marker)
            y -= 14
        # Rellenar la pagina con lorem hasta ~50 lineas.
        text = (LOREM * 8).split(". ")
        for line in text[:50]:
            if y < 72:
                break
            c.drawString(72, y, line[:90])
            y -= 14
        c.showPage()
    c.save()
    return path.stat().st_size


# Calibrado empiricamente con reportlab/Helvetica 10pt sobre LETTER.
SIZE_TO_PAGES = {
    5: 5,
    20: 22,
    50: 56,
    100: 112,
}


def build_all(output_dir: Path) -> dict[int, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    produced: dict[int, Path] = {}
    for kb, pages in SIZE_TO_PAGES.items():
        path = output_dir / f"attach_{kb}kb.pdf"
        size = _write_pdf(path, kb, pages)
        produced[kb] = path
        print(f"[build_pdfs] {path.name}: target={kb}KB actual={size/1024:.1f}KB pages={pages}")
    return produced


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "pdfs",
    )
    args = parser.parse_args()
    build_all(args.output_dir)


if __name__ == "__main__":
    main()
