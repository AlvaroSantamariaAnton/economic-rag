"""Descarga las series económicas y las registra en el inventario.

Fuentes (decisión tomada en docs/arquitectura.md):
- Banco Mundial, World Development Indicators: un ZIP por indicador con el CSV
  de datos y los metadatos de países (región, grupo de ingresos) e indicador.
- Maddison Project Database 2023: Excel con PIB por habitante y población
  desde antes de 1900.
- FMI, World Economic Outlook: CSV de la API oficial SDMX con todos los países
  y agregados para los indicadores elegidos, y la estructura del conjunto de
  datos (nombres de países, agregados e indicadores). La web del FMI rechaza
  las descargas automatizadas; la API es el canal que el FMI ofrece para ello.
  Ambos se guardan comprimidos con gzip (el CSV ocupa ~90 MB sin comprimir).

Para cada descarga, el script escribe el fichero en data/raw/series/ y añade o
actualiza su fila en data/fuentes.csv (URL, fecha de descarga y sha256).
Las filas de documentos del inventario no se modifican.

Las fuentes publican revisiones: volver a descargar puede dar ficheros
distintos. La columna sha256 identifica la versión exacta usada.

Uso (desde la raíz del repositorio):
    python scripts/descargar_series.py                # todas
    python scripts/descargar_series.py mpd2023        # solo las indicadas
    python scripts/descargar_series.py --comprobar    # compara con el sha256 sin sobrescribir
"""

import argparse
import csv
import datetime as dt
import gzip
import hashlib
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parent.parent
DATA = RAIZ / "data"
INVENTARIO = DATA / "fuentes.csv"
AGENTE = "Mozilla/5.0 (compatible; economic-rag-edu/0.1)"

WB_LICENCIA = ("CC BY 4.0", "https://datacatalog.worldbank.org/public-licenses#cc-by")
WB_URL = "https://api.worldbank.org/v2/en/indicator/{codigo}?downloadformat=csv"
WB_NOTA = (
    "ZIP descargado tal cual: CSV de datos (un país o agregado por fila, un año por columna), "
    "metadatos de países (región y grupo de ingresos) y del indicador."
)

FMI_API = "https://api.imf.org/external/sdmx/2.1"
FMI_INDICADORES = ["NGDP_RPCH", "PCPIPCH", "PCPIEPCH", "LUR", "GGXWDG_NGDP"]
FMI_LICENCIA = (
    "Datos del FMI: reutilización y redistribución permitidas citando la fuente; uso comercial con permiso",
    "https://www.imf.org/en/about/copyright-and-terms",
)


@dataclass(frozen=True)
class Descarga:
    fuente_id: str
    url: str
    fichero: str  # relativo a data/
    formato: str
    titulo: str
    autor_institucion: str
    licencia: str
    url_licencia: str
    cobertura_temporal: str
    temas: str
    notas: str
    cabeceras: tuple[tuple[str, str], ...] = ()
    comprimir: bool = False  # guardar con gzip determinista (sin fecha en la cabecera)
    redistribuible: str = "si"
    idioma: str = "en"
    fecha_publicacion: str = ""


def _wb(codigo: str, nombre: str, temas: str) -> Descarga:
    return Descarga(
        fuente_id="wb_" + codigo.lower().replace(".", "_"),
        url=WB_URL.format(codigo=codigo),
        fichero=f"raw/series/wb_{codigo}.zip",
        formato="csv",
        titulo=f"World Development Indicators: {nombre} ({codigo})",
        autor_institucion="Banco Mundial",
        licencia=WB_LICENCIA[0],
        url_licencia=WB_LICENCIA[1],
        cobertura_temporal="1960-",
        temas=temas,
        notas=WB_NOTA,
    )


DESCARGAS = [
    _wb("NY.GDP.MKTP.KD", "GDP (constant 2015 US$)", "pib;pib_real"),
    _wb("NY.GDP.MKTP.CD", "GDP (current US$)", "pib;pib_nominal"),
    _wb("NY.GDP.MKTP.KD.ZG", "GDP growth (annual %)", "pib;crecimiento"),
    _wb("NY.GDP.PCAP.KD", "GDP per capita (constant 2015 US$)", "pib_por_habitante;pib_real"),
    _wb("NY.GDP.PCAP.CD", "GDP per capita (current US$)", "pib_por_habitante;pib_nominal"),
    _wb("FP.CPI.TOTL.ZG", "Inflation, consumer prices (annual %)", "inflacion"),
    _wb("SL.UEM.TOTL.ZS", "Unemployment, total (% of total labor force) (modeled ILO estimate)", "desempleo"),
    _wb("NE.TRD.GNFS.ZS", "Trade (% of GDP)", "comercio"),
    _wb("SP.POP.TOTL", "Population, total", "poblacion"),
    Descarga(
        fuente_id="mpd2023",
        url="https://dataverse.nl/api/access/datafile/421302",
        fichero="raw/series/mpd2023_web.xlsx",
        formato="xlsx",
        titulo="Maddison Project Database 2023",
        autor_institucion=(
            "Bolt, J. y van Zanden, J. L. (2024), Groningen Growth and Development Centre, "
            "Universidad de Groningen"
        ),
        licencia="CC BY 4.0",
        url_licencia="https://creativecommons.org/licenses/by/4.0/",
        cobertura_temporal="1-2022",
        temas="pib_por_habitante;poblacion;historia_larga",
        notas=(
            "Página de la versión: https://www.rug.nl/ggdc/historicaldevelopment/maddison/releases/"
            "maddison-project-database-2023. PIB por habitante en dólares internacionales de 2011 (PPA). "
            "Cita: Bolt y van Zanden (2024), «Maddison style estimates of the evolution of the world "
            "economy: A new 2023 update», Journal of Economic Surveys."
        ),
        fecha_publicacion="2024",
    ),
    Descarga(
        fuente_id="fmi_weo_2026_10",
        url=f"{FMI_API}/data/IMF.RES,WEO/.{'+'.join(FMI_INDICADORES)}.A",
        fichero="raw/series/fmi_weo_2026_10.csv.gz",
        formato="csv",
        titulo="World Economic Outlook Database, October 2026 (" + ", ".join(FMI_INDICADORES) + ")",
        autor_institucion="Fondo Monetario Internacional",
        licencia=FMI_LICENCIA[0],
        url_licencia=FMI_LICENCIA[1],
        cobertura_temporal="1980-2031",
        temas="crecimiento;inflacion;desempleo;deuda_publica",
        notas=(
            "Descargado de la API SDMX oficial del FMI (formato SDMX-CSV), todos los países y agregados. "
            "Guardado con gzip. Incluye previsiones: la columna LATEST_ACTUAL_ANNUAL_DATA indica el último "
            "año con dato real de cada serie. Cita sugerida: International Monetary Fund, World Economic "
            "Outlook (WEO), https://data.imf.org/en/datasets/IMF.RES:WEO."
        ),
        cabeceras=(("Accept", "application/vnd.sdmx.data+csv;version=1.0.0"),),
        comprimir=True,
        fecha_publicacion="2026-10-13",
    ),
    Descarga(
        fuente_id="fmi_weo_estructura",
        url=f"{FMI_API}/dataflow/IMF.RES/WEO/latest?references=descendants",
        fichero="raw/series/fmi_weo_estructura.xml.gz",
        formato="xml",
        titulo="World Economic Outlook: estructura del conjunto de datos (SDMX)",
        autor_institucion="Fondo Monetario Internacional",
        licencia=FMI_LICENCIA[0],
        url_licencia=FMI_LICENCIA[1],
        cobertura_temporal="",
        temas="metadatos",
        notas=(
            "Listas de códigos SDMX del WEO: nombres de países, agregados e indicadores. "
            "Guardado con gzip. La cabecera del XML (mes:ID y mes:Prepared) cambia en cada petición, "
            "por lo que --comprobar lo marca como distinto aunque el contenido sea el mismo."
        ),
        comprimir=True,
    ),
]


def descargar(d: Descarga) -> bytes:
    peticion = Request(d.url, headers={"User-Agent": AGENTE, **dict(d.cabeceras)})
    with urlopen(peticion, timeout=300) as r:
        contenido = r.read()
    if d.comprimir:
        contenido = gzip.compress(contenido, compresslevel=9, mtime=0)
    return contenido


def leer_inventario() -> tuple[list[str], list[dict]]:
    with INVENTARIO.open(encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f, delimiter=";")
        return list(lector.fieldnames), list(lector)


def escribir_inventario(columnas: list[str], filas: list[dict]) -> None:
    with INVENTARIO.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas, delimiter=";", lineterminator="\n")
        w.writeheader()
        w.writerows(filas)


def fila_inventario(d: Descarga, sha256: str, fecha: str) -> dict:
    return {
        "fuente_id": d.fuente_id, "tipo": "serie", "formato": d.formato, "titulo": d.titulo,
        "autor_institucion": d.autor_institucion, "fecha_publicacion": d.fecha_publicacion,
        "url_origen": d.url, "fecha_descarga": fecha, "fichero": d.fichero, "idioma": d.idioma,
        "licencia": d.licencia, "url_licencia": d.url_licencia, "redistribuible": d.redistribuible,
        "cobertura_temporal": d.cobertura_temporal, "temas": d.temas, "sha256": sha256, "notas": d.notas,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("fuentes", nargs="*", help="fuente_id a descargar (por defecto, todas)")
    parser.add_argument("--comprobar", action="store_true", help="comparar con el inventario sin escribir nada")
    args = parser.parse_args()

    pendientes = [d for d in DESCARGAS if not args.fuentes or d.fuente_id in args.fuentes]
    desconocidas = set(args.fuentes) - {d.fuente_id for d in DESCARGAS}
    if desconocidas:
        parser.error(f"fuentes desconocidas: {', '.join(sorted(desconocidas))}")

    columnas, filas = leer_inventario()
    por_id = {f["fuente_id"]: f for f in filas}
    fecha = dt.date.today().isoformat()

    for d in pendientes:
        contenido = descargar(d)
        sha = hashlib.sha256(contenido).hexdigest()
        tamano = f"{len(contenido) / 1e6:.1f} MB"
        if args.comprobar:
            previo = por_id.get(d.fuente_id, {}).get("sha256")
            estado = "idéntico" if previo == sha else ("no registrado" if previo is None else "DISTINTO")
            print(f"{d.fuente_id:<28} {tamano:>9}  {estado}")
            continue
        ruta = DATA / d.fichero
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)
        nueva = fila_inventario(d, sha, fecha)
        if d.fuente_id in por_id:
            por_id[d.fuente_id].update(nueva)
        else:
            filas.append(nueva)
            por_id[d.fuente_id] = nueva
        print(f"{d.fuente_id:<28} {tamano:>9}  -> data/{d.fichero}")

    if not args.comprobar:
        escribir_inventario(columnas, filas)
        print(f"Inventario actualizado: {INVENTARIO.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
