"""Pruebas de la validación de la interpretación y de los agregados equivalentes.

No llaman a OpenAI: construyen a mano la interpretación que devolvería el LLM.
"""

import sqlite3

import pytest

from src.config import SERIES_SQLITE
from src.llm.interpretar import ConsultaSerie, Interpretacion, validar
from src.series.equivalencias import GRUPOS, con_equivalentes

# Datos ficticios: qué conceptos tiene cada ámbito.
DATOS = {
    "ESP": {"pib_real", "desempleo"},
    "bm:EMU": {"pib_real", "desempleo"},
    "fmi:G163": {"desempleo"},
    "bm:WLD": {"pib_real"},
    "mpd:world": {"pib_real"},
}


def _interp(tipo="cuantitativa", consultas=(), **kw) -> Interpretacion:
    return Interpretacion("pregunta", tipo, kw.get("motivo"), kw.get("busquedas", []),
                          list(consultas), [], "nota")


def test_anade_equivalentes_con_datos_y_quita_los_que_no_tienen():
    i = validar(_interp(consultas=[ConsultaSerie("pib_real", "comparar", ["ESP", "bm:EMU"], 2000, 2020)]), DATOS)
    # fmi:G163 es equivalente de bm:EMU pero no tiene pib_real: no se añade.
    assert i.consultas_series[0].ambitos == ["ESP", "bm:EMU"]
    i = validar(_interp(consultas=[ConsultaSerie("desempleo", "comparar", ["ESP", "bm:EMU"], 2000, 2020)]), DATOS)
    assert i.consultas_series[0].ambitos == ["ESP", "bm:EMU", "fmi:G163"]


def test_ambito_sin_datos_del_concepto_se_quita_y_si_no_queda_ninguno_es_dato_no_disponible():
    i = validar(_interp(consultas=[ConsultaSerie("pib_real", "serie", ["fmi:G163"], 2000, 2020)]), DATOS)
    # El equivalente bm:EMU sí tiene pib_real: se usa en su lugar.
    assert i.consultas_series[0].ambitos == ["bm:EMU"]
    i = validar(_interp(consultas=[ConsultaSerie("desempleo", "valor", ["PRK"], 1995, 1995)]), DATOS,
                {"PRK": "Corea del Norte"})
    assert i.consultas_series == [] and i.datos_no_disponibles == ["tasa de desempleo de Corea del Norte"]


def test_consultas_repetidas_tras_ampliar_se_eliminan():
    consultas = [ConsultaSerie("pib_real", "serie", ["bm:WLD"], 2019, 2023),
                 ConsultaSerie("pib_real", "serie", ["mpd:world"], 2019, 2023)]
    i = validar(_interp(consultas=consultas), DATOS)
    assert len(i.consultas_series) == 1


def test_anios_futuros_o_anteriores_a_1900_se_descartan():
    consultas = [ConsultaSerie("pib_real", "valor", ["ESP"], 2090, 2090),
                 ConsultaSerie("pib_real", "valor", ["ESP"], 1850, 1850)]
    i = validar(_interp(consultas=consultas), DATOS)
    assert i.consultas_series == [] and len(i.avisos) >= 2


def test_fuera_de_alcance_no_busca_nada():
    i = validar(_interp("fuera_de_alcance", [ConsultaSerie("pib_real", "valor", ["ESP"], 2000, 2000)],
                        motivo="actualidad", busquedas=["algo"]), DATOS)
    assert i.busquedas_documentales == [] and i.consultas_series == []


def test_con_equivalentes_sin_repetidos():
    assert con_equivalentes(["ESP", "bm:EMU", "fmi:G163"]) == ["ESP", "bm:EMU", "fmi:G163"]


@pytest.mark.skipif(not SERIES_SQLITE.is_file(), reason="falta la base de series")
def test_todos_los_agregados_equivalentes_existen_en_la_base():
    ids = {f[0] for f in sqlite3.connect(SERIES_SQLITE).execute("SELECT ambito_id FROM ambitos")}
    assert {a for grupo in GRUPOS.values() for a in grupo} <= ids


@pytest.mark.skipif(not SERIES_SQLITE.is_file(), reason="falta la base de series")
def test_todos_los_conceptos_tienen_nombre_legible():
    from src.series.catalogo import NOMBRES_CONCEPTO

    conceptos = {f[0] for f in sqlite3.connect(SERIES_SQLITE).execute("SELECT DISTINCT concepto FROM indicadores")}
    assert conceptos <= set(NOMBRES_CONCEPTO)
