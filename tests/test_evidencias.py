"""Pruebas del paquete de evidencias que no necesitan modelos ni OpenAI."""

from src.consulta.evidencias import EvidenciaCifra, Paquete, formato_valor, montar_paquete, rangos, texto_evidencias
from src.llm.interpretar import Interpretacion


def _interp(tipo, motivo=None) -> Interpretacion:
    return Interpretacion("pregunta", tipo, motivo, None, [], [], "nota")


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
