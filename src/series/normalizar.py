"""Lectura de cada fuente de series y normalización a formato largo.

Cada función devuelve un Lote con:
- observaciones: una fila por dato (indicador, ámbito, año, valor), con la
  marca de estimación y la ubicación exacta del dato en el fichero original.
- ambitos: países y agregados que aparecen en la fuente.
- composicion: qué países forman cada agregado, cuando la fuente lo publica.

Criterios comunes:
- Los valores ausentes no se guardan (nunca se convierten en 0).
- Los valores se guardan tal cual vienen: sin cambiar unidades ni redondear.
- Los países se identifican con su código ISO de tres letras, común a las
  tres fuentes. Los agregados llevan el prefijo de su fuente («bm:EMU»,
  «fmi:G163», «mpd:western_europe») porque cada fuente define los suyos.
"""

import gzip
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field

import pandas as pd

from src.inventario import Fuente
from src.series.catalogo import indicadores_de

COLUMNAS_OBS = ["indicador_id", "ambito_id", "anio", "valor", "es_estimacion", "fuente_id", "ubicacion"]


@dataclass
class Lote:
    observaciones: pd.DataFrame
    ambitos: dict[str, dict] = field(default_factory=dict)   # ambito_id -> {nombre, tipo, fuente, descripcion}
    composicion: set[tuple[str, str]] = field(default_factory=set)  # (agregado_id, pais_id)
    avisos: list[str] = field(default_factory=list)


def _ambito(nombre: str, tipo: str, fuente: str = "", descripcion: str = "") -> dict:
    return {"nombre": nombre, "tipo": tipo, "fuente": fuente, "descripcion": descripcion}


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", texto.lower()).strip("_")


# --------------------------------------------------------------------------- Banco Mundial

def _leer_zip_bm(fuente: Fuente) -> tuple[str, pd.DataFrame, pd.DataFrame]:
    """Devuelve (nombre del CSV de datos, datos, metadatos de países)."""
    with zipfile.ZipFile(fuente.ruta) as z:
        nombre = next(n for n in z.namelist() if n.startswith("API_"))
        texto = z.read(nombre).decode("utf-8-sig")
        meta_nombre = next(n for n in z.namelist() if n.startswith("Metadata_Country"))
        meta = pd.read_csv(z.open(meta_nombre), encoding="utf-8-sig", dtype=str, keep_default_na=False)
    # El CSV empieza con unas líneas de cabecera («Data Source», «Last Updated Date»).
    lineas = texto.splitlines()
    inicio = next(i for i, linea in enumerate(lineas) if linea.startswith('"Country Name"'))
    datos = pd.read_csv(io.StringIO(texto), skiprows=inicio)
    return nombre, datos, meta


def banco_mundial(fuentes: dict[str, Fuente]) -> Lote:
    partes, ambitos, composicion, avisos = [], {}, set(), []
    meta = None
    for ind in indicadores_de("bm"):
        fuente = next(f for f in fuentes.values() if f.fichero == f"raw/series/wb_{ind.codigo_origen}.zip")
        nombre_csv, datos, meta = _leer_zip_bm(fuente)
        anios = [c for c in datos.columns if c.isdigit()]
        datos["fila"] = datos.index + 1
        largo = datos.melt(id_vars=["Country Code", "Country Name", "fila"], value_vars=anios,
                           var_name="anio", value_name="valor").dropna(subset=["valor"])
        partes.append(pd.DataFrame({
            "indicador_id": ind.indicador_id,
            "codigo": largo["Country Code"],
            "anio": largo["anio"].astype(int),
            "valor": largo["valor"].astype(float),
            "es_estimacion": 0,
            "fuente_id": fuente.fuente_id,
            "ubicacion": [f"{nombre_csv}: fila de datos {f} ({c}), columna {a}"
                          for f, c, a in zip(largo["fila"], largo["Country Code"], largo["anio"])],
        }))
        for codigo, nombre in zip(datos["Country Code"], datos["Country Name"]):
            ambitos.setdefault(codigo, nombre)

    # Países y agregados: en los metadatos, los agregados no tienen región asignada.
    es_agregado = {c: r == "" for c, r in zip(meta["Country Code"], meta["Region"])}
    notas = dict(zip(meta["Country Code"], meta["SpecialNotes"]))
    ids = {}
    for codigo, nombre in ambitos.items():
        if es_agregado.get(codigo, False):
            ids[codigo] = f"bm:{codigo}"
        else:
            ids[codigo] = codigo
    ambitos_lote = {
        ids[c]: _ambito(n, "agregado" if es_agregado.get(c) else "pais",
                        "bm" if es_agregado.get(c) else "", notas.get(c, "") if es_agregado.get(c) else "")
        for c, n in ambitos.items()
    }

    # Composición de regiones y grupos de ingresos: el agregado cuyo nombre coincide
    # exactamente con la región o el grupo indicados en los metadatos de cada país.
    agregado_por_nombre = {n: ids[c] for c, n in ambitos.items() if es_agregado.get(c)}
    for columna in ("Region", "IncomeGroup"):
        for codigo, grupo in zip(meta["Country Code"], meta[columna]):
            if not grupo or es_agregado.get(codigo):
                continue
            if grupo in agregado_por_nombre:
                composicion.add((agregado_por_nombre[grupo], codigo))
            else:
                avisos.append(f"bm: «{grupo}» ({columna}) no coincide con ningún agregado; composición no registrada")

    obs = pd.concat(partes, ignore_index=True)
    obs["ambito_id"] = obs.pop("codigo").map(ids)
    return Lote(obs[COLUMNAS_OBS], ambitos_lote, composicion, sorted(set(avisos)))


# --------------------------------------------------------------------------- FMI (WEO)

SDMX_STR = "{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure}"
SDMX_COM = "{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _codigos_paises_fmi(estructura: Fuente) -> dict[str, tuple[str, str]]:
    """Código -> (nombre, descripción) de la lista CL_COUNTRY del WEO."""
    raiz = ET.fromstring(gzip.decompress(estructura.ruta.read_bytes()))

    def texto(nodo, etiqueta):
        return next((n.text or "" for n in nodo.findall(SDMX_COM + etiqueta) if n.get(XML_LANG) == "en"), "")

    lista = next(c for c in raiz.iter(SDMX_STR + "Codelist") if c.get("id") == "CL_COUNTRY")
    return {c.get("id"): (texto(c, "Name"), texto(c, "Description")) for c in lista.findall(SDMX_STR + "Code")}


def es_codigo_pais(codigo: str) -> bool:
    return len(codigo) == 3 and codigo.isalpha()


def fmi_weo(datos: Fuente, estructura: Fuente) -> Lote:
    columnas = ["COUNTRY", "INDICATOR", "FREQUENCY", "TIME_PERIOD", "OBS_VALUE", "LATEST_ACTUAL_ANNUAL_DATA"]
    df = pd.read_csv(datos.ruta, usecols=columnas, low_memory=False)
    df["registro"] = df.index + 1
    df = df[(df["FREQUENCY"] == "A") & df["OBS_VALUE"].notna()]
    nombres = _codigos_paises_fmi(estructura)
    avisos = []

    sin_nombre = sorted(set(df["COUNTRY"]) - set(nombres))
    if sin_nombre:
        avisos.append(f"fmi: códigos sin nombre en la estructura, se descartan: {', '.join(sin_nombre)}")
        df = df[~df["COUNTRY"].isin(sin_nombre)]

    # Previsiones: después del último año con dato real de la serie. Los agregados no
    # indican ese año; por prudencia, se marcan como estimación desde el año anterior
    # a la publicación (en el WEO de octubre de 2026, desde 2025).
    anio_publicacion = int(datos.fecha_publicacion[:4])
    anio = df["TIME_PERIOD"].astype(int)
    ultimo_real = pd.to_numeric(df["LATEST_ACTUAL_ANNUAL_DATA"], errors="coerce")
    estimacion = (anio > ultimo_real).where(ultimo_real.notna(), anio >= anio_publicacion - 1)

    ids = {c: c if es_codigo_pais(c) else f"fmi:{c}" for c in df["COUNTRY"].unique()}
    indicadores = {i.codigo_origen: i.indicador_id for i in indicadores_de("fmi")}
    obs = pd.DataFrame({
        "indicador_id": df["INDICATOR"].map(indicadores),
        "ambito_id": df["COUNTRY"].map(ids),
        "anio": anio,
        "valor": df["OBS_VALUE"].astype(float),
        "es_estimacion": estimacion.astype(int),
        "fuente_id": datos.fuente_id,
        "ubicacion": [f"registro {r} del CSV" for r in df["registro"]],
    })
    ambitos = {
        ids[c]: _ambito(nombres[c][0], "pais" if es_codigo_pais(c) else "agregado",
                        "" if es_codigo_pais(c) else "fmi", "" if es_codigo_pais(c) else nombres[c][1])
        for c in ids
    }
    return Lote(obs[COLUMNAS_OBS], ambitos, set(), avisos)


# --------------------------------------------------------------------------- Maddison

HOJA_PAISES = "Full data"
HOJA_REGIONES = "Regional data"


def _columna_excel(indice: int) -> str:
    letras = ""
    indice += 1
    while indice:
        indice, resto = divmod(indice - 1, 26)
        letras = chr(65 + resto) + letras
    return letras


def maddison(fuente: Fuente) -> Lote:
    partes, ambitos, composicion = [], {}, set()

    # Países: una fila por país y año; columnas gdppc (E) y pop (F).
    paises = pd.read_excel(fuente.ruta, sheet_name=HOJA_PAISES)
    paises["fila_excel"] = paises.index + 2
    for ind in indicadores_de("mpd"):
        col = paises.columns.get_loc(ind.codigo_origen)
        sub = paises[paises[ind.codigo_origen].notna()]
        partes.append(pd.DataFrame({
            "indicador_id": ind.indicador_id,
            "ambito_id": sub["countrycode"],
            "anio": sub["year"].astype(int),
            "valor": sub[ind.codigo_origen].astype(float),
            "es_estimacion": 0,
            "fuente_id": fuente.fuente_id,
            "ubicacion": [f"hoja «{HOJA_PAISES}», celda {_columna_excel(col)}{f}" for f in sub["fila_excel"]],
        }))
    for codigo, nombre, region in paises[["countrycode", "country", "region"]].drop_duplicates().itertuples(index=False):
        ambitos[codigo] = _ambito(nombre, "pais")
        composicion.add((f"mpd:{_slug(region)}", codigo))

    # Regiones: fila 2 con los nombres; columnas B–I PIB por habitante, J mundo;
    # L–S población, T mundo. Una fila por año desde la fila 3.
    hoja = pd.read_excel(fuente.ruta, sheet_name=HOJA_REGIONES, header=None)
    regiones = {c: hoja.iat[1, c] for c in range(1, 9)}
    bloques = {"mpd.gdppc": {**regiones, 9: "World"},
               "mpd.pop": {c + 10: n for c, n in regiones.items()} | {19: "World"}}
    filas = []
    for indicador_id, columnas in bloques.items():
        for c, nombre in columnas.items():
            ambito_id = f"mpd:{_slug(nombre)}"
            ambitos[ambito_id] = _ambito(nombre, "agregado", "mpd", "Región del Maddison Project Database")
            for f in range(2, len(hoja)):
                anio, valor = hoja.iat[f, 0], hoja.iat[f, c]
                if pd.notna(anio) and pd.notna(valor):
                    filas.append((indicador_id, ambito_id, int(anio), float(valor), 0, fuente.fuente_id,
                                  f"hoja «{HOJA_REGIONES}», celda {_columna_excel(c)}{f + 1}"))
    partes.append(pd.DataFrame(filas, columns=COLUMNAS_OBS))

    avisos = [f"mpd: región «{a}» de la hoja de países sin serie regional"
              for a in sorted({a for a, _ in composicion} - set(ambitos))]
    composicion = {(a, p) for a, p in composicion if a in ambitos}
    return Lote(pd.concat(partes, ignore_index=True)[COLUMNAS_OBS], ambitos, composicion, avisos)
