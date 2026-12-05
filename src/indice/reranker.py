"""Reordenación de candidatos con un cross-encoder (reranker).

bge-m3 compara vectores calculados por separado para la pregunta y el fragmento.
El reranker lee los dos textos juntos, así que juzga mejor si el fragmento
responde a la pregunta. Es más lento, por eso solo se aplica a los candidatos
que ya trajo bge-m3. Su puntuación va de 0 (no relevante) a 1 (relevante).
"""

import torch
from sentence_transformers import CrossEncoder

from src.config import RERANKER


class Reranker:
    def __init__(self, nombre_hf: str = RERANKER, max_tokens: int = 1024, dispositivo: str | None = None):
        dispositivo = dispositivo or ("cuda" if torch.cuda.is_available() else "cpu")
        self.nombre_hf = nombre_hf
        self.modelo = CrossEncoder(nombre_hf, device=dispositivo, max_length=max_tokens)
        if dispositivo == "cuda":
            self.modelo.half()  # media precisión, como el modelo de embeddings

    def puntuar(self, pregunta: str, textos: list[str]) -> list[float]:
        if not textos:
            return []
        return [float(p) for p in self.modelo.predict([(pregunta, t) for t in textos], batch_size=16)]
