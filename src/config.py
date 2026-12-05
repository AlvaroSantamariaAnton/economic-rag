"""Rutas y parámetros compartidos por todo el proyecto."""

from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DATA = RAIZ / "data"
INVENTARIO = DATA / "fuentes.csv"
RAW = DATA / "raw"
GENERADO = DATA / "generado"
FRAGMENTOS_JSONL = GENERADO / "fragmentos.jsonl"
CHROMA_DIR = GENERADO / "chroma"
SERIES_SQLITE = GENERADO / "series.sqlite"

# Recuperación
TOP_K = 5
# Reranker (en evaluación): bge-m3 trae CANDIDATOS_RERANKER fragmentos, el reranker
# los reordena leyendo pregunta y fragmento juntos, y se quedan los TOP_K mejores.
RERANKER = "BAAI/bge-reranker-v2-m3"
CANDIDATOS_RERANKER = 30
# Máximo de fragmentos de una misma fuente en el resultado, para que un solo
# documento no ocupe todos los puestos.
MAX_POR_FUENTE = 2

# Fragmentación (decisión D5). Se ajustará junto con el modelo de embeddings (D6):
# el fragmento no debe superar el límite de tokens del modelo.
PALABRAS_POR_FRAGMENTO = 250
PALABRAS_SOLAPAMIENTO = 50
# Fragmentos más cortos se descartan (portadas, índices, páginas casi vacías).
PALABRAS_MINIMAS_FRAGMENTO = 30
