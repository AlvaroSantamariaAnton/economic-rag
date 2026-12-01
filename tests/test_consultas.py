"""Tests de las plantillas de consulta con casos de las preguntas de validación."""

import pytest

from src.series.consultas import ConsultaSeries, ErrorConsulta


@pytest.fixture(scope="module")
def cs(ruta_series):
    consulta = ConsultaSeries(ruta_series)
    yield consulta
    consulta.cerrar()


def fuentes(resultados):
    return {r.indicador["fuente"] if hasattr(r, "indicador") else r.serie.indicador["fuente"] for r in resultados}


def test_serie_por_fuente_sin_mezclar(cs):
    # N01: desempleo de España 2008-2015, una serie por fuente.
    series = cs.series("desempleo", "ESP", 2008, 2015)
    assert fuentes(series) == {"bm", "fmi"}
    for s in series:
        assert [o.anio for o in s.observaciones] == list(range(2008, 2016))
        assert s.faltan == []
        assert len({o.ubicacion for o in s.observaciones}) == 8


def test_varias_fuentes_para_el_mismo_dato(cs):
    # T02: no se elige una fuente en silencio.
    assert fuentes(cs.valor("inflacion_media", "ESP", 2008)) == {"bm", "fmi"}


def test_previsiones_excluidas_por_defecto(cs):
    # A03: sin evidencia para 2030 salvo que se pidan previsiones.
    assert cs.valor("inflacion_media", "ESP", 2030) == []
    con_previsiones = cs.valor("inflacion_media", "ESP", 2030, incluir_estimaciones=True)
    assert con_previsiones and con_previsiones[0].observaciones[0].es_estimacion


def test_variacion_de_nivel_en_porcentaje(cs):
    # N05: caída del PIB por habitante de EE. UU. 1929-1933 (Maddison).
    variaciones = cs.variacion("pib_por_habitante_real", "USA", 1929, 1933)
    mpd = next(v for v in variaciones if v.serie.indicador["fuente"] == "mpd")
    assert mpd.unidad_cambio == "%"
    assert mpd.cambio == pytest.approx((8048.2245 / 11954.2353 - 1) * 100, abs=0.01)
    # El Banco Mundial empieza en 1960: no aporta nada a este periodo.
    assert fuentes(variaciones) == {"mpd"}


def test_variacion_de_tasa_en_puntos(cs):
    # N08: la diferencia entre dos tasas de inflación se da en puntos porcentuales.
    v = cs.variacion("inflacion_media", "USA", 1974, 1980)
    bm = next(x for x in v if x.serie.indicador["fuente"] == "bm")
    assert bm.unidad_cambio == "p. p."
    assert bm.cambio == pytest.approx(bm.valor_final - bm.valor_inicial)


def test_nominal_y_real_no_se_mezclan(cs):
    # T03: cada variación usa un único indicador; real y nominal son conceptos distintos.
    real = cs.variacion("pib_real", "ESP", 1960, 2020)
    nominal = cs.variacion("pib_nominal", "ESP", 1960, 2020)
    assert real and nominal
    assert real[0].serie.indicador["precios"] == "constantes"
    assert nominal[0].serie.indicador["precios"] == "corrientes"
    assert real[0].cambio != pytest.approx(nominal[0].cambio)


def test_anios_sin_dato_se_informan(cs):
    # La serie modelizada de la OIT empieza en 1991.
    bm = next(s for s in cs.series("desempleo", "ESP", 1989, 1992) if s.indicador["fuente"] == "bm")
    assert bm.faltan == [1989, 1990]


def test_resumen(cs):
    r = next(x for x in cs.resumen("desempleo", "ESP", 2008, 2015) if x.serie.indicador["fuente"] == "bm")
    assert r.n == 8
    assert r.maximo[0] == 2013
    assert r.minimo[1] <= r.media <= r.maximo[1]


def test_comparar_agrupa_por_indicador(cs):
    # M03: España frente a la zona euro, solo dentro del mismo indicador.
    comparacion = cs.comparar("pib_por_habitante_real", ["ESP", "bm:EMU"], 2000, 2023)
    assert {s.ambito["ambito_id"] for s in comparacion["bm.NY.GDP.PCAP.KD"]} == {"ESP", "bm:EMU"}
    for series in comparacion.values():
        assert len({s.indicador["unidad"] for s in series}) == 1


def test_composicion_y_agregados(cs):
    assert "ESP" in cs.composicion("bm:ECS")
    assert cs.composicion("fmi:G163") == []  # el FMI no publica la composición en el fichero
    with pytest.raises(ErrorConsulta):
        cs.composicion("ESP")


@pytest.mark.parametrize("llamada", [
    lambda cs: cs.series("desempleo", "XXX", 2000, 2001),        # ámbito inexistente
    lambda cs: cs.series("felicidad", "ESP", 2000, 2001),        # concepto inexistente
    lambda cs: cs.series("desempleo", "ESP", 2010, 2000),        # periodo al revés
    lambda cs: cs.variacion("desempleo", "ESP", 2010, 2010),
])
def test_parametros_invalidos(cs, llamada):
    with pytest.raises(ErrorConsulta):
        llamada(cs)


def test_dato_inexistente_devuelve_vacio(cs):
    # Ninguna fuente publica la inflación de Corea del Norte. (Su desempleo sí existe:
    # la OIT lo estima por modelo desde 1991, así que A02 no es un dato inexistente.)
    assert cs.valor("inflacion_media", "PRK", 1995) == []
    assert cs.valor("desempleo", "PRK", 1985) == []
