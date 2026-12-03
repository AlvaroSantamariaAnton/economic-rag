"""Búsqueda por similitud sobre la colección Chroma de un modelo."""

from dataclasses import dataclass

from src.config import TOP_K
from src.indice.indexar import cliente, nombre_coleccion
from src.indice.modelos import ModeloEmbeddings


@dataclass
class Resultado:
    fragmento_id: str
    fuente_id: str
    texto: str
    puntuacion: float  # similitud coseno: 1 = idéntico, 0 = sin relación
    metadatos: dict

    @property
    def ubicacion(self) -> str:
        m = self.metadatos
        partes = [f"sección «{m['seccion']}»"] if m.get("seccion") else []
        for tipo, etiqueta in (("pagina", "pág."), ("parrafo", "párr.")):
            if f"{tipo}_inicio" in m:
                ini, fin = m[f"{tipo}_inicio"], m[f"{tipo}_fin"]
                partes.append(f"{etiqueta} {ini}" if ini == fin else f"{etiqueta} {ini}–{fin}")
                break
        return ", ".join(partes)


class Buscador:
    """Carga una vez el modelo y la colección; después responde búsquedas."""

    def __init__(self, modelo: ModeloEmbeddings):
        self.modelo = modelo
        self.st = modelo.cargar()
        self.coleccion = cliente().get_collection(nombre_coleccion(modelo))

    def buscar(self, pregunta: str, k: int = TOP_K) -> list[Resultado]:
        vector = self.modelo.codificar_preguntas(self.st, [pregunta])
        r = self.coleccion.query(
            query_embeddings=vector.tolist(), n_results=k, include=["documents", "metadatas", "distances"]
        )
        return [
            Resultado(fid, meta["fuente_id"], doc, 1.0 - dist, meta)
            for fid, doc, meta, dist in zip(r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0])
        ]
