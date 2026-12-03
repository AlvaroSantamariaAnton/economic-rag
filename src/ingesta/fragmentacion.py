"""Fragmentación en ventanas de palabras que respetan las frases.

Los fragmentos pueden cruzar bloques (páginas o párrafos) para no partir un
argumento en dos; cada fragmento registra el rango de bloques que abarca.

Los títulos de sección («## Título», en los textos de Wikipedia) no forman
parte del texto de los fragmentos: cada fragmento guarda en «seccion» el título
de la sección en la que empieza, para poder citarla.
"""

import re
from dataclasses import asdict, dataclass

from src.config import PALABRAS_MINIMAS_FRAGMENTO, PALABRAS_POR_FRAGMENTO, PALABRAS_SOLAPAMIENTO
from src.ingesta.lectores import Bloque

# Fin de frase: . ! ? seguidos de espacio y de un carácter que suele iniciar frase.
_TITULO = re.compile(r"#{2,}\s+(.+)")
_FIN_DE_FRASE = re.compile(r"(?<=[.!?…»\"”])\s+(?=[\"“«¿¡(\[]?[A-ZÁÉÍÓÚÑÜ0-9])")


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


def _frases(bloques: list[Bloque], maximo: int) -> list[_Frase]:
    """Divide los bloques en frases; las frases más largas que «maximo» se trocean.

    Un bloque que es un título de sección no produce frases: cambia la sección
    de las frases siguientes.
    """
    frases, seccion = [], None
    for numero, texto in bloques:
        plano = re.sub(r"\s+", " ", texto).strip()
        if not plano:
            continue
        if titulo := _TITULO.fullmatch(plano):
            seccion = titulo.group(1)
            continue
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
    frases = _frases(bloques, tamano)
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
