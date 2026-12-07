"""Interfaz web local (decisión D12): FastAPI + una página HTML/CSS/JS propia.

Uso: python -m uvicorn src.web.app:app --port 8000
     (con --host 0.0.0.0 para acceder desde otro equipo por Tailscale)

Al arrancar carga una sola vez el modelo de embeddings, el reranker y la colección
de Chroma (unos 15-20 s). Cada pregunta se responde con src.consulta.responder y
se registra en data/registros/ (etapa 7). La respuesta de la API es la misma
entrada que se guarda en el registro, así que la página muestra exactamente lo
que queda auditado.
"""

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.consulta.registro import registrar
from src.consulta.responder import responder
from src.indice.buscar import Buscador
from src.indice.modelos import obtener
from src.series.consultas import ConsultaSeries

ESTATICOS = Path(__file__).parent / "estaticos"
estado: dict = {}
# Una consulta cada vez: el modelo y el reranker comparten la GPU.
cerrojo = threading.Lock()


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    estado["buscador"] = Buscador(obtener("bge-m3"))
    yield
    estado.clear()


app = FastAPI(title="La memoria económica", lifespan=ciclo_de_vida)


class Pregunta(BaseModel):
    pregunta: str = Field(min_length=3, max_length=500)


@app.post("/api/preguntar")
def preguntar(p: Pregunta) -> dict:
    texto = " ".join(p.pregunta.split())
    with cerrojo:
        # SQLite no admite compartir la conexión entre hilos: se abre una por consulta (solo lectura).
        series_db = ConsultaSeries()
        try:
            r = responder(texto, estado["buscador"], series_db)
        except Exception as e:  # p. ej. sin conexión con OpenAI
            raise HTTPException(status_code=502, detail=f"No se pudo completar la consulta: {e}") from e
        finally:
            series_db.cerrar()
    return registrar(r)


@app.get("/")
def inicio() -> FileResponse:
    return FileResponse(ESTATICOS / "index.html")


app.mount("/estaticos", StaticFiles(directory=ESTATICOS), name="estaticos")
