"""Indexación: fragmentos.jsonl → embeddings → colección Chroma persistente.

Uso: python -m src.indice.indexar --modelo e5 [--forzar]

Cada modelo tiene su propia colección («fragmentos_<alias>»). Si los fragmentos
y el modelo no han cambiado desde la última indexación, se reutiliza el índice.
"""

import argparse
import hashlib
import json
import time

import chromadb

from src.config import CHROMA_DIR, FRAGMENTOS_JSONL
from src.indice.modelos import MODELOS, ModeloEmbeddings, obtener
from src.inventario import cargar_inventario

LOTE_CHROMA = 500


def nombre_coleccion(modelo: ModeloEmbeddings) -> str:
    return f"fragmentos_{modelo.alias.replace('-', '_')}"


def cliente() -> chromadb.ClientAPI:
    return chromadb.PersistentClient(path=str(CHROMA_DIR))


def leer_fragmentos() -> list[dict]:
    with FRAGMENTOS_JSONL.open(encoding="utf-8") as f:
        return [json.loads(linea) for linea in f]


def huella(modelo: ModeloEmbeddings) -> str:
    """Identifica el contenido indexado: fragmentos + modelo + límite de tokens."""
    h = hashlib.sha256(FRAGMENTOS_JSONL.read_bytes())
    h.update(f"{modelo.nombre_hf}|{modelo.max_tokens}".encode())
    return h.hexdigest()


def metadatos(fragmento: dict, inventario: dict) -> dict:
    """Metadatos para filtrar y citar. Chroma no admite valores None."""
    fuente = inventario[fragmento["fuente_id"]]
    datos = {
        "fuente_id": fragmento["fuente_id"],
        "idioma": fuente.idioma,
        "temas": fuente.temas,
        "n_palabras": fragmento["n_palabras"],
    }
    for campo in ("pagina_inicio", "pagina_fin", "parrafo_inicio", "parrafo_fin", "seccion"):
        if fragmento.get(campo) is not None:
            datos[campo] = fragmento[campo]
    return datos


def indexar(modelo: ModeloEmbeddings, forzar: bool = False) -> dict:
    """Crea o reutiliza la colección del modelo. Devuelve un resumen con tiempos."""
    huella_actual = huella(modelo)
    nombre = nombre_coleccion(modelo)
    db = cliente()
    existentes = {c.name for c in db.list_collections()}
    if nombre in existentes and not forzar:
        coleccion = db.get_collection(nombre)
        if (coleccion.metadata or {}).get("huella") == huella_actual:
            return {"modelo": modelo.alias, "reutilizado": True, "fragmentos": coleccion.count()}
    if nombre in existentes:
        db.delete_collection(nombre)

    fragmentos = leer_fragmentos()
    inventario = {f.fuente_id: f for f in cargar_inventario()}

    inicio = time.perf_counter()
    st = modelo.cargar()
    carga = time.perf_counter() - inicio
    inicio = time.perf_counter()
    vectores = modelo.codificar_documentos(st, [f["texto"] for f in fragmentos])
    codificacion = time.perf_counter() - inicio

    coleccion = db.create_collection(
        name=nombre,
        metadata={"huella": huella_actual, "modelo": modelo.nombre_hf},
        configuration={"hnsw": {"space": "cosine"}},
        embedding_function=None,
    )
    for i in range(0, len(fragmentos), LOTE_CHROMA):
        lote = fragmentos[i:i + LOTE_CHROMA]
        coleccion.add(
            ids=[f["fragmento_id"] for f in lote],
            embeddings=vectores[i:i + LOTE_CHROMA].tolist(),
            documents=[f["texto"] for f in lote],
            metadatas=[metadatos(f, inventario) for f in lote],
        )
    return {
        "modelo": modelo.alias, "reutilizado": False, "fragmentos": len(fragmentos),
        "dimension": int(vectores.shape[1]), "carga_s": round(carga, 1), "codificacion_s": round(codificacion, 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modelo", choices=list(MODELOS), required=True)
    parser.add_argument("--forzar", action="store_true", help="reindexar aunque nada haya cambiado")
    args = parser.parse_args()
    print(indexar(obtener(args.modelo), forzar=args.forzar))


if __name__ == "__main__":
    main()
