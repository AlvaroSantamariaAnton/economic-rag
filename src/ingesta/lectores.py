"""Lectura de documentos conservando su ubicación.

Cada lector devuelve una lista de bloques (número, texto):
- PDF: un bloque por página (numeración del PDF, empezando en 1).
- TXT: un bloque por párrafo (separados por líneas en blanco, empezando en 1).
"""

import logging
import re
from pathlib import Path

from pypdf import PdfReader

# pypdf avisa en cada página de algunos PDF (OMC) de que le falta fontTools para
# ciertas fuentes; el texto extraído es correcto, así que se ocultan esos avisos.
logging.getLogger("pypdf").setLevel(logging.ERROR)

Bloque = tuple[int, str]


def leer_pdf(ruta: Path) -> list[Bloque]:
    lector = PdfReader(ruta)
    return [(numero, pagina.extract_text() or "") for numero, pagina in enumerate(lector.pages, 1)]


def leer_txt(ruta: Path) -> list[Bloque]:
    texto = ruta.read_text(encoding="utf-8-sig")
    parrafos = [p.strip() for p in re.split(r"\n\s*\n", texto)]
    return [(numero, p) for numero, p in enumerate((p for p in parrafos if p), 1)]


LECTORES = {"pdf": leer_pdf, "txt": leer_txt}


def leer(ruta: Path, formato: str) -> list[Bloque]:
    try:
        return LECTORES[formato](ruta)
    except KeyError:
        raise ValueError(f"Formato de documento no soportado: {formato}") from None
