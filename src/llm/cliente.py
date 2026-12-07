"""Cliente de OpenAI compartido por las dos tareas del LLM (decisión D11).

La clave se lee de OPENAI_API_KEY en el fichero .env (excluido de git). Cada
llamada devuelve, además del contenido, los tokens, el coste estimado y la
latencia, para poder registrarlos y vigilar el gasto.
"""

import json
import os
import time
from dataclasses import dataclass

from dotenv import load_dotenv
from openai import OpenAI

from src.config import ENV, MODELO_LLM

# USD por millón de tokens: entrada, entrada en caché, salida (página oficial de precios, dic. 2026).
PRECIOS = {"gpt-5.4-mini": (0.75, 0.075, 4.50)}

_cliente: OpenAI | None = None


def cliente() -> OpenAI:
    global _cliente
    if _cliente is None:
        load_dotenv(ENV)
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError(f"Falta OPENAI_API_KEY en {ENV}")
        _cliente = OpenAI()
    return _cliente


@dataclass
class RespuestaLLM:
    contenido: dict
    modelo: str
    tokens_entrada: int
    tokens_cache: int
    tokens_salida: int
    tokens_razonamiento: int
    segundos: float

    @property
    def coste_usd(self) -> float:
        entrada, cache, salida = PRECIOS.get(self.modelo.rsplit("-20", 1)[0], (0.0, 0.0, 0.0))
        sin_cache = self.tokens_entrada - self.tokens_cache
        return (sin_cache * entrada + self.tokens_cache * cache + self.tokens_salida * salida) / 1e6


def llamar_json(instrucciones: str, entrada: str, nombre: str, esquema: dict,
                esfuerzo: str = "low", modelo: str = MODELO_LLM) -> RespuestaLLM:
    """Llama al modelo exigiendo un JSON que cumpla el esquema (salida estructurada estricta)."""
    inicio = time.perf_counter()
    r = cliente().responses.create(
        model=modelo,
        reasoning={"effort": esfuerzo},
        instructions=instrucciones,
        input=entrada,
        text={"format": {"type": "json_schema", "name": nombre, "schema": esquema, "strict": True}},
    )
    u = r.usage
    return RespuestaLLM(
        contenido=json.loads(r.output_text),
        modelo=r.model,
        tokens_entrada=u.input_tokens,
        tokens_cache=getattr(u.input_tokens_details, "cached_tokens", 0) or 0,
        tokens_salida=u.output_tokens,
        tokens_razonamiento=getattr(u.output_tokens_details, "reasoning_tokens", 0) or 0,
        segundos=time.perf_counter() - inicio,
    )
