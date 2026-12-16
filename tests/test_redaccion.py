"""Reintentos de la redacción y limpieza del texto (sin llamar a OpenAI)."""

import pytest

from src.consulta import responder as modulo
from src.consulta.evidencias import EvidenciaDocumento, Paquete
from src.llm.interpretar import Interpretacion
from src.llm.redactar import Redaccion, limpiar

BUENA = "La crisis de 1929 fue más larga que la de 2008. [D1]"
OTRO_ALFABETO = "La नीति económica fue distinta. [D1]"
OTRO_PAIS = "La caída en Brasil fue mayor. [D1]"


@pytest.fixture
def responder(monkeypatch):
    """Ejecuta responder() con una lista de redacciones ya escritas y guarda las correcciones pedidas."""
    def ejecutar(*textos):
        pendientes, correcciones = list(textos), []

        def redactar(pregunta, evidencias, esfuerzo="low", correccion=""):
            correcciones.append(correccion)
            return Redaccion(pendientes.pop(0), [], None, False, "", None)

        interp = Interpretacion("pregunta", "cualitativa", None, ["b"], [], [], "nota")
        doc = EvidenciaDocumento("D1", "f", "Gran Depresión", "a", "u", "", "La crisis de 1929 y la de 2008.", 0.9)
        monkeypatch.setattr(modulo, "interpretar", lambda p: interp)
        monkeypatch.setattr(modulo, "montar_paquete", lambda *a: Paquete(interp, documentos=[doc]))
        monkeypatch.setattr(modulo, "redactar", redactar)
        return modulo.responder("pregunta", None, None), correcciones
    return ejecutar


def test_una_redaccion_correcta_no_se_repite(responder):
    r, correcciones = responder(BUENA)
    assert r.texto == BUENA and correcciones == [""] and r.avisos == []


def test_al_repetir_se_dice_que_hay_que_corregir_sin_copiar_el_texto_extrano(responder):
    r, correcciones = responder(OTRO_ALFABETO, BUENA)
    assert r.texto == BUENA and "alfabeto latino" in correcciones[1] and "नीति" not in correcciones[1]
    _, correcciones = responder(OTRO_PAIS, BUENA)
    assert "Brasil" in correcciones[1]


def test_si_ningun_intento_sale_limpio_se_usa_el_menos_malo(responder):
    r, _ = responder(OTRO_PAIS, OTRO_ALFABETO, OTRO_ALFABETO)
    assert r.texto == OTRO_PAIS and len(r.descartadas) == 2


def test_limpiar_campos_internos_al_final():
    sucio = BUENA + "\n\npartes_sin_respuesta: []\npremisa_corregida: null\nsin_evidencia_suficiente: false "
    assert limpiar(sucio) == BUENA
    assert limpiar(BUENA + "\n\nNo hay datos de 2009.") == BUENA + "\n\nNo hay datos de 2009."


def test_limpiar_el_ofrecimiento_final():
    assert limpiar(BUENA + "\n\nSi quieres, puedo resumirlo en una tabla breve.") == BUENA
    assert limpiar(BUENA + " Si lo deseas, puedo detallar más. [D1]") == BUENA
    aclaracion = BUENA + "\n\nSi te referías a la Unión Europea, el dato es 6,38 %. [N2]"
    assert limpiar(aclaracion) == aclaracion
