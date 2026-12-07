"""Catálogo de indicadores: qué mide cada serie y en qué unidad.

Esta información no se puede deducir con fiabilidad de los ficheros, así que se
fija aquí a mano a partir de la documentación de cada fuente. Es lo que permite
distinguir nominal de real, niveles de tasas, el año base y la moneda.

«concepto» agrupa indicadores equivalentes de fuentes distintas (por ejemplo,
la inflación media anual del Banco Mundial y la del FMI). Así, si varias fuentes
tienen el dato, se pueden mostrar todas sin elegir una en silencio. Que dos
indicadores compartan concepto NO significa que sean comparables: hay que
mirar la unidad, los precios y el año base.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Indicador:
    indicador_id: str     # «<fuente>.<código de origen>»
    fuente: str           # bm, fmi o mpd
    codigo_origen: str
    nombre: str
    concepto: str
    magnitud: str         # nivel, tasa, porcentaje_pib, poblacion
    unidad: str
    precios: str = ""     # corrientes, constantes, constantes_ppa (solo para niveles monetarios)
    anio_base: int | None = None
    moneda: str = ""
    notas: str = ""


def _bm(codigo: str, nombre: str, concepto: str, magnitud: str, unidad: str, **kw) -> Indicador:
    return Indicador(f"bm.{codigo}", "bm", codigo, nombre, concepto, magnitud, unidad, **kw)


def _fmi(codigo: str, nombre: str, concepto: str, magnitud: str, unidad: str, **kw) -> Indicador:
    return Indicador(f"fmi.{codigo}", "fmi", codigo, nombre, concepto, magnitud, unidad, **kw)


INDICADORES = {
    i.indicador_id: i
    for i in [
        # Banco Mundial (World Development Indicators)
        _bm("NY.GDP.MKTP.KD", "PIB real", "pib_real", "nivel", "USD constantes de 2015",
            precios="constantes", anio_base=2015, moneda="USD"),
        _bm("NY.GDP.MKTP.CD", "PIB nominal", "pib_nominal", "nivel", "USD corrientes",
            precios="corrientes", moneda="USD"),
        _bm("NY.GDP.MKTP.KD.ZG", "Crecimiento del PIB real", "crecimiento_pib_real", "tasa", "% anual",
            notas="Variación anual del PIB a precios constantes en moneda nacional."),
        _bm("NY.GDP.PCAP.KD", "PIB por habitante real", "pib_por_habitante_real", "nivel",
            "USD constantes de 2015 por habitante", precios="constantes", anio_base=2015, moneda="USD"),
        _bm("NY.GDP.PCAP.CD", "PIB por habitante nominal", "pib_por_habitante_nominal", "nivel",
            "USD corrientes por habitante", precios="corrientes", moneda="USD"),
        _bm("FP.CPI.TOTL.ZG", "Inflación (IPC, media anual)", "inflacion_media", "tasa",
            "% anual (variación de la media anual del IPC)"),
        _bm("SL.UEM.TOTL.ZS", "Tasa de desempleo (estimación modelizada de la OIT)", "desempleo", "tasa",
            "% de la población activa",
            notas="Estimación modelizada de la OIT: puede diferir de las cifras oficiales nacionales."),
        _bm("NE.TRD.GNFS.ZS", "Comercio de bienes y servicios", "comercio_pib", "porcentaje_pib", "% del PIB",
            notas="Suma de exportaciones e importaciones de bienes y servicios."),
        _bm("SP.POP.TOTL", "Población total", "poblacion", "poblacion", "personas"),
        # FMI (World Economic Outlook)
        _fmi("NGDP_RPCH", "Crecimiento del PIB real", "crecimiento_pib_real", "tasa", "% anual"),
        _fmi("PCPIPCH", "Inflación (IPC, media anual)", "inflacion_media", "tasa",
             "% anual (variación de la media anual del IPC)"),
        _fmi("PCPIEPCH", "Inflación a fin de periodo (IPC)", "inflacion_fin_periodo", "tasa",
             "% (variación del IPC al final del año respecto al final del año anterior)"),
        _fmi("LUR", "Tasa de desempleo", "desempleo", "tasa", "% de la población activa"),
        _fmi("GGXWDG_NGDP", "Deuda bruta de las Administraciones Públicas", "deuda_publica", "porcentaje_pib",
             "% del PIB"),
        # Maddison Project Database 2023
        Indicador("mpd.gdppc", "mpd", "gdppc", "PIB por habitante (Maddison)", "pib_por_habitante_real", "nivel",
                  "dólares internacionales de 2011 por habitante (PPA)", precios="constantes_ppa", anio_base=2011,
                  moneda="dólar internacional",
                  notas="Paridad de poder adquisitivo: no es comparable con series en USD de mercado."),
        Indicador("mpd.pop", "mpd", "pop", "Población (Maddison)", "poblacion", "poblacion", "miles de personas"),
    ]
}


def indicadores_de(fuente: str) -> list[Indicador]:
    return [i for i in INDICADORES.values() if i.fuente == fuente]


# Nombre legible de cada concepto, para los textos que ve el usuario (p. ej. datos no disponibles).
NOMBRES_CONCEPTO = {
    "comercio_pib": "comercio exterior (% del PIB)",
    "crecimiento_pib_real": "crecimiento del PIB real",
    "desempleo": "tasa de desempleo",
    "deuda_publica": "deuda pública (% del PIB)",
    "inflacion_fin_periodo": "inflación a fin de periodo",
    "inflacion_media": "inflación media anual",
    "pib_nominal": "PIB nominal",
    "pib_por_habitante_nominal": "PIB por habitante nominal",
    "pib_por_habitante_real": "PIB por habitante real",
    "pib_real": "PIB real",
    "poblacion": "población",
}


def nombre_concepto(concepto: str) -> str:
    return NOMBRES_CONCEPTO.get(concepto, concepto.replace("_", " "))
