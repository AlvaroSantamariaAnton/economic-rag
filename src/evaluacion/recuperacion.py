"""Evalúa la recuperación de documentos: modelos de embeddings (decisión D6) y variantes
de búsqueda (reranker y límite de fragmentos por fuente).

Uso: python -m src.evaluacion.recuperacion --etiqueta bge-m3_63docs
         [--modelos minilm e5 bge-m3 qwen3] [--variantes base limite reranker reranker+limite subpreguntas]

Variantes:
- base:            los K fragmentos más parecidos según el modelo de embeddings.
- limite:          como base, pero cada fuente aporta como mucho MAX_POR_FUENTE fragmentos.
- reranker:        el reranker reordena los CANDIDATOS_RERANKER primeros de base.
- reranker+limite: reranker y después el límite por fuente.
- subpreguntas:    como reranker+limite, pero si la interpretación (LLM) separa la pregunta en
                   varias partes documentales, se hace una búsqueda por parte y se combinan.
                   Llama a OpenAI una vez por pregunta (unos 10 céntimos con 35 preguntas).

Solo usa las preguntas del conjunto «dev». Para las que tienen fuentes_relevantes:
- Hit@K:    ¿aparece al menos una fuente relevante entre los K primeros fragmentos?
- Recall@K: proporción de fuentes relevantes que aparecen entre los K primeros.
- MRR:      1 / posición del primer fragmento de una fuente relevante (0 si no aparece en 10).
Para estudiar el umbral de abstención se registra la puntuación del mejor fragmento
(similitud coseno o, con reranker, la puntuación del reranker; columna «escala»).
«top1_max_fuera_de_corpus» solo mira las preguntas de abstención sin fuentes relevantes
(fuera de tema o dato inexistente), que son las que de verdad debe rechazar el umbral;
«top1_max_abstencion» incluye además las de premisa falsa.

Resultados en evaluacion/resultados/: recuperacion_resumen_<etiqueta>.csv (por modelo y
variante) y recuperacion_detalle_<etiqueta>.csv (por pregunta). Cada ejecución lleva su
etiqueta y nunca sobrescribe una anterior, para conservar las comparaciones que respaldan
decisiones (p. ej. «d6_18docs», la comparativa de modelos de la decisión D6).
"""

import argparse
import csv
import gc
import statistics
import time
from pathlib import Path

import torch

from src.config import CANDIDATOS_RERANKER, MAX_POR_FUENTE, RAIZ, TOP_K
from src.indice.buscar import Buscador, Resultado
from src.indice.indexar import indexar
from src.indice.modelos import MODELOS, obtener
from src.consulta.evidencias import buscar_documentos, consultas_documentales
from src.llm.interpretar import interpretar

PREGUNTAS = RAIZ / "evaluacion" / "preguntas_validacion.csv"
RESULTADOS = RAIZ / "evaluacion" / "resultados"
K_MRR = 10
VARIANTES = {  # nombre: (usar_reranker, max_por_fuente, buscar_por_subpreguntas)
    "base": (False, None, False),
    "limite": (False, MAX_POR_FUENTE, False),
    "reranker": (True, None, False),
    "reranker+limite": (True, MAX_POR_FUENTE, False),
    "subpreguntas": (True, MAX_POR_FUENTE, True),
}


def cargar_preguntas(conjunto: str = "dev") -> list[dict]:
    with PREGUNTAS.open(encoding="utf-8-sig", newline="") as f:
        return [p for p in csv.DictReader(f, delimiter=";") if p["conjunto"] == conjunto]


def metricas(fuentes_recuperadas: list[str], relevantes: set[str], k: int) -> tuple[float, float, float]:
    primeras = set(fuentes_recuperadas[:k])
    hit = float(bool(primeras & relevantes))
    recall = len(primeras & relevantes) / len(relevantes)
    rr = next((1 / i for i, f in enumerate(fuentes_recuperadas[:K_MRR], 1) if f in relevantes), 0.0)
    return hit, recall, rr


def puntuacion(r: Resultado) -> float:
    return r.puntuacion_reranker if r.puntuacion_reranker is not None else r.puntuacion


def evaluar_variante(
    buscador: Buscador, alias: str, variante: str, preguntas: list[dict]
) -> tuple[dict, list[dict]]:
    usar_reranker, max_por_fuente, por_subpreguntas = VARIANTES[variante]
    buscador.buscar("calentamiento", usar_reranker=usar_reranker)  # inicializaciones; no se mide

    detalle, latencias = [], []
    for p in preguntas:
        busquedas = ""
        if por_subpreguntas:
            interp = interpretar(p["pregunta"])  # no cuenta en la latencia de búsqueda
            busquedas = " | ".join(consultas_documentales(interp))
            inicio = time.perf_counter()
            resultados, _ = buscar_documentos(buscador, interp, k=K_MRR, umbral=None)
        else:
            inicio = time.perf_counter()
            resultados = buscador.buscar(p["pregunta"], k=K_MRR, usar_reranker=usar_reranker,
                                         max_por_fuente=max_por_fuente)
        latencias.append(time.perf_counter() - inicio)
        fuentes = [r.fuente_id for r in resultados]
        relevantes = {f for f in p["fuentes_relevantes"].split(";") if f}
        fila = {
            "modelo": alias, "variante": variante, "id": p["id"], "tipo": p["tipo"],
            "puntuacion_top1": round(puntuacion(resultados[0]), 4),
            "top5": " | ".join(f"{r.fuente_id} ({r.ubicacion}; {puntuacion(r):.3f})" for r in resultados[:TOP_K]),
            "fuentes_relevantes": p["fuentes_relevantes"],
            **({"busquedas": busquedas} if por_subpreguntas else {}),
        }
        if relevantes:
            fila["hit"], fila["recall"], fila["rr"] = metricas(fuentes, relevantes, TOP_K)
        detalle.append(fila)

    etiquetadas = [d for d in detalle if "hit" in d]
    abstencion = [d for d in detalle if d["tipo"] == "Abstención"]
    fuera = [d for d in abstencion if not d["fuentes_relevantes"]]
    resumen = {
        "modelo": alias,
        "nombre_hf": buscador.modelo.nombre_hf,
        "variante": variante,
        "escala": "reranker" if usar_reranker else "coseno",
        f"hit@{TOP_K}": round(statistics.mean(d["hit"] for d in etiquetadas), 3),
        f"recall@{TOP_K}": round(statistics.mean(d["recall"] for d in etiquetadas), 3),
        "mrr": round(statistics.mean(d["rr"] for d in etiquetadas), 3),
        "top1_media_etiquetadas": round(statistics.mean(d["puntuacion_top1"] for d in etiquetadas), 3),
        "top1_min_etiquetadas": round(min(d["puntuacion_top1"] for d in etiquetadas), 3),
        "top1_max_abstencion": round(max(d["puntuacion_top1"] for d in abstencion), 3) if abstencion else "",
        "top1_max_fuera_de_corpus": round(max(d["puntuacion_top1"] for d in fuera), 3) if fuera else "",
        "latencia_busqueda_ms": round(1000 * statistics.median(latencias), 1),
    }
    return resumen, detalle


def evaluar_modelo(alias: str, variantes: list[str], preguntas: list[dict]) -> tuple[list[dict], list[dict]]:
    modelo = obtener(alias)
    info = indexar(modelo)
    buscador = Buscador(modelo, con_reranker=any(VARIANTES[v][0] for v in variantes))
    reranker = buscador.reranker

    resumenes, detalles = [], []
    for variante in variantes:
        resumen, detalle = evaluar_variante(buscador, alias, variante, preguntas)
        resumen["reranker"] = reranker.nombre_hf if VARIANTES[variante][0] else ""
        resumen["indexacion_s"] = info.get("codificacion_s", "reutilizado")
        print(resumen)
        resumenes.append(resumen)
        detalles.extend(detalle)

    # Pico de memoria de todo el modelo (y del reranker, si se cargó).
    vram = round(torch.cuda.max_memory_allocated() / 1e9, 2) if torch.cuda.is_available() else ""
    for r in resumenes:
        r["vram_pico_gb"] = vram
    del buscador, reranker
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
    return resumenes, detalles


def escribir(ruta: Path, filas: list[dict]) -> None:
    columnas = list(dict.fromkeys(c for f in filas for c in f))
    with ruta.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas, delimiter=";", lineterminator="\n")
        w.writeheader()
        w.writerows(filas)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modelos", nargs="+", choices=list(MODELOS), default=list(MODELOS))
    parser.add_argument("--variantes", nargs="+", choices=list(VARIANTES), default=["base"])
    parser.add_argument("--etiqueta", required=True,
                        help="nombre de esta ejecución en los ficheros de resultados, p. ej. bge-m3_63docs")
    args = parser.parse_args()

    rutas = [RESULTADOS / f"recuperacion_{tipo}_{args.etiqueta}.csv" for tipo in ("resumen", "detalle")]
    if existentes := [r.name for r in rutas if r.exists()]:
        parser.error(f"ya existen {', '.join(existentes)}; usa otra etiqueta")

    preguntas = cargar_preguntas()
    resumenes, detalles = [], []
    for alias in args.modelos:
        print(f"\n=== {alias} ===")
        resumen, detalle = evaluar_modelo(alias, args.variantes, preguntas)
        resumenes.extend(resumen)
        detalles.extend(detalle)

    RESULTADOS.mkdir(parents=True, exist_ok=True)
    escribir(rutas[0], resumenes)
    escribir(rutas[1], detalles)
    print(f"\nResultados en {rutas[0]} y {rutas[1].name}")
    print(f"(reranker sobre {CANDIDATOS_RERANKER} candidatos; límite de {MAX_POR_FUENTE} fragmentos por fuente)")


if __name__ == "__main__":
    main()
