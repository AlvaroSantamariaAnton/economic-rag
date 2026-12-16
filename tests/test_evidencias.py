"""Pruebas del paquete de evidencias que no necesitan modelos ni OpenAI."""

import pytest

from src.consulta.evidencias import EvidenciaCifra, Paquete, formato_valor, montar_paquete, rangos, texto_evidencias
from src.llm.interpretar import Interpretacion


def _interp(tipo, motivo=None) -> Interpretacion:
    return Interpretacion("pregunta", tipo, motivo, [], [], [], "nota")


def test_rangos_de_anios():
    assert rangos([1900, 1901, 1902, 1950, 1960, 1961]) == "1900-1902, 1950, 1960-1961"
    assert rangos([]) == ""


def test_formato_valor():
    assert formato_valor(1234567.8) == "1 234 568"
    assert formato_valor(-3.14159) == "-3.14"


def test_fuera_de_alcance_se_abstiene_sin_buscar():
    p = montar_paquete(_interp("fuera_de_alcance", "actualidad"), buscador=None, series_db=None)
    assert p.abstencion and p.motivo_abstencion == "actualidad"


def test_sin_ninguna_evidencia_se_abstiene():
    p = montar_paquete(_interp("cuantitativa"), buscador=None, series_db=None)
    assert p.motivo_abstencion == "sin_evidencias"


def test_texto_incluye_cifras_y_no_disponibles():
    cifra = EvidenciaCifra("N1", "desempleo", "valor", "Tasa de desempleo", "% de la población activa", "", None,
                           "Spain", "ESP", [], "FMI, WEO", "https://ejemplo", "2026-12-01",
                           [(2010, 19.86)], [2011, 2012])
    p = Paquete(_interp("cuantitativa"), cifras=[cifra], no_disponibles=["desempleo de Andorra en 1950"])
    texto = texto_evidencias(p)
    assert "[N1]" in texto and "2010: 19.86" in texto and "2011-2012" in texto
    assert "desempleo de Andorra en 1950" in texto


def test_comprobar_citas():
    from src.consulta.evidencias import EvidenciaDocumento
    from src.consulta.responder import comprobar_citas

    doc = EvidenciaDocumento("D1", "f", "t", "a", "u", "", "texto", 0.9)
    p = Paquete(_interp("cualitativa"), documentos=[doc])
    assert comprobar_citas("Algo cierto. [D1]", p) == []
    assert comprobar_citas("Algo. [D1][D7] Otra cosa. [N1]", p) == ["citas a evidencias inexistentes: D7, N1"]
    assert comprobar_citas("Sin citas.", p) == ["la respuesta no cita ninguna evidencia"]


def test_comprobar_cifras():
    from src.consulta.responder import comprobar_cifras

    ev = "[N1] Datos: 1973: 6.18; 1974: 11.05. Cálculo: variación = -32.67 %. PIB: 11 954. Texto: 44 naciones, 2,7 veces."
    # Redondeos, coma decimal, miles con espacio o punto y años: todo aparece.
    assert comprobar_cifras("En 1974 llegó al 11,05 % (11,1 %) y cayó un -32,67 % [N1]; 11.954 dólares, 44 países, 2,7.",
                            ev) == []
    assert comprobar_cifras("Subió al 12,3 % en 1975 [N1].", ev) == ["cifras que no aparecen en las evidencias: 12,3, 1975"]


def test_caracteres_no_latinos():
    from src.consulta.responder import caracteres_no_latinos

    assert caracteres_no_latinos("Año 1.º y 2.ª: ñandú, €, % — «citas» [D1]") == ""
    assert caracteres_no_latinos("el सरकार de Berlín") == "सरक"


def test_escala_de_cifras_grandes():
    from src.consulta.evidencias import escala
    from src.series.consultas import Observacion, Serie

    def serie(valores, unidad="USD constantes de 2015"):
        return Serie({"unidad": unidad}, {}, {}, 0, 0, [Observacion(2000 + i, v, False, "") for i, v in enumerate(valores)])

    assert escala(serie([12.4e9, 1.29e12])) == (1e9, "miles de millones de")
    assert escala(serie([1.33e12, 1.19e12]))[0] == 1e12
    assert escala(serie([47e6], "personas")) == (1e6, "millones de")
    assert escala(serie([24107.0]))[0] == 1.0
    assert escala(serie([1.4e6], "miles de personas"))[0] == 1.0


def test_problema_de_escritura():
    from src.consulta.responder import problema_de_escritura

    bien = "La hiperinflación alemana se debió a la emisión de papel moneda sin respaldo. " * 4
    assert problema_de_escritura(bien) == ""
    assert problema_de_escritura(bien.replace("ó", "o").replace("í", "i")) == "texto sin tildes"
    assert problema_de_escritura("Corta y sin tildes [N1]") == ""
    assert problema_de_escritura(bien + " el सरकार").startswith("caracteres de otro alfabeto")


def test_registro_jsonl_de_una_abstencion(tmp_path):
    import json

    from src.consulta.registro import registrar
    from src.consulta.responder import Respuesta

    i = _interp("fuera_de_alcance", "actualidad")
    p = montar_paquete(i, buscador=None, series_db=None)
    r = Respuesta("pregunta", "No dispongo de evidencia suficiente para responder.", True, "actualidad", i, p, None,
                  tiempos={"interpretar": 1.0, "evidencias": 0.0, "total": 1.0})
    entrada = registrar(r, carpeta=tmp_path)
    linea = json.loads(next(tmp_path.glob("consultas_*.jsonl")).read_text(encoding="utf-8"))
    assert linea == entrada
    assert linea["abstencion"] and linea["motivo_abstencion"] == "actualidad" and linea["redaccion"] is None
    assert set(linea["prompts"]) == {"interpretar", "redactar"}


@pytest.mark.parametrize("ambito, anio", [("SUN", 1986), ("ESP", 1935)])
def test_sin_pib_total_se_ofrece_el_pib_por_habitante_con_aviso(ruta_series, ambito, anio):
    """La URSS no tiene PIB total en ningún año; España lo tiene, pero desde 1960."""
    from src.llm.interpretar import ConsultaSerie, validar
    from src.series.consultas import ConsultaSeries

    i = _interp("cuantitativa")
    i.consultas_series = [ConsultaSerie(c, "valor", [ambito], anio, anio) for c in ("pib_nominal", "pib_real")]
    db = ConsultaSeries(ruta_series)
    try:
        p = montar_paquete(validar(i), buscador=None, series_db=db)
    finally:
        db.cerrar()
    # Una sola vez, aunque sustituya a los dos conceptos pedidos, y lo pedido sigue declarado.
    assert [c.concepto for c in p.cifras] == ["pib_por_habitante_real"]
    assert "no es lo mismo" in p.cifras[0].nota and "Nota: no existe el dato pedido" in texto_evidencias(p)
    assert len([n for n in p.no_disponibles if "PIB" in n]) == 2


def test_si_hay_pib_total_no_se_ofrece_alternativa(ruta_series):
    from src.llm.interpretar import ConsultaSerie, validar
    from src.series.consultas import ConsultaSeries

    i = _interp("cuantitativa")
    i.consultas_series = [ConsultaSerie("pib_real", "valor", ["ESP"], 1990, 1990)]
    db = ConsultaSeries(ruta_series)
    try:
        p = montar_paquete(validar(i), buscador=None, series_db=db)
    finally:
        db.cerrar()
    assert {c.concepto for c in p.cifras} == {"pib_real"} and not p.cifras[0].nota


class _BuscadorFalso:
    """Devuelve siempre el mismo fragmento, con la relevancia indicada."""

    def __init__(self, puntuacion):
        self.puntuacion, self.consultas = puntuacion, []

    def buscar(self, consulta, k=5):
        from src.indice.buscar import Resultado

        self.consultas.append(consulta)
        r = Resultado("f#1", "f", "La inflación llegó al 3.079 % en 1989.", 0.5, {}, self.puntuacion)
        return [r]


def _paquete_sin_series(ruta_series, buscador, concepto, ambito, anio):
    from src.llm.interpretar import ConsultaSerie, validar
    from src.series.consultas import ConsultaSeries

    i = _interp("cuantitativa")
    i.consultas_series = [ConsultaSerie(concepto, "valor", [ambito], anio, anio)]
    db = ConsultaSeries(ruta_series)
    try:
        return montar_paquete(validar(i), buscador, db, fuentes={})
    finally:
        db.cerrar()


def test_cifra_sin_serie_se_busca_en_los_documentos(ruta_series):
    p = _paquete_sin_series(ruta_series, _BuscadorFalso(0.9), "inflacion_media", "ARG", 1989)
    assert not p.abstencion and [d.id for d in p.documentos] == ["D1"]
    assert "no está en las series" in p.no_disponibles[0]


def test_cifra_sin_serie_ni_documento_relevante_se_abstiene(ruta_series):
    p = _paquete_sin_series(ruta_series, _BuscadorFalso(0.2), "desempleo", "AND", 1950)
    assert p.motivo_abstencion == "sin_evidencias" and len(p.descartados) == 1


def test_con_cifras_no_se_busca_en_los_documentos(ruta_series):
    buscador = _BuscadorFalso(0.9)
    p = _paquete_sin_series(ruta_series, buscador, "inflacion_media", "ESP", 1990)
    assert p.cifras and not p.documentos and buscador.consultas == []
