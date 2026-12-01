"""Limpieza del texto extraído, sin alterar su significado.

Problemas observados en el corpus y cómo se tratan:
- Cabeceras y pies repetidos en cada página (p. ej. «BANCO DE ESPAÑA 36 INFORME
  ANUAL, 2009»): se eliminan las líneas del borde de página que se repiten.
- Palabras partidas a final de línea («ries-␤go», guion blando U+00AD): se unen.
- Restos de gráficos (ejes «40 30 20 10 1970 1972…»): se eliminan las líneas
  formadas casi solo por números.
- Caracteres mal codificados por la fuente del PDF (FDIC: «1970Œ1988»): se sustituyen.
Los errores de OCR (p. ej. en el PDF del BOE) no se corrigen.
"""

import re
from collections import Counter

from src.ingesta.lectores import Bloque

# Sustituciones de glifos mal mapeados observados en PDF antiguos.
SUSTITUCIONES = {
    "Œ": "–",
    "™": "’",
    "Š": "—",
    "ﬁ": "fi",
    "ﬂ": "fl",
    " ": " ",
}

LINEAS_BORDE = 3  # líneas al principio y al final de página donde buscar cabeceras/pies
# Proporción mínima de páginas en las que se repite la línea. Es baja porque algunas
# cabeceras incluyen el título del capítulo y cada variante solo cubre ese capítulo.
UMBRAL_REPETICION = 0.05
REPETICIONES_MINIMAS = 3
PAGINAS_MINIMAS_CABECERA = 4
UMBRAL_NUMERICO = 0.7  # proporción de elementos numéricos para considerar «línea de gráfico»


def normalizar_caracteres(texto: str) -> str:
    for malo, bueno in SUSTITUCIONES.items():
        texto = texto.replace(malo, bueno)
    return texto


def unir_guiones(texto: str) -> str:
    """Une palabras partidas al final de línea: «ries-\\ngo» → «riesgo»."""
    texto = re.sub(r"­\s*\n?\s*", "", texto)  # guion blando: siempre es corte
    return re.sub(r"(?<=[^\W\d_])-[ \t]*\n[ \t]*(?=[a-záéíóúüñ])", "", texto)


def _clave_linea(linea: str) -> str:
    """Normaliza una línea para comparar cabeceras que solo cambian en el número de página."""
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", linea)).strip().lower()


def quitar_cabeceras(bloques: list[Bloque]) -> list[Bloque]:
    """Elimina líneas del borde de página que se repiten en muchas páginas."""
    if len(bloques) < PAGINAS_MINIMAS_CABECERA:
        return bloques
    conteo: Counter[str] = Counter()
    for _, texto in bloques:
        lineas = [l for l in texto.splitlines() if l.strip()]
        borde = lineas[:LINEAS_BORDE] + lineas[-LINEAS_BORDE:]
        conteo.update({_clave_linea(l) for l in borde})
    minimo = max(REPETICIONES_MINIMAS, int(UMBRAL_REPETICION * len(bloques)))
    # Una línea que termina como una frase («.», «?», «!») es contenido, no cabecera.
    repetidas = {
        clave for clave, n in conteo.items()
        if n >= minimo and clave not in {"", "#"} and not clave.endswith((".", "?", "!"))
    }

    limpios = []
    for numero, texto in bloques:
        lineas = [l for l in texto.splitlines() if l.strip()]
        n = len(lineas)
        conservadas = [
            l for i, l in enumerate(lineas)
            if not ((i < LINEAS_BORDE or i >= n - LINEAS_BORDE) and _clave_linea(l) in repetidas)
        ]
        limpios.append((numero, "\n".join(conservadas)))
    return limpios


def _es_linea_numerica(linea: str) -> bool:
    elementos = linea.split()
    if not elementos:
        return False
    numericos = sum(bool(re.fullmatch(r"[-–+]?[\d.,%$€]+", e)) for e in elementos)
    return numericos / len(elementos) >= UMBRAL_NUMERICO


def quitar_lineas_numericas(texto: str) -> str:
    return "\n".join(l for l in texto.splitlines() if not _es_linea_numerica(l))


def limpiar(bloques: list[Bloque], formato: str) -> list[Bloque]:
    bloques = [(n, normalizar_caracteres(t)) for n, t in bloques]
    if formato == "pdf":  # en TXT cada bloque es un párrafo, no una página con cabecera
        bloques = quitar_cabeceras(bloques)
    return [(n, quitar_lineas_numericas(unir_guiones(t))) for n, t in bloques]
