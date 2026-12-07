"""Evalúa la etapa de interpretación (LLM → JSON) con las preguntas del conjunto «dev».

Uso: python -m src.evaluacion.interpretacion --etiqueta gpt-5.4-mini_v1

Cada pregunta se envía tal cual, con las mismas instrucciones fijas. Se compara
el tipo devuelto con el tipo esperado en las preguntas cualitativas, cuantitativas
y mixtas. Las de abstención y trampa no tienen un tipo único correcto (una premisa
falsa se interpreta como cualitativa; un dato inexistente, como cuantitativa), así
que se revisan a mano en el detalle.

Coste aproximado de una ejecución con 35 preguntas: unos céntimos de dólar.
Resultados en evaluacion/resultados/interpretacion_<etiqueta>.csv; nunca se sobrescribe.
"""

import argparse
import csv
import json
import statistics

from src.config import MODELO_LLM
from src.evaluacion.recuperacion import RESULTADOS, cargar_preguntas, escribir
from src.llm.interpretar import interpretar

TIPO_ESPERADO = {"Cualitativa": "cualitativa", "Cuantitativa": "cuantitativa", "Mixta": "mixta"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--etiqueta", required=True, help="nombre de esta ejecución, p. ej. gpt-5.4-mini_v1")
    parser.add_argument("--ids", nargs="+", help="evaluar solo estas preguntas (p. ej. C01 N03)")
    args = parser.parse_args()

    ruta = RESULTADOS / f"interpretacion_{args.etiqueta}.csv"
    if ruta.exists():
        parser.error(f"ya existe {ruta.name}; usa otra etiqueta")

    preguntas = [p for p in cargar_preguntas() if not args.ids or p["id"] in args.ids]
    filas = []
    for p in preguntas:
        i = interpretar(p["pregunta"])
        r = i.llamada
        esperado = TIPO_ESPERADO.get(p["tipo"], "")
        fila = {
            "id": p["id"], "tipo_pregunta": p["tipo"], "pregunta": p["pregunta"],
            "tipo_esperado": esperado, "tipo": i.tipo,
            "acierto_tipo": int(i.tipo == esperado) if esperado else "",
            "fuera_de_alcance": i.fuera_de_alcance or "",
            "busquedas_documentales": " | ".join(i.busquedas_documentales),
            "consultas_series": json.dumps([c.__dict__ for c in i.consultas_series], ensure_ascii=False),
            "datos_no_disponibles": " | ".join(i.datos_no_disponibles),
            "avisos": " | ".join(i.avisos),
            "nota": i.nota,
            "comportamiento_esperado": p["comportamiento_esperado"],
            "modelo": r.modelo, "segundos": round(r.segundos, 2),
            "tokens_entrada": r.tokens_entrada, "tokens_cache": r.tokens_cache,
            "tokens_salida": r.tokens_salida, "tokens_razonamiento": r.tokens_razonamiento,
            "coste_usd": round(r.coste_usd, 6),
        }
        filas.append(fila)
        marca = {1: "ok", 0: "FALLO"}.get(fila["acierto_tipo"], "revisar")
        print(f"{p['id']:4} {marca:7} {i.tipo:16} {fila['fuera_de_alcance']:16} {r.segundos:5.1f} s"
              + (f"  avisos: {fila['avisos']}" if i.avisos else ""))

    RESULTADOS.mkdir(parents=True, exist_ok=True)
    escribir(ruta, filas)
    con_tipo = [f for f in filas if f["tipo_esperado"]]
    print({
        "modelo": MODELO_LLM,
        "preguntas": len(filas),
        "acierto_tipo": f"{sum(f['acierto_tipo'] for f in con_tipo)}/{len(con_tipo)}",
        "con_avisos": sum(bool(f["avisos"]) for f in filas),
        "latencia_mediana_s": round(statistics.median(f["segundos"] for f in filas), 2),
        "coste_total_usd": round(sum(f["coste_usd"] for f in filas), 4),
    })
    print(f"Detalle en {ruta}")


if __name__ == "__main__":
    main()
