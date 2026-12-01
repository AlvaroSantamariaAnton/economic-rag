"""Descarga páginas web del inventario y guarda su texto principal como TXT.

Algunas fuentes (Office of the Historian, discursos de la Reserva Federal,
American Presidency Project) se publican como páginas HTML. Este script
reproduce cómo se obtuvieron sus ficheros TXT en data/raw/documentos/:

1. Lee data/fuentes.csv y selecciona las fuentes con formato «txt».
2. Descarga la página de su url_origen.
3. Recorta el contenido principal según el sitio (sin menús ni pie).
4. Elimina las etiquetas HTML y escribe el texto en la ruta de «fichero».

Las páginas pueden cambiar con el tiempo: la columna sha256 del inventario
identifica la versión exacta descargada en fecha_descarga.

Uso (desde la raíz del repositorio):
    python scripts/extraer_txt.py                 # todas las fuentes txt
    python scripts/extraer_txt.py oh_bretton_woods   # solo las indicadas
    python scripts/extraer_txt.py --comprobar     # compara con el sha256 sin sobrescribir
"""

import argparse
import csv
import hashlib
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parent.parent
INVENTARIO = RAIZ / "data" / "fuentes.csv"
AGENTE = "Mozilla/5.0 (compatible; economic-rag-edu/0.1)"

ETIQUETAS_BLOQUE = {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "li", "tr", "blockquote", "table"}
ETIQUETAS_IGNORADAS = {"script", "style", "noscript", "nav", "header", "footer", "form", "button", "aside"}

# Expresiones que delimitan el contenido principal: (inicio, fin).
RECORTES = {
    "history.state.gov": (r'<div class="tei-div', r'<div id="content-container"|<aside|<footer|class="hsg-footer'),
    "fed_antiguo": (r'Remarks by|<FONT SIZE="\+2"', r"Return to top|<!-- footer|Home \| News and events"),
    "fed_nuevo": (r'<div id="article"', r'<div class="row footer|<footer'),
    "www.presidency.ucsb.edu": (r'<div class="field-docs-content"', r'<div class="field-docs-footnote"|<div class="field-docs-location"'),
}


class _Texto(HTMLParser):
    """Convierte HTML en texto conservando los saltos entre bloques."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self.ignorando = 0

    def handle_starttag(self, tag, attrs):
        if tag in ETIQUETAS_IGNORADAS:
            self.ignorando += 1
        if tag in ETIQUETAS_BLOQUE:
            self.partes.append("\n")

    def handle_endtag(self, tag):
        if tag in ETIQUETAS_IGNORADAS and self.ignorando:
            self.ignorando -= 1
        if tag in ETIQUETAS_BLOQUE:
            self.partes.append("\n")

    def handle_data(self, data):
        if not self.ignorando:
            self.partes.append(data)


def html_a_texto(fragmento: str) -> str:
    parser = _Texto()
    parser.feed(fragmento)
    texto = "".join(parser.partes).replace("\xa0", " ")
    lineas = [re.sub(r"[ \t]+", " ", linea).strip() for linea in texto.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()


def regla_de_recorte(url: str) -> tuple[str, str]:
    dominio = urlparse(url).netloc.lower()
    if dominio.endswith("federalreserve.gov"):
        return RECORTES["fed_antiguo" if "/boarddocs/" in url.lower() else "fed_nuevo"]
    if dominio in RECORTES:
        return RECORTES[dominio]
    raise ValueError(f"No hay regla de recorte para {dominio}")


def recortar(html: str, inicio: str, fin: str) -> str:
    m = re.search(inicio, html, re.S | re.I)
    if not m:
        raise ValueError(f"No se encontró el inicio del contenido ({inicio!r})")
    resto = html[m.start():]
    f = re.search(fin, resto, re.S | re.I)
    return resto[: f.start()] if f else resto


def descargar(url: str) -> str:
    with urlopen(Request(url, headers={"User-Agent": AGENTE}), timeout=60) as respuesta:
        return respuesta.read().decode("utf-8", errors="replace")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ids", nargs="*", help="fuente_id a procesar (por defecto, todas las de formato txt)")
    parser.add_argument("--comprobar", action="store_true", help="no escribe; compara con el sha256 del inventario")
    args = parser.parse_args()

    with INVENTARIO.open(encoding="utf-8-sig", newline="") as f:
        fuentes = [fila for fila in csv.DictReader(f, delimiter=";") if fila["formato"] == "txt"]
    if args.ids:
        fuentes = [fila for fila in fuentes if fila["fuente_id"] in set(args.ids)]

    for fila in fuentes:
        texto = html_a_texto(recortar(descargar(fila["url_origen"]), *regla_de_recorte(fila["url_origen"])))
        contenido = (texto + "\n").encode("utf-8")
        huella = hashlib.sha256(contenido).hexdigest()
        if args.comprobar:
            estado = "igual" if huella == fila["sha256"] else "DISTINTO (la página ha cambiado)"
            print(f"{fila['fuente_id']}: {estado}")
            continue
        (RAIZ / "data" / fila["fichero"]).write_bytes(contenido)
        print(f"{fila['fuente_id']}: {len(texto.split())} palabras · sha256 {huella[:12]}…")


if __name__ == "__main__":
    main()
