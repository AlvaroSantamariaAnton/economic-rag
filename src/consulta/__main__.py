"""Consulta completa desde la línea de comandos.

Cada consulta se guarda en data/registros/ (etapa 7).

Uso: python -m src.consulta "¿Cuál fue la inflación de España en 2022?" ["otra pregunta" ...]
     python -m src.consulta --evidencias "pregunta"   (muestra también las evidencias enviadas al LLM)
"""

import sys

from src.consulta.evidencias import texto_evidencias
from src.consulta.registro import registrar
from src.consulta.responder import responder
from src.indice.buscar import Buscador
from src.indice.modelos import obtener
from src.series.consultas import ConsultaSeries


def main() -> None:
    args = sys.argv[1:]
    ver_evidencias = "--evidencias" in args
    preguntas = [a for a in args if a != "--evidencias"] or ["¿Cuál fue la inflación de España en 2022?"]
    buscador = Buscador(obtener("bge-m3"))
    series_db = ConsultaSeries()
    for pregunta in preguntas:
        r = responder(pregunta, buscador, series_db)
        registrar(r)
        i, p = r.interpretacion, r.paquete
        print("=" * 100)
        print(f"PREGUNTA: {pregunta}")
        print(f"TIPO: {i.tipo}" + (f" ({i.fuera_de_alcance})" if i.fuera_de_alcance else "")
              + (f" | {len(p.documentos)} documentos, {len(p.cifras)} cifras" if p else ""))
        if ver_evidencias and p and not p.abstencion:
            print("-" * 40 + " EVIDENCIAS\n" + texto_evidencias(p))
        print("-" * 40 + " RESPUESTA\n" + r.texto)
        if r.redaccion and r.redaccion.partes_sin_respuesta:
            print(f"\nSin responder: {'; '.join(r.redaccion.partes_sin_respuesta)}")
        if r.redaccion and r.redaccion.premisa_corregida:
            print(f"Premisa corregida: {r.redaccion.premisa_corregida}")
        if r.avisos:
            print(f"AVISOS: {' | '.join(r.avisos)}")
        tiempos = ", ".join(f"{k} {v:.1f} s" for k, v in r.tiempos.items())
        print(f"\n[{tiempos} | coste {r.coste_usd * 100:.2f} céntimos]")
    series_db.cerrar()


if __name__ == "__main__":
    main()
