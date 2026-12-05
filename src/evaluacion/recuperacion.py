"""Compara modelos de embeddings en la recuperación de documentos (decisión D6).

Uso: python -m src.evaluacion.recuperacion --etiqueta bge-m3_63docs [--modelos minilm e5 bge-m3 qwen3]

Solo usa las preguntas del conjunto «dev». Para las que tienen fuentes_relevantes:
- Hit@K:    ¿aparece al menos una fuente relevante entre los K primeros fragmentos?
- Recall@K: proporción de fuentes relevantes que aparecen entre los K primeros.
- MRR:      1 / posición del primer fragmento de una fuente relevante (0 si no aparece en 10).
Para las preguntas de abstención se registra la puntuación del mejor fragmento,
que servirá para fijar el umbral de abstención.

Resultados en evaluacion/resultados/: recuperacion_resumen_<etiqueta>.csv (por modelo) y
recuperacion_detalle_<etiqueta>.csv (por pregunta). Cada ejecución lleva su etiqueta y
nunca sobrescribe una anterior, para conservar las comparaciones que respaldan decisiones
(p. ej. «d6_18docs», la comparativa de modelos de la decisión D6).
"""

import argparse
import csv
import gc
import statistics
import time
from pathlib import Path

import torch

from src.config import RAIZ, TOP_K
from src.indice.buscar import Buscador
from src.indice.indexar import indexar
from src.indice.modelos import MODELOS, obtener

PREGUNTAS = RAIZ / "evaluacion" / "preguntas_validacion.csv"
RESULTADOS = RAIZ / "evaluacion" / "resultados"
K_MRR = 10


def cargar_preguntas() -> list[dict]:
    with PREGUNTAS.open(encoding="utf-8-sig", newline="") as f:
        return [p for p in csv.DictReader(f, delimiter=";") if p["conjunto"] == "dev"]


def metricas(fuentes_recuperadas: list[str], relevantes: set[str], k: int) -> tuple[float, float, float]:
    primeras = set(fuentes_recuperadas[:k])
    hit = float(bool(primeras & relevantes))
    recall = len(primeras & relevantes) / len(relevantes)
    rr = next((1 / i for i, f in enumerate(fuentes_recuperadas[:K_MRR], 1) if f in relevantes), 0.0)
    return hit, recall, rr


def evaluar_modelo(alias: str, preguntas: list[dict]) -> tuple[dict, list[dict]]:
    modelo = obtener(alias)
    info = indexar(modelo)
    buscador = Buscador(modelo)
    buscador.buscar("calentamiento")  # la primera búsqueda incluye inicializaciones; no se mide

    detalle, latencias = [], []
    for p in preguntas:
        inicio = time.perf_counter()
        resultados = buscador.buscar(p["pregunta"], k=K_MRR)
        latencias.append(time.perf_counter() - inicio)
        fuentes = [r.fuente_id for r in resultados]
        relevantes = {f for f in p["fuentes_relevantes"].split(";") if f}
        fila = {
            "modelo": alias, "id": p["id"], "tipo": p["tipo"],
            "puntuacion_top1": round(resultados[0].puntuacion, 4),
            "top5": " | ".join(f"{r.fuente_id} ({r.ubicacion}; {r.puntuacion:.3f})" for r in resultados[:TOP_K]),
            "fuentes_relevantes": p["fuentes_relevantes"],
        }
        if relevantes:
            fila["hit"], fila["recall"], fila["rr"] = metricas(fuentes, relevantes, TOP_K)
        detalle.append(fila)

    etiquetadas = [d for d in detalle if "hit" in d]
    abstencion = [d for d in detalle if d["tipo"] == "Abstención"]
    resumen = {
        "modelo": alias,
        "nombre_hf": modelo.nombre_hf,
        f"hit@{TOP_K}": round(statistics.mean(d["hit"] for d in etiquetadas), 3),
        f"recall@{TOP_K}": round(statistics.mean(d["recall"] for d in etiquetadas), 3),
        "mrr": round(statistics.mean(d["rr"] for d in etiquetadas), 3),
        "top1_media_etiquetadas": round(statistics.mean(d["puntuacion_top1"] for d in etiquetadas), 3),
        "top1_min_etiquetadas": round(min(d["puntuacion_top1"] for d in etiquetadas), 3),
        "top1_max_abstencion": round(max(d["puntuacion_top1"] for d in abstencion), 3) if abstencion else "",
        "latencia_busqueda_ms": round(1000 * statistics.median(latencias), 1),
        "indexacion_s": info.get("codificacion_s", "reutilizado"),
        "vram_pico_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2) if torch.cuda.is_available() else "",
    }
    del buscador
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
    return resumen, detalle


def escribir(ruta: Path, filas: list[dict]) -> None:
    columnas = list(dict.fromkeys(c for f in filas for c in f))
    with ruta.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas, delimiter=";", lineterminator="\n")
        w.writeheader()
        w.writerows(filas)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modelos", nargs="+", choices=list(MODELOS), default=list(MODELOS))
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
        resumen, detalle = evaluar_modelo(alias, preguntas)
        print(resumen)
        resumenes.append(resumen)
        detalles.extend(detalle)

    RESULTADOS.mkdir(parents=True, exist_ok=True)
    escribir(rutas[0], resumenes)
    escribir(rutas[1], detalles)
    print(f"\nResultados en {rutas[0]} y {rutas[1].name}")


if __name__ == "__main__":
    main()
