"""Prueba de las etapas 1-3 desde la línea de comandos: interpretación y evidencias.

Uso: python -m src.consulta "¿Cuál fue la inflación de España en 2022?" ["otra pregunta" ...]
Muestra el paquete de evidencias que recibiría el LLM de redacción (todavía no redacta).
"""

import sys

from src.consulta.evidencias import MENSAJE_ABSTENCION, MOTIVOS_ABSTENCION, montar_paquete, texto_evidencias
from src.indice.buscar import Buscador
from src.indice.modelos import obtener
from src.llm.interpretar import interpretar
from src.series.consultas import ConsultaSeries


def main() -> None:
    preguntas = sys.argv[1:] or ["¿Cuál fue la inflación de España en 2022?"]
    buscador = Buscador(obtener("bge-m3"))
    series_db = ConsultaSeries()
    for pregunta in preguntas:
        interp = interpretar(pregunta)
        p = montar_paquete(interp, buscador, series_db)
        print("=" * 100)
        print(f"PREGUNTA: {pregunta}")
        print(f"TIPO: {interp.tipo}" + (f" ({interp.fuera_de_alcance})" if interp.fuera_de_alcance else "")
              + (f" | avisos: {' | '.join(interp.avisos)}" if interp.avisos else ""))
        if p.abstencion:
            print(f"ABSTENCIÓN: {MENSAJE_ABSTENCION} — {MOTIVOS_ABSTENCION[p.motivo_abstencion]}")
            continue
        print(f"{len(p.documentos)} documentos (descartados bajo el umbral: {len(p.descartados)}), "
              f"{len(p.cifras)} cifras, {len(p.no_disponibles)} no disponibles\n")
        texto = texto_evidencias(p)
        print(texto if len(texto) < 4000 else texto[:4000] + "\n[…]")
    series_db.cerrar()


if __name__ == "__main__":
    main()
