"""Ingesta de documentos: python -m src.ingesta

Recorre las fuentes de tipo «documento» del inventario, verifica cada fichero
(existencia y sha256), extrae, limpia y fragmenta su texto, y escribe todos los
fragmentos en data/generado/fragmentos.jsonl (una línea JSON por fragmento).
"""

import json
import sys

from src.config import FRAGMENTOS_JSONL
from src.ingesta.fragmentacion import fragmentar
from src.ingesta.lectores import leer
from src.ingesta.limpieza import limpiar
from src.inventario import ErrorInventario, cargar_inventario, ficheros_sin_registrar, verificar

TIPO_BLOQUE = {"pdf": "pagina", "txt": "parrafo"}


def main() -> int:
    fuentes = cargar_inventario()
    for ruta in ficheros_sin_registrar(fuentes):
        print(f"AVISO: {ruta.name} no está en el inventario y se ignora.")

    documentos = [f for f in fuentes if f.tipo == "documento"]
    todos = []
    errores = 0
    print(f"{'fuente_id':<36} {'bloques':>7} {'vacíos':>6} {'fragm.':>6} {'palabras':>9}")
    for fuente in documentos:
        try:
            ruta = verificar(fuente)
        except ErrorInventario as error:
            print(f"ERROR: {error}")
            errores += 1
            continue
        bloques = limpiar(leer(ruta, fuente.formato), fuente.formato)
        vacios = sum(1 for _, texto in bloques if not texto.strip())
        fragmentos = fragmentar(fuente.fuente_id, bloques, TIPO_BLOQUE[fuente.formato])
        todos.extend(fragmentos)
        palabras = sum(f.n_palabras for f in fragmentos)
        print(f"{fuente.fuente_id:<36} {len(bloques):>7} {vacios:>6} {len(fragmentos):>6} {palabras:>9}")

    FRAGMENTOS_JSONL.parent.mkdir(parents=True, exist_ok=True)
    with FRAGMENTOS_JSONL.open("w", encoding="utf-8", newline="\n") as salida:
        for fragmento in todos:
            salida.write(json.dumps(fragmento.a_dict(), ensure_ascii=False) + "\n")
    print(f"\n{len(todos)} fragmentos de {len(documentos) - errores} documentos → {FRAGMENTOS_JSONL}")
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
