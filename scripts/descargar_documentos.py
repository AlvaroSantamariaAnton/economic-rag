"""Descarga los documentos del inventario (data/fuentes.csv) a data/raw/documentos/.

Los documentos no se suben al repositorio: este script los obtiene de su
url_origen y comprueba que son exactamente los registrados (sha256).

Cómo se obtiene cada documento, según su formato y origen:
- PDF: se descarga el fichero tal cual.
- Wikipedia: se descarga una revisión fija del artículo (oldid) con la API de
  MediaWiki y se guarda su texto, sin referencias, tablas de navegación ni
  secciones finales (Referencias, Véase también…). Como la revisión es fija,
  el texto es siempre el mismo aunque el artículo se edite después.
- Otras páginas web: se descarga el HTML, se recorta el contenido principal
  con una regla por sitio (sin menús ni pie) y se guarda como texto.

Para añadir un documento basta con añadir su fila al inventario con
fecha_descarga y sha256 vacíos: el script lo descarga y completa esas dos
columnas. En Wikipedia, además, fija la revisión en url_origen.

Las páginas web pueden cambiar con el tiempo; si lo descargado no coincide con
el sha256 registrado, se avisa y no se guarda, salvo con --actualizar.

Uso (desde la raíz del repositorio):
    python scripts/descargar_documentos.py                    # descarga lo que falte
    python scripts/descargar_documentos.py oh_bretton_woods   # solo las indicadas
    python scripts/descargar_documentos.py --comprobar        # compara con el sha256 sin escribir
    python scripts/descargar_documentos.py --actualizar       # acepta las versiones nuevas
"""

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse
from urllib.error import HTTPError
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parent.parent
DATA = RAIZ / "data"
INVENTARIO = DATA / "fuentes.csv"
AGENTE = "Mozilla/5.0 (compatible; economic-rag-edu/0.1)"
PAUSA = 1.0  # segundos entre peticiones, por cortesía con los servidores

# ----------------------------------------------------------------- HTML → texto

ETIQUETAS_BLOQUE = {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "li", "tr", "blockquote", "table", "dd", "dt"}
ETIQUETAS_IGNORADAS = {"script", "style", "noscript", "nav", "header", "footer", "form", "button", "aside"}

# Elementos de Wikipedia que no son contenido: llamadas a notas, cajas de
# información y navegación, avisos de mantenimiento, imágenes y sus pies.
CLASES_IGNORADAS_WIKI = {
    "reference", "mw-editsection", "infobox", "navbox", "navbox-styles", "sidebar", "metadata", "ambox",
    "mw-references-wrap", "reflist", "references", "noprint", "thumb", "mw-empty-elt", "hatnote",
    "toc", "mw-jump-link", "printfooter", "catlinks", "sistersitebox", "side-box", "box-Referencias",
}
ETIQUETAS_IGNORADAS_WIKI = {"figure", "sup"}

# Secciones finales de Wikipedia que se descartan (desde ese título hasta el final).
SECCIONES_FINALES = {
    "referencias", "notas", "notas y referencias", "véase también", "bibliografía", "enlaces externos",
    "fuentes", "lecturas adicionales", "references", "notes", "see also", "further reading",
    "external links", "bibliography", "sources", "citations", "works cited",
}

# Frases de Wikipedia generadas por plantillas con el dato del día (tipos de
# cambio actuales): cambian en cada descarga aunque la revisión sea fija y,
# además, presentarían como actual un dato del día de la descarga.
FRASES_DINAMICAS_WIKI = [
    r" ?A fecha de \d{1,2} de \w+ de \d{4}, el euro cotiza a [\d.,]+ dólares\.",
]

# Expresiones que delimitan el contenido principal de cada sitio: (inicio, fin).
RECORTES = {
    "history.state.gov": (r'<div class="tei-div', r'<div id="content-container"|<aside|<footer|class="hsg-footer'),
    "fed_antiguo": (r'Remarks by|<FONT SIZE="\+2"', r"Return to top|<!-- footer|Home \| News and events"),
    "fed_nuevo": (r'<div id="article"', r'<div class="row footer|<footer'),
    "www.presidency.ucsb.edu": (r'<div class="field-docs-content"', r'<div class="field-docs-footnote"|<div class="field-docs-location"'),
    "www.federalreservehistory.org": (r'<div id="essayContent"', r'bibliography-component|related-box|<div id="footer"'),
    # Sin el cuestionario de opinión («¿Te ha gustado esta página?») que sigue al contenido.
    "www.ecb.europa.eu": (r"<main", r'<div class="address-box|<div id="feedback"|<footer'),
    # Se corta antes de «Enlaces relacionados»: la fecha de actualización que sigue cambia
    # con cada revisión de la página y alteraría la huella sha256.
    "european-union.europa.eu": (r"<main", r"Enlaces relacionados|<footer"),
    # El artículo termina antes de las tarjetas de la serie y de artículos relacionados.
    "www.nippon.com": (r"<article", r'<section class="m-section"'),
    # Entrada de la Concise Encyclopedia of Economics: sin la nota del autor, la bibliografía
    # ni las notas al pie.
    "www.econlib.org": (r'<div class="post-content">', r'<div class="base" id="abouttheauthor"'),
}


class _Texto(HTMLParser):
    """Convierte HTML en texto conservando los saltos entre bloques.

    Con wiki=True además descarta los elementos de Wikipedia que no son
    contenido y marca los títulos de sección como «## Título».
    """

    def __init__(self, wiki: bool = False):
        super().__init__(convert_charrefs=True)
        self.wiki = wiki
        self.partes: list[str] = []
        self.ignorando = 0
        self.raiz_ignorada: list[str] = []  # pila de etiquetas que abrieron un bloque ignorado
        self.profundidad: list[int] = []

    def _ignorar(self, tag: str, attrs) -> bool:
        if tag in ETIQUETAS_IGNORADAS:
            return True
        if not self.wiki:
            return False
        if tag in ETIQUETAS_IGNORADAS_WIKI:
            return True
        clases = set((dict(attrs).get("class") or "").split())
        return bool(clases & CLASES_IGNORADAS_WIKI) or tag == "table" and "wikitable" not in clases

    def handle_starttag(self, tag, attrs):
        if self.raiz_ignorada:
            if tag == self.raiz_ignorada[-1]:
                self.profundidad[-1] += 1
            return
        if self._ignorar(tag, attrs) and tag not in {"br", "img", "hr", "link", "meta"}:
            self.raiz_ignorada.append(tag)
            self.profundidad.append(1)
            return
        if tag in ETIQUETAS_BLOQUE:
            self.partes.append("\n")
        if self.wiki and tag in {"h2", "h3", "h4"}:
            self.partes.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        if self.raiz_ignorada:
            if tag == self.raiz_ignorada[-1]:
                self.profundidad[-1] -= 1
                if self.profundidad[-1] == 0:
                    self.raiz_ignorada.pop()
                    self.profundidad.pop()
            return
        if tag in ETIQUETAS_BLOQUE:
            self.partes.append("\n")

    def handle_data(self, data):
        if not self.raiz_ignorada:
            self.partes.append(data)


def html_a_texto(fragmento: str, wiki: bool = False) -> str:
    parser = _Texto(wiki)
    parser.feed(fragmento)
    # ​: espacio de anchura cero que Wikipedia deja junto a las notas eliminadas.
    texto = "".join(parser.partes).replace("\xa0", " ").replace("​", "")
    lineas = [re.sub(r"[ \t]+", " ", linea).strip() for linea in texto.split("\n")]
    lineas = [linea for linea in lineas if not re.fullmatch(r"#+", linea)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()


def quitar_secciones_finales(texto: str) -> str:
    """Corta el texto en el primer título de sección final (Referencias, Véase también…)."""
    lineas = texto.split("\n")
    for i, linea in enumerate(lineas):
        if linea.startswith("## ") and linea[3:].strip().lower() in SECCIONES_FINALES:
            return "\n".join(lineas[:i]).strip()
    return texto


# ----------------------------------------------------------------- descargas

def descargar(url: str, intentos: int = 5) -> bytes:
    """Descarga una URL. Si el servidor pide esperar (429/503), espera lo que indica y reintenta."""
    for intento in range(intentos):
        try:
            # Algunos servidores (el FMI) rechazan con 403 las peticiones sin cabecera Accept.
            cabeceras = {"User-Agent": AGENTE, "Accept": "*/*"}
            with urlopen(Request(url, headers=cabeceras), timeout=90) as respuesta:
                return respuesta.read()
        except HTTPError as error:
            if error.code not in (429, 503) or intento == intentos - 1:
                raise
            espera = error.headers.get("Retry-After", "")
            time.sleep(int(espera) if espera.isdigit() else 10 * 2 ** intento)
    raise AssertionError("inalcanzable")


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


def pagina_web(url: str) -> bytes:
    html = descargar(url).decode("utf-8", errors="replace")
    texto = html_a_texto(recortar(html, *regla_de_recorte(url)))
    return (texto + "\n").encode("utf-8")


def es_wikipedia(url: str) -> bool:
    return urlparse(url).netloc.lower().endswith(".wikipedia.org")


def _api_wikipedia(idioma: str, parametros: dict) -> dict:
    url = f"https://{idioma}.wikipedia.org/w/api.php?" + urlencode({**parametros, "format": "json", "formatversion": 2})
    datos = json.loads(descargar(url))
    if "error" in datos:
        raise ValueError(f"API de Wikipedia: {datos['error'].get('info', datos['error'])}")
    return datos


def wikipedia(url: str) -> tuple[bytes, str]:
    """Texto de una revisión fija del artículo. Devuelve (contenido, url con la revisión fijada)."""
    partes = urlparse(url)
    idioma = partes.netloc.split(".")[0]
    consulta = parse_qs(partes.query)
    if "oldid" in consulta:
        oldid = int(consulta["oldid"][0])
        titulo = consulta.get("title", [""])[0]
    else:
        # Primera descarga: se fija la revisión actual del artículo.
        titulo = unquote(partes.path.removeprefix("/wiki/")).replace("_", " ")
        pagina = _api_wikipedia(idioma, {"action": "query", "prop": "revisions", "rvprop": "ids",
                                         "titles": titulo, "redirects": 1})["query"]["pages"][0]
        if pagina.get("missing"):
            raise ValueError(f"No existe el artículo «{titulo}» en {idioma}.wikipedia.org")
        titulo, oldid = pagina["title"], pagina["revisions"][0]["revid"]
    html = _api_wikipedia(idioma, {"action": "parse", "oldid": oldid, "prop": "text",
                                   "disableeditsection": 1, "disabletoc": 1})["parse"]["text"]
    texto = quitar_secciones_finales(html_a_texto(html, wiki=True))
    for frase in FRASES_DINAMICAS_WIKI:
        texto = re.sub(frase, "", texto)
    fija = f"https://{idioma}.wikipedia.org/w/index.php?title={quote(titulo.replace(' ', '_'))}&oldid={oldid}"
    return (texto + "\n").encode("utf-8"), fija


def obtener(fila: dict) -> tuple[bytes, str]:
    """Contenido del documento y su url_origen definitiva."""
    url = fila["url_origen"]
    if fila["formato"] == "pdf":
        contenido = descargar(url)
        if not contenido.startswith(b"%PDF"):
            raise ValueError("la respuesta no es un PDF")
        return contenido, url
    if es_wikipedia(url):
        return wikipedia(url)
    return pagina_web(url), url


# ----------------------------------------------------------------- inventario

def leer_inventario() -> tuple[list[str], list[dict]]:
    with INVENTARIO.open(encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f, delimiter=";")
        return list(lector.fieldnames), list(lector)


def escribir_inventario(columnas: list[str], filas: list[dict]) -> None:
    with INVENTARIO.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas, delimiter=";", lineterminator="\n")
        w.writeheader()
        w.writerows(filas)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ids", nargs="*", help="fuente_id a procesar (por defecto, todos los documentos)")
    parser.add_argument("--comprobar", action="store_true",
                        help="descarga y compara con el sha256 del inventario sin escribir nada")
    parser.add_argument("--actualizar", action="store_true",
                        help="si un original ha cambiado, guarda la versión nueva y actualiza el inventario")
    args = parser.parse_args()

    columnas, filas = leer_inventario()
    documentos = [f for f in filas if f["tipo"] == "documento" and (not args.ids or f["fuente_id"] in args.ids)]
    desconocidos = set(args.ids) - {f["fuente_id"] for f in documentos}
    if desconocidos:
        parser.error(f"documentos desconocidos: {', '.join(sorted(desconocidos))}")

    hoy = date.today().isoformat()
    resumen = {"ya estaba": 0, "descargado": 0, "nuevo": 0, "igual": 0, "cambiado": 0, "error": 0}
    inventario_cambiado = False
    for fila in documentos:
        ruta = DATA / fila["fichero"]
        registrado = fila["sha256"]
        if not (args.comprobar or args.actualizar) and registrado and ruta.is_file() \
                and hashlib.sha256(ruta.read_bytes()).hexdigest() == registrado:
            resumen["ya estaba"] += 1
            continue
        try:
            contenido, url = obtener(fila)
        except Exception as error:  # una fuente caída no detiene las demás
            print(f"ERROR   {fila['fuente_id']}: {error}")
            resumen["error"] += 1
            time.sleep(PAUSA)
            continue
        time.sleep(PAUSA)
        huella = hashlib.sha256(contenido).hexdigest()

        if args.comprobar:
            estado = "igual" if huella == registrado else "cambiado"
            resumen[estado] += 1
            print(f"{estado.upper():<8}{fila['fuente_id']}")
            continue

        if registrado and huella != registrado:
            resumen["cambiado"] += 1
            if not args.actualizar:
                print(f"CAMBIADO {fila['fuente_id']}: el original ya no coincide con la versión registrada "
                      f"({fila['fecha_descarga']}). No se guarda; usa --actualizar para aceptar la nueva.")
                continue
            print(f"ACTUALIZADO {fila['fuente_id']}: se registra la versión de hoy.")
            fila.update(sha256=huella, fecha_descarga=hoy, url_origen=url)
            inventario_cambiado = True
        elif registrado:
            resumen["descargado"] += 1
        else:
            fila.update(sha256=huella, fecha_descarga=hoy, url_origen=url)
            inventario_cambiado = True
            resumen["nuevo"] += 1
            print(f"NUEVO   {fila['fuente_id']}: {len(contenido) // 1024} KB")
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)

    if inventario_cambiado:
        escribir_inventario(columnas, filas)
    print("\n" + " · ".join(f"{k}: {v}" for k, v in resumen.items() if v))
    if resumen["error"]:
        print("Los documentos con error no estarán disponibles; la ingesta los señalará y seguirá con el resto.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
