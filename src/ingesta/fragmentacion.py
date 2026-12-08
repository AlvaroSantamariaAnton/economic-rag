"""Fragmentación en ventanas de palabras que respetan las frases.

Los fragmentos pueden cruzar bloques (páginas o párrafos) para no partir un
argumento en dos; cada fragmento registra el rango de bloques que abarca.

Los títulos de sección («## Título», en los textos de Wikipedia) no forman
parte del texto de los fragmentos: cada fragmento guarda en «seccion» el título
de la sección en la que empieza, para poder citarla.

En los PDF no hay marcas de título. Se toma como título de sección la primera
línea de una página cuando es corta y tiene forma de título (por ejemplo, el
nombre del país en las notas por país de la CEPAL: «Brasil»). Así, un fragmento
de la mitad de esa nota sabe de qué país habla aunque no lo nombre. Esa línea
se queda también en el texto.
"""

import re
from dataclasses import asdict, dataclass

from src.config import PALABRAS_MINIMAS_FRAGMENTO, PALABRAS_POR_FRAGMENTO, PALABRAS_SOLAPAMIENTO
from src.ingesta.lectores import Bloque

# Fin de frase: . ! ? seguidos de espacio y de un carácter que suele iniciar frase.
_TITULO = re.compile(r"#{2,}\s+(.+)")
_FIN_DE_FRASE = re.compile(r"(?<=[.!?…»\"”])\s+(?=[\"“«¿¡(\[]?[A-ZÁÉÍÓÚÑÜ0-9])")

# Título de página en un PDF: empieza en mayúscula, sin cifras ni signos de frase
# o de tabla, de 1 a 4 palabras, no todo en mayúsculas (eso suelen ser títulos de
# cuadros: «BRASIL: PRINCIPALES INDICADORES») y sin acabar en una palabra que
# deja la línea a medias («Liberalisation and»).
_TITULO_PAGINA = re.compile(r"[A-ZÁÉÍÓÚÑÜ][^\d:;,.!?()\[\]%=/]{3,45}")
_PALABRAS_TITULO = 4
_FINALES_INCOMPLETOS = {
    "a", "and", "con", "de", "del", "el", "en", "for", "in", "la", "las", "los",
    "of", "on", "or", "para", "por", "the", "to", "y", "o", "e", "u",
}


# Las notas por país más largas del corpus (CEPAL 2009) ocupan unas 14 páginas.
PAGINAS_MAXIMAS_SECCION = 15
_PALABRAS_PROSA = 10  # la línea siguiente a un título de sección es prosa, no un cuadro


def _es_prosa(linea: str) -> bool:
    palabras = linea.split()
    cifras = sum(1 for p in palabras if re.search(r"\d", p))
    return len(palabras) >= _PALABRAS_PROSA and not palabras[0][0].isdigit() and cifras <= len(palabras) // 3


def titulo_de_pagina(texto: str) -> tuple[str, bool] | None:
    """Si la primera línea de la página tiene forma de título, devuelve (título, abre_seccion).

    «abre_seccion» es True solo si le sigue prosa: así se descartan etiquetas de
    gráficos o cuadros («América del Sur» seguida de una lista de países) y
    portadillas («Capítulo II» seguido del título del capítulo). Un título que no
    abre sección cierra la anterior, para que una sección no se extienda a
    páginas que ya hablan de otra cosa.
    """
    lineas = [l.strip() for l in texto.splitlines() if l.strip()]
    if len(lineas) < 2:
        return None
    linea = re.sub(r"\s+", " ", lineas[0])
    palabras = linea.split()
    if (
        not _TITULO_PAGINA.fullmatch(linea)
        or len(palabras) > _PALABRAS_TITULO
        or linea.isupper()
        or palabras[-1].lower() in _FINALES_INCOMPLETOS
    ):
        return None
    return linea, _es_prosa(lineas[1])


@dataclass
class Fragmento:
    fragmento_id: str
    fuente_id: str
    texto: str
    n_palabras: int
    pagina_inicio: int | None = None
    pagina_fin: int | None = None
    parrafo_inicio: int | None = None
    parrafo_fin: int | None = None
    seccion: str | None = None

    def a_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Frase:
    bloque: int
    palabras: list[str]
    seccion: str | None = None


def _frases(bloques: list[Bloque], maximo: int, titulos_de_pagina: bool = False) -> list[_Frase]:
    """Divide los bloques en frases; las frases más largas que «maximo» se trocean.

    Un bloque que es un título de sección no produce frases: cambia la sección
    de las frases siguientes. Con «titulos_de_pagina» (PDF), una página que
    empieza por un título también cambia la sección, desde esa página (véase
    titulo_de_pagina). Esa sección dura como mucho PAGINAS_MAXIMAS_SECCION
    páginas, para que un título mal detectado no etiquete el resto del documento.
    """
    frases, seccion, pagina_seccion = [], None, None
    for numero, texto in bloques:
        plano = re.sub(r"\s+", " ", texto).strip()
        if not plano:
            continue
        if titulo := _TITULO.fullmatch(plano):
            seccion = titulo.group(1)
            continue
        if titulos_de_pagina and (titulo_pagina := titulo_de_pagina(texto)):
            titulo, abre_seccion = titulo_pagina
            seccion, pagina_seccion = (titulo, numero) if abre_seccion else (None, None)
        elif pagina_seccion is not None and numero - pagina_seccion >= PAGINAS_MAXIMAS_SECCION:
            seccion, pagina_seccion = None, None
        for frase in _FIN_DE_FRASE.split(plano):
            palabras = frase.split()
            for i in range(0, len(palabras), maximo):
                frases.append(_Frase(numero, palabras[i:i + maximo], seccion))
    return frases


def ventanas(frases: list, tamano: int, solapamiento: int) -> list[tuple[int, int]]:
    """Devuelve rangos [inicio, fin) de frases: ~«tamano» palabras con ~«solapamiento»."""
    n = len(frases)
    rangos, i = [], 0
    while i < n:
        j, total = i, 0
        while j < n and (total == 0 or total + len(frases[j].palabras) <= tamano):
            total += len(frases[j].palabras)
            j += 1
        rangos.append((i, j))
        if j >= n:
            break
        # Retroceder frases completas hasta cubrir el solapamiento, avanzando siempre.
        k, atras = j, 0
        while k - 1 > i and atras + len(frases[k - 1].palabras) <= solapamiento:
            k -= 1
            atras += len(frases[k].palabras)
        i = k if k > i else j
    return rangos


def fragmentar(
    fuente_id: str,
    bloques: list[Bloque],
    tipo_bloque: str,
    tamano: int = PALABRAS_POR_FRAGMENTO,
    solapamiento: int = PALABRAS_SOLAPAMIENTO,
    minimo: int = PALABRAS_MINIMAS_FRAGMENTO,
) -> list[Fragmento]:
    """Fragmenta un documento. tipo_bloque: «pagina» (PDF) o «parrafo» (TXT)."""
    if tipo_bloque not in {"pagina", "parrafo"}:
        raise ValueError(f"tipo_bloque desconocido: {tipo_bloque}")
    frases = _frases(bloques, tamano, titulos_de_pagina=tipo_bloque == "pagina")
    fragmentos = []
    for inicio, fin in ventanas(frases, tamano, solapamiento):
        palabras = [p for f in frases[inicio:fin] for p in f.palabras]
        if len(palabras) < minimo:
            continue
        ubicacion = {
            f"{tipo_bloque}_inicio": frases[inicio].bloque,
            f"{tipo_bloque}_fin": frases[fin - 1].bloque,
        }
        fragmentos.append(Fragmento(
            fragmento_id=f"{fuente_id}#{len(fragmentos) + 1:04d}",
            fuente_id=fuente_id,
            texto=" ".join(palabras),
            n_palabras=len(palabras),
            seccion=frases[inicio].seccion,
            **ubicacion,
        ))
    return fragmentos
