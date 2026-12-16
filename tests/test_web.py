"""Conversaciones guardadas en la memoria del servidor (sin modelos ni API)."""

import pytest
from fastapi.testclient import TestClient

from src.web import app as web


@pytest.fixture
def cliente(monkeypatch):
    class SeriesFalsas:
        def cerrar(self):
            pass

    monkeypatch.setattr(web, "ConsultaSeries", SeriesFalsas)
    monkeypatch.setattr(web, "responder", lambda texto, buscador, series: texto)
    monkeypatch.setattr(web, "registrar", lambda r: {"pregunta": r, "respuesta": f"sobre {r}"})
    monkeypatch.setitem(web.estado, "buscador", None)
    web.conversaciones.clear()
    yield TestClient(web.app)  # sin «with»: no se cargan los modelos
    web.conversaciones.clear()


def preguntar(cliente, pregunta, conversacion=None):
    return cliente.post("/api/preguntar", json={"pregunta": pregunta, "conversacion": conversacion}).json()


def test_agrupa_preguntas_de_la_misma_conversacion(cliente):
    a = preguntar(cliente, "primera")["conversacion"]
    assert preguntar(cliente, "segunda", a)["conversacion"] == a
    b = preguntar(cliente, "tercera")["conversacion"]
    assert cliente.get("/api/conversaciones").json() == [
        {"id": b, "titulo": "tercera", "preguntas": 1},
        {"id": a, "titulo": "primera", "preguntas": 2},
    ]
    assert [r["pregunta"] for r in cliente.get(f"/api/conversaciones/{a}").json()] == ["primera", "segunda"]


def test_tras_reiniciar_no_queda_nada_y_se_puede_seguir(cliente):
    a = preguntar(cliente, "primera")["conversacion"]
    web.conversaciones.clear()  # lo que ocurre al cerrar el servidor
    assert cliente.get("/api/conversaciones").json() == []
    assert cliente.get(f"/api/conversaciones/{a}").status_code == 404
    assert preguntar(cliente, "otra", a)["conversacion"] != a
