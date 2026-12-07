"""Búsqueda sobre la colección Chroma de un modelo.

Configuración adoptada (decisión D7): bge-m3 trae los CANDIDATOS_RERANKER fragmentos
más parecidos, el reranker los reordena y cada fuente aporta como mucho
MAX_POR_FUENTE fragmentos. La evaluación puede desactivar cada paso para comparar.
"""

from dataclasses import dataclass

from src.config import CANDIDATOS_RERANKER, MAX_POR_FUENTE, TOP_K
from src.indice.indexar import cliente, nombre_coleccion
from src.indice.modelos import ModeloEmbeddings
from src.indice.reranker import Reranker


@dataclass
class Resultado:
    fragmento_id: str
    fuente_id: str
    texto: str
    puntuacion: float  # similitud coseno: 1 = idéntico, 0 = sin relación
    metadatos: dict
    puntuacion_reranker: float | None = None  # 0-1; None si no se usó reranker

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


def limitar_por_fuente(resultados: list[Resultado], maximo: int) -> list[Resultado]:
    """Conserva el orden y descarta los fragmentos de una fuente que ya tiene «maximo»."""
    vistos: dict[str, int] = {}
    salida = []
    for r in resultados:
        if vistos.get(r.fuente_id, 0) < maximo:
            vistos[r.fuente_id] = vistos.get(r.fuente_id, 0) + 1
            salida.append(r)
    return salida


def combinar(listas: list[list[Resultado]], maximo: int, max_por_fuente: int | None = MAX_POR_FUENTE) -> list[Resultado]:
    """Une los resultados de varias búsquedas alternándolas por posición.

    Así los primeros puestos incluyen el mejor fragmento de cada búsqueda, en vez de
    que la primera ocupe todo. Sin fragmentos repetidos y con el límite por fuente.
    """
    salida, vistos, por_fuente = [], set(), {}
    for posicion in range(max((len(lista) for lista in listas), default=0)):
        for lista in listas:
            if posicion >= len(lista):
                continue
            r = lista[posicion]
            if r.fragmento_id in vistos:
                continue
            if max_por_fuente is not None and por_fuente.get(r.fuente_id, 0) >= max_por_fuente:
                continue
            vistos.add(r.fragmento_id)
            por_fuente[r.fuente_id] = por_fuente.get(r.fuente_id, 0) + 1
            salida.append(r)
            if len(salida) == maximo:
                return salida
    return salida


class Buscador:
    """Carga una vez el modelo, la colección y (por defecto) el reranker."""

    def __init__(self, modelo: ModeloEmbeddings, con_reranker: bool = True):
        self.modelo = modelo
        self.st = modelo.cargar()
        self.coleccion = cliente().get_collection(nombre_coleccion(modelo))
        self.reranker = Reranker() if con_reranker else None

    def _vecinos(self, pregunta: str, n: int) -> list[Resultado]:
        vector = self.modelo.codificar_preguntas(self.st, [pregunta])
        r = self.coleccion.query(
            query_embeddings=vector.tolist(), n_results=n, include=["documents", "metadatas", "distances"]
        )
        return [
            Resultado(fid, meta["fuente_id"], doc, 1.0 - dist, meta)
            for fid, doc, meta, dist in zip(r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0])
        ]

    def buscar(
        self,
        pregunta: str,
        k: int = TOP_K,
        usar_reranker: bool | None = None,
        max_por_fuente: int | None = MAX_POR_FUENTE,
    ) -> list[Resultado]:
        """usar_reranker=None: se usa si el buscador lo cargó. max_por_fuente=None: sin límite."""
        if usar_reranker is None:
            usar_reranker = self.reranker is not None
        # Con reranker o con límite por fuente hacen falta más candidatos que k.
        ampliar = usar_reranker or max_por_fuente is not None
        resultados = self._vecinos(pregunta, max(k, CANDIDATOS_RERANKER) if ampliar else k)
        if usar_reranker:
            if self.reranker is None:
                raise ValueError("Este buscador se creó sin reranker")
            puntos = self.reranker.puntuar(pregunta, [r.texto for r in resultados])
            for r, p in zip(resultados, puntos):
                r.puntuacion_reranker = p
            resultados.sort(key=lambda r: r.puntuacion_reranker, reverse=True)
        if max_por_fuente is not None:
            resultados = limitar_por_fuente(resultados, max_por_fuente)
        return resultados[:k]
