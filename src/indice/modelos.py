"""Catálogo de modelos de embeddings candidatos (decisión D6).

Cada modelo indica cómo se codifican las preguntas y los documentos: algunos
modelos esperan una instrucción delante de la pregunta y nada delante del
documento. Usar el formato equivocado empeora la recuperación sin dar error.
"""

from dataclasses import dataclass

import torch
from sentence_transformers import SentenceTransformer

INSTRUCCION = "Given a question about economic history, retrieve passages that help answer it"


@dataclass(frozen=True)
class ModeloEmbeddings:
    alias: str
    nombre_hf: str
    max_tokens: int
    # Formato de la pregunta: texto con «{pregunta}» o None para usar prompt_name.
    plantilla_pregunta: str = "{pregunta}"
    prompt_name_pregunta: str | None = None

    def cargar(self, dispositivo: str | None = None) -> SentenceTransformer:
        dispositivo = dispositivo or ("cuda" if torch.cuda.is_available() else "cpu")
        modelo = SentenceTransformer(self.nombre_hf, device=dispositivo)
        modelo.max_seq_length = self.max_tokens
        if dispositivo == "cuda":
            modelo.half()  # media precisión: la mitad de VRAM, resultados prácticamente iguales
        return modelo

    def codificar_preguntas(self, modelo: SentenceTransformer, preguntas: list[str]):
        textos = [self.plantilla_pregunta.format(pregunta=p) for p in preguntas]
        return modelo.encode(
            textos, prompt_name=self.prompt_name_pregunta, normalize_embeddings=True, convert_to_numpy=True
        )

    def codificar_documentos(self, modelo: SentenceTransformer, textos: list[str], lote: int = 32):
        return modelo.encode(
            textos, batch_size=lote, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=True
        )


MODELOS = {
    m.alias: m
    for m in [
        # Línea base: el modelo del ejemplo docente. Límite de 128 tokens.
        ModeloEmbeddings("minilm", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", 128),
        ModeloEmbeddings(
            "e5", "intfloat/multilingual-e5-large-instruct", 512,
            plantilla_pregunta=f"Instruct: {INSTRUCCION}\nQuery: {{pregunta}}",
        ),
        # Admite 8192 tokens; 1024 basta para nuestros fragmentos y ahorra memoria.
        ModeloEmbeddings("bge-m3", "BAAI/bge-m3", 1024),
        # Usa el prompt «query» definido en el propio modelo.
        ModeloEmbeddings("qwen3", "Qwen/Qwen3-Embedding-0.6B", 1024, prompt_name_pregunta="query"),
    ]
}


def obtener(alias: str) -> ModeloEmbeddings:
    try:
        return MODELOS[alias]
    except KeyError:
        raise ValueError(f"Modelo desconocido: {alias}. Disponibles: {', '.join(MODELOS)}") from None
