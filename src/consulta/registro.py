"""Etapa 7: registro de cada consulta en un fichero JSONL (una línea por consulta).

Guarda lo necesario para auditar y reproducir una respuesta: la pregunta, la
interpretación del LLM, las evidencias (con su procedencia), el mensaje exacto
enviado al LLM de redacción, la respuesta, los avisos del código, los tiempos de
cada etapa y el coste. Las instrucciones fijas de los dos prompts no se repiten en
cada línea: se guarda su huella (sha256), que identifica la versión usada.

Un fichero por día en data/registros/ (excluido de git).
"""

import hashlib
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from src.config import DATA, MODELO_LLM
from src.consulta.responder import Respuesta
from src.llm import interpretar as prompt_interpretar
from src.llm import redactar as prompt_redactar

REGISTROS = DATA / "registros"


def huella(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:12]


def _llamada(ll) -> dict | None:
    if ll is None:
        return None
    return {"modelo": ll.modelo, "tokens_entrada": ll.tokens_entrada, "tokens_cache": ll.tokens_cache,
            "tokens_salida": ll.tokens_salida, "tokens_razonamiento": ll.tokens_razonamiento,
            "segundos": round(ll.segundos, 2), "coste_usd": round(ll.coste_usd, 6)}


def entrada_registro(r: Respuesta, momento: datetime | None = None) -> dict:
    i, p, red = r.interpretacion, r.paquete, r.redaccion
    return {
        "momento": (momento or datetime.now()).isoformat(timespec="seconds"),
        "modelo_llm": MODELO_LLM,
        "prompts": {"interpretar": huella(prompt_interpretar.instrucciones()),
                    "redactar": huella(prompt_redactar.INSTRUCCIONES)},
        "pregunta": r.pregunta,
        "interpretacion": {
            "tipo": i.tipo, "fuera_de_alcance": i.fuera_de_alcance,
            "busquedas_documentales": i.busquedas_documentales,
            "consultas_series": [asdict(c) for c in i.consultas_series],
            "datos_no_disponibles": i.datos_no_disponibles, "nota": i.nota, "avisos": i.avisos,
            "llamada": _llamada(i.llamada),
        },
        "evidencias": {
            "documentos": [asdict(d) for d in p.documentos] if p else [],
            "cifras": [asdict(c) for c in p.cifras] if p else [],
            "no_disponibles": p.no_disponibles if p else [],
            "descartados_por_umbral": [
                {"fragmento_id": d.fragmento_id, "fuente_id": d.fuente_id, "puntuacion_reranker": d.puntuacion_reranker}
                for d in p.descartados] if p else [],
        },
        "mensaje_redaccion": red.entrada if red else None,
        "redaccion": {
            "partes_sin_respuesta": red.partes_sin_respuesta, "premisa_corregida": red.premisa_corregida,
            "sin_evidencia_suficiente": red.sin_evidencia_suficiente, "llamada": _llamada(red.llamada),
            "redacciones_descartadas": [d.respuesta for d in r.descartadas],
        } if red else None,
        "respuesta": r.texto,
        "abstencion": r.abstencion,
        "motivo_abstencion": r.motivo_abstencion,
        "avisos": r.avisos,
        "tiempos_s": {k: round(v, 2) for k, v in r.tiempos.items()},
        "coste_usd": round(r.coste_usd, 6),
    }


def registrar(r: Respuesta, carpeta: Path = REGISTROS) -> dict:
    """Añade la consulta al fichero del día y devuelve la entrada guardada."""
    entrada = entrada_registro(r)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"consultas_{entrada['momento'][:10]}.jsonl"
    with ruta.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    return entrada
