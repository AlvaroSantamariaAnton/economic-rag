"""Tests de la base de datos de series construida a partir de data/raw/series/.

Construyen la base de datos en un directorio temporal (unos segundos) y
comprueban valores conocidos, la marca de estimación y la trazabilidad.
"""

import sqlite3
import zipfile

import openpyxl
import pandas as pd
import pytest

from src.config import RAW
from src.series.__main__ import construir
from src.series.catalogo import INDICADORES


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    ruta = tmp_path_factory.mktemp("series") / "series.sqlite"
    construir(ruta)
    conexion = sqlite3.connect(ruta)
    yield conexion
    conexion.close()


def valor(db, indicador, ambito, anio):
    fila = db.execute(
        "SELECT valor, es_estimacion, ubicacion FROM observaciones WHERE indicador_id=? AND ambito_id=? AND anio=?",
        (indicador, ambito, anio),
    ).fetchone()
    return fila


@pytest.mark.parametrize("indicador, ambito, anio, esperado", [
    ("bm.SL.UEM.TOTL.ZS", "ESP", 2013, 26.094),        # N01
    ("bm.NE.TRD.GNFS.ZS", "bm:WLD", 1970, 25.75),      # N07 (agregado Mundo del Banco Mundial)
    ("fmi.GGXWDG_NGDP", "GRC", 2010, 147.846),          # N04
    ("mpd.gdppc", "USA", 1929, 11954.24),               # N05
    ("mpd.gdppc", "USA", 1933, 8048.22),
])
def test_valores_conocidos(db, indicador, ambito, anio, esperado):
    assert valor(db, indicador, ambito, anio)[0] == pytest.approx(esperado, abs=0.01)


def test_ausentes_no_se_guardan(db):
    # La serie de desempleo modelizada de la OIT empieza en 1991: 1990 no existe, no vale 0.
    assert valor(db, "bm.SL.UEM.TOTL.ZS", "ESP", 1990) is None
    assert db.execute("SELECT COUNT(*) FROM observaciones WHERE valor IS NULL").fetchone()[0] == 0


def test_previsiones_del_fmi_marcadas(db):
    assert valor(db, "fmi.PCPIPCH", "ESP", 2030)[1] == 1   # previsión (A03 debe abstenerse)
    assert valor(db, "fmi.PCPIPCH", "ESP", 2025)[1] == 0   # último año con dato real de España
    # Agregados: sin último año real declarado, estimación desde el año anterior a la publicación.
    assert valor(db, "fmi.NGDP_RPCH", "fmi:G001", 2025)[1] == 1
    assert valor(db, "fmi.NGDP_RPCH", "fmi:G001", 2024)[1] == 0


def test_varias_fuentes_para_un_concepto(db):
    # T02: la inflación media de España en 2008 está en el Banco Mundial y en el FMI.
    filas = db.execute(
        """SELECT o.indicador_id FROM observaciones o JOIN indicadores i USING (indicador_id)
           WHERE i.concepto = 'inflacion_media' AND o.ambito_id = 'ESP' AND o.anio = 2008"""
    ).fetchall()
    assert {f[0] for f in filas} == {"bm.FP.CPI.TOTL.ZG", "fmi.PCPIPCH"}


def test_paises_comunes_y_agregados_con_prefijo(db):
    fuentes_esp = {f[0] for f in db.execute(
        "SELECT DISTINCT i.fuente FROM observaciones o JOIN indicadores i USING (indicador_id) WHERE ambito_id='ESP'"
    )}
    assert fuentes_esp == {"bm", "fmi", "mpd"}
    agregados = db.execute("SELECT ambito_id, fuente FROM ambitos WHERE tipo='agregado'").fetchall()
    assert agregados and all(a.startswith(f + ":") for a, f in agregados)


def test_catalogo_completo(db):
    con_datos = {f[0] for f in db.execute("SELECT DISTINCT indicador_id FROM observaciones")}
    assert con_datos == set(INDICADORES)
    huerfanas = db.execute(
        "SELECT COUNT(*) FROM observaciones o LEFT JOIN fuentes f USING (fuente_id) WHERE f.fuente_id IS NULL"
    ).fetchone()[0]
    assert huerfanas == 0


def test_composicion_de_regiones(db):
    miembros = {f[0] for f in db.execute("SELECT pais_id FROM composicion WHERE agregado_id='mpd:western_europe'")}
    assert {"ESP", "FRA", "DEU"} <= miembros
    assert "ESP" in {f[0] for f in db.execute("SELECT pais_id FROM composicion WHERE agregado_id='bm:ECS'")}


def test_ubicacion_banco_mundial(db):
    v, _, ubicacion = valor(db, "bm.SL.UEM.TOTL.ZS", "ESP", 2013)
    nombre, resto = ubicacion.split(": fila de datos ")
    fila = int(resto.split()[0])
    with zipfile.ZipFile(RAW / "series" / "wb_SL.UEM.TOTL.ZS.zip") as z:
        lineas = z.read(nombre).decode("utf-8-sig").splitlines()
    cabecera = next(i for i, l in enumerate(lineas) if l.startswith('"Country Name"'))
    assert '"ESP"' in lineas[cabecera + fila]


def test_ubicacion_maddison(db):
    libro = openpyxl.load_workbook(RAW / "series" / "mpd2023_web.xlsx", read_only=True)
    for ambito, anio in (("USA", 1933), ("mpd:world", 1950)):
        v, _, ubicacion = valor(db, "mpd.gdppc", ambito, anio)
        hoja = ubicacion.split("«")[1].split("»")[0]
        celda = ubicacion.split("celda ")[1]
        assert libro[hoja][celda].value == pytest.approx(v)


def test_ubicacion_fmi(db):
    v, _, ubicacion = valor(db, "fmi.GGXWDG_NGDP", "GRC", 2010)
    registro = int(ubicacion.split()[1])
    datos = pd.read_csv(RAW / "series" / "fmi_weo_2026_10.csv.gz",
                        usecols=["COUNTRY", "INDICATOR", "TIME_PERIOD", "OBS_VALUE"])
    fila = datos.iloc[registro - 1]
    assert (fila["COUNTRY"], fila["INDICATOR"], int(fila["TIME_PERIOD"])) == ("GRC", "GGXWDG_NGDP", 2010)
    assert fila["OBS_VALUE"] == pytest.approx(v)
