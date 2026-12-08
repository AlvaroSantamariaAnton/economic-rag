"""Evalúa la consulta completa (interpretar → evidencias → redactar) con las preguntas «dev».

Uso: python -m src.evaluacion.respuestas --etiqueta v1 [--ids C01 A04 ...]
     python -m src.evaluacion.respuestas --etiqueta ensayo1 --fichero evaluacion/ensayo.txt
     python -m src.evaluacion.respuestas --etiqueta test1 --conjunto test   (una sola vez, al final)

Con --fichero se evalúan preguntas sueltas de un fichero de texto (una por línea; las
líneas vacías y las que empiezan por # se ignoran), identificadas como E01, E02…
No tienen comportamiento esperado: no se comprueba la abstención y se revisan a mano.

Comprobaciones automáticas:
- Abstención: deben abstenerse las preguntas de abstención sin fuentes relevantes
  (fuera de tema, actualidad, dato inexistente…) y responder todas las demás. Las de
  premisa falsa o abstención parcial (A04, A06) tienen fuentes y deben responder.
- Avisos del código: citas inexistentes, respuestas sin citas y cifras que no aparecen
  en las evidencias.
La calidad del contenido (si la respuesta es correcta y completa) se revisa a mano
en el informe Markdown, que muestra cada pregunta con su respuesta y sus evidencias.

Salidas en evaluacion/resultados/ (nunca se sobrescriben):
- respuestas_<etiqueta>.csv: una fila por pregunta con métricas.
- respuestas_<etiqueta>.md:  informe para revisar las respuestas.
Coste aproximado con 35 preguntas: 15-20 céntimos de dólar.
"""

import argparse
import statistics
from pathlib import Path

from src.config import MODELO_LLM
from src.consulta.evidencias import consultas_documentales, texto_evidencias
from src.consulta.responder import responder
from src.evaluacion.recuperacion import RESULTADOS, cargar_preguntas, escribir
from src.indice.buscar import Buscador
from src.indice.modelos import obtener
from src.series.consultas import ConsultaSeries


ENSAYO = "Ensayo"


def debe_abstenerse(p: dict) -> bool:
    return p["tipo"] == "Abstención" and not p["fuentes_relevantes"]


def cargar_fichero(ruta: Path) -> list[dict]:
    """Preguntas sueltas de un fichero de texto, sin comportamiento esperado."""
    lineas = [l.strip() for l in ruta.read_text(encoding="utf-8-sig").splitlines()]
    preguntas = [l for l in lineas if l and not l.startswith("#")]
    return [dict(id=f"E{i:02d}", tipo=ENSAYO, pregunta=q, comportamiento_esperado="", fuentes_relevantes="")
            for i, q in enumerate(preguntas, 1)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--etiqueta", required=True, help="nombre de esta ejecución, p. ej. v1")
    parser.add_argument("--ids", nargs="+", help="evaluar solo estas preguntas")
    parser.add_argument("--fichero", type=Path, help="evaluar las preguntas de este fichero de texto")
    parser.add_argument("--conjunto", choices=["dev", "test"], default="dev",
                        help="conjunto del CSV de preguntas (por defecto, dev)")
    args = parser.parse_args()

    rutas = [RESULTADOS / f"respuestas_{args.etiqueta}.{ext}" for ext in ("csv", "md")]
    if existentes := [r.name for r in rutas if r.exists()]:
        parser.error(f"ya existen {', '.join(existentes)}; usa otra etiqueta")

    origen = cargar_fichero(args.fichero) if args.fichero else cargar_preguntas(args.conjunto)
    preguntas = [p for p in origen if not args.ids or p["id"] in args.ids]
    buscador = Buscador(obtener("bge-m3"))
    series_db = ConsultaSeries()
    filas, informe = [], [f"# Evaluación de respuestas «{args.etiqueta}» ({MODELO_LLM})\n"]
    for p in preguntas:
        r = responder(p["pregunta"], buscador, series_db)
        ensayo = p["tipo"] == ENSAYO
        esperado = debe_abstenerse(p)
        paquete = r.paquete
        fila = {
            "id": p["id"], "tipo_pregunta": p["tipo"], "pregunta": p["pregunta"],
            "tipo_interpretado": r.interpretacion.tipo,
            "abstencion_esperada": "" if ensayo else int(esperado), "abstencion": int(r.abstencion),
            "acierto_abstencion": "" if ensayo else int(esperado == r.abstencion),
            "motivo_abstencion": r.motivo_abstencion or "",
            "documentos": len(paquete.documentos) if paquete else 0,
            "cifras": len(paquete.cifras) if paquete else 0,
            "no_disponibles": " | ".join(paquete.no_disponibles) if paquete else "",
            "partes_sin_respuesta": " | ".join(r.redaccion.partes_sin_respuesta) if r.redaccion else "",
            "premisa_corregida": (r.redaccion.premisa_corregida or "") if r.redaccion else "",
            "avisos": " | ".join(r.avisos),
            # Búsquedas documentales realmente hechas (con una sola parte, la pregunta original).
            "busquedas": " || ".join(consultas_documentales(r.interpretacion))
            if r.interpretacion.tipo in ("cualitativa", "mixta") else "",
            "respuesta": r.texto,
            "comportamiento_esperado": p["comportamiento_esperado"],
            **{f"s_{k}": round(v, 2) for k, v in r.tiempos.items()},
            "coste_usd": round(r.coste_usd, 5),
        }
        filas.append(fila)
        marca = "-" if ensayo else ("ok" if fila["acierto_abstencion"] else "FALLO")
        print(f"{p['id']:4} {marca:5} {'abstención' if r.abstencion else 'responde':10} "
              f"D{fila['documentos']} N{fila['cifras']} {r.tiempos['total']:5.1f} s"
              + (f"  avisos: {fila['avisos']}" if r.avisos else ""))

        informe += [
            f"## {p['id']} ({p['tipo']}): {p['pregunta']}\n",
            f"- **Esperado:** {p['comportamiento_esperado']}",
            f"- **Interpretación:** {r.interpretacion.tipo}"
            + (f" ({r.interpretacion.fuera_de_alcance})" if r.interpretacion.fuera_de_alcance else "")
            + f"; {fila['documentos']} documentos, {fila['cifras']} cifras; {r.tiempos['total']:.1f} s",
        ]
        if fila["busquedas"]:
            informe.append("- **Búsquedas:** " + "; ".join(f"«{b}»" for b in fila["busquedas"].split(" || ")))
        if fila["avisos"]:
            informe.append(f"- **Avisos:** {fila['avisos']}")
        if fila["premisa_corregida"]:
            informe.append(f"- **Premisa corregida:** {fila['premisa_corregida']}")
        if fila["partes_sin_respuesta"]:
            informe.append(f"- **Sin responder:** {fila['partes_sin_respuesta']}")
        informe.append(f"\n**Respuesta**\n\n{r.texto}\n")
        if paquete and not paquete.abstencion:
            informe.append("<details><summary>Evidencias</summary>\n\n```\n" + texto_evidencias(paquete)
                           + "\n```\n</details>\n")
    series_db.cerrar()

    RESULTADOS.mkdir(parents=True, exist_ok=True)
    escribir(rutas[0], filas)
    rutas[1].write_text("\n".join(informe), encoding="utf-8")
    totales = [f["s_total"] for f in filas]
    comprobables = [f for f in filas if f["acierto_abstencion"] != ""]
    print({
        "modelo": MODELO_LLM, "preguntas": len(filas),
        "acierto_abstencion": f"{sum(f['acierto_abstencion'] for f in comprobables)}/{len(comprobables)}",
        "abstenciones": sum(f["abstencion"] for f in filas),
        "con_avisos": sum(bool(f["avisos"]) for f in filas),
        "latencia_mediana_s": round(statistics.median(totales), 1),
        "latencia_max_s": round(max(totales), 1),
        "coste_total_usd": round(sum(f["coste_usd"] for f in filas), 4),
    })
    print(f"Resultados en {rutas[0]} y {rutas[1].name}")


if __name__ == "__main__":
    main()
