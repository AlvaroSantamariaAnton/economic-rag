"""Consulta completa: interpretar → evidencias → (abstención o redacción) → comprobación de citas.

Es la función que usará la interfaz web. Devuelve la respuesta junto con todo lo
necesario para mostrarla y registrarla: interpretación, evidencias, avisos,
tiempos por etapa y coste.
"""

import re
import time
from dataclasses import dataclass, field

from src.consulta.evidencias import MENSAJE_ABSTENCION, MOTIVOS_ABSTENCION, Paquete, montar_paquete, texto_evidencias
from src.indice.buscar import Buscador
from src.llm.interpretar import Interpretacion, interpretar
from src.llm.redactar import Redaccion, redactar
from src.series.consultas import ConsultaSeries

CITA = re.compile(r"\[([DN]\d+)\]")


@dataclass
class Respuesta:
    pregunta: str
    texto: str
    abstencion: bool
    motivo_abstencion: str | None
    interpretacion: Interpretacion
    paquete: Paquete | None
    redaccion: Redaccion | None
    avisos: list[str] = field(default_factory=list)   # comprobaciones del código sobre la respuesta
    tiempos: dict[str, float] = field(default_factory=dict)

    @property
    def coste_usd(self) -> float:
        llamadas = [self.interpretacion.llamada] + ([self.redaccion.llamada] if self.redaccion else [])
        return sum(ll.coste_usd for ll in llamadas if ll)


def comprobar_citas(texto: str, paquete: Paquete) -> list[str]:
    """Las citas deben existir y toda respuesta con contenido debe citar algo."""
    validas = {d.id for d in paquete.documentos} | {c.id for c in paquete.cifras}
    citadas = set(CITA.findall(texto))
    avisos = []
    if inexistentes := sorted(citadas - validas):
        avisos.append(f"citas a evidencias inexistentes: {', '.join(inexistentes)}")
    if texto.strip() and not citadas:
        avisos.append("la respuesta no cita ninguna evidencia")
    return avisos


def responder(pregunta: str, buscador: Buscador, series_db: ConsultaSeries) -> Respuesta:
    tiempos = {}
    t = time.perf_counter()
    interp = interpretar(pregunta)
    tiempos["interpretar"] = time.perf_counter() - t

    t = time.perf_counter()
    paquete = montar_paquete(interp, buscador, series_db)
    tiempos["evidencias"] = time.perf_counter() - t

    def abstenerse(motivo: str, redaccion: Redaccion | None = None) -> Respuesta:
        tiempos["total"] = sum(tiempos.values())
        return Respuesta(pregunta, f"{MENSAJE_ABSTENCION}: {MOTIVOS_ABSTENCION[motivo]}.", True, motivo,
                         interp, paquete, redaccion, tiempos=tiempos)

    if paquete.abstencion:
        return abstenerse(paquete.motivo_abstencion)

    t = time.perf_counter()
    redaccion = redactar(pregunta, texto_evidencias(paquete))
    tiempos["redactar"] = time.perf_counter() - t
    if redaccion.sin_evidencia_suficiente or not redaccion.respuesta.strip():
        return abstenerse("sin_evidencias", redaccion)

    tiempos["total"] = sum(tiempos.values())
    return Respuesta(pregunta, redaccion.respuesta, False, None, interp, paquete, redaccion,
                     avisos=comprobar_citas(redaccion.respuesta, paquete), tiempos=tiempos)
