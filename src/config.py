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
# Fragmentos máximos que llegan al LLM cuando la pregunta tiene varias partes y se hace una
# búsqueda por cada una (con una sola parte se usan TOP_K).
MAX_DOCUMENTOS = 8
# Umbral PROVISIONAL de la puntuación del reranker (0-1). Los fragmentos por debajo se
# descartan antes de llegar al LLM. No decide por sí solo la abstención: si no queda
# ningún fragmento ni hay series aplicables, la respuesta es la abstención.
# Elegido con 35 preguntas dev (ver docs/arquitectura.md, sección 3.2); se revisará
# al probar la consulta completa.
UMBRAL_RERANKER = 0.5

# LLM (decisión D11): API de OpenAI. La clave se lee de OPENAI_API_KEY en el fichero
# .env de la raíz, que está excluido de git.
MODELO_LLM = "gpt-5.4-mini"
ENV = RAIZ / ".env"

# Fragmentación (decisión D5). Se ajustará junto con el modelo de embeddings (D6):
# el fragmento no debe superar el límite de tokens del modelo.
PALABRAS_POR_FRAGMENTO = 250
PALABRAS_SOLAPAMIENTO = 50
# Fragmentos más cortos se descartan (portadas, índices, páginas casi vacías).
PALABRAS_MINIMAS_FRAGMENTO = 30
