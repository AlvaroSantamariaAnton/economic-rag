"""Consulta completa: interpretar → evidencias → (abstención o redacción) → comprobación de citas.

Es la función que usará la interfaz web. Devuelve la respuesta junto con todo lo
necesario para mostrarla y registrarla: interpretación, evidencias, avisos,
tiempos por etapa y coste.
"""

import re
import time
import unicodedata
from dataclasses import dataclass, field

from src.consulta.paises import paises_en
from src.consulta.evidencias import MENSAJE_ABSTENCION, MOTIVOS_ABSTENCION, Paquete, montar_paquete, texto_evidencias
from src.indice.buscar import Buscador
from src.llm.interpretar import Interpretacion, interpretar
from src.llm.redactar import Redaccion, redactar
from src.series.consultas import ConsultaSeries

CITA = re.compile(r"\[([DN]\d+)\]")
# Reintentos de redacción si el texto está mal escrito: esfuerzo de razonamiento de cada uno.
ESFUERZO_REINTENTOS = ("low", "medium")


def caracteres_no_latinos(texto: str) -> str:
    """Letras que no son del alfabeto latino (p. ej. devanagari o cirílico), sin repetir."""
    return "".join(dict.fromkeys(c for c in texto if c.isalpha() and c not in "ºª"  # ordinales: 1.º, 2.ª
                                 and "LATIN" not in unicodedata.name(c, "")))


def sin_tildes(texto: str, minimo: int = 200) -> bool:
    """Un texto en español de cierta longitud sin ninguna tilde ni ñ está mal escrito."""
    return len(texto) >= minimo and not any(c in "áéíóúÁÉÍÓÚñÑ" for c in texto)


def problema_de_escritura(texto: str) -> str:
    """Motivo para repetir la redacción, o cadena vacía si el texto está bien escrito."""
    if extranos := caracteres_no_latinos(texto):
        return f"caracteres de otro alfabeto: {extranos}"
    if sin_tildes(texto):
        return "texto sin tildes"
    return ""


@dataclass
class Respuesta:
    pregunta: str
    texto: str
    abstencion: bool
    motivo_abstencion: str | None
    interpretacion: Interpretacion
    paquete: Paquete | None
    redaccion: Redaccion | None
    avisos: list[str] = field(default_factory=list)   # comprobaciones del código sobre la respuesta
    tiempos: dict[str, float] = field(default_factory=dict)
    descartadas: list[Redaccion] = field(default_factory=list)  # redacciones repetidas (cuentan en el coste)

    @property
    def coste_usd(self) -> float:
        llamadas = [self.interpretacion.llamada] + ([self.redaccion.llamada] if self.redaccion else []) \
            + [d.llamada for d in self.descartadas]
        return sum(ll.coste_usd for ll in llamadas if ll)


def comprobar_citas(texto: str, paquete: Paquete) -> list[str]:
    """Las citas deben existir y toda respuesta con contenido debe citar algo."""
    validas = {d.id for d in paquete.documentos} | {c.id for c in paquete.cifras}
    citadas = set(CITA.findall(texto))
    avisos = []
    if inexistentes := sorted(citadas - validas):
        avisos.append(f"citas a evidencias inexistentes: {', '.join(inexistentes)}")
    if texto.strip() and not citadas:
        avisos.append("la respuesta no cita ninguna evidencia")
    return avisos


# Números con separador de miles (espacio, punto o coma) y decimales opcionales, o sin separador.
NUMERO = re.compile(r"(?<![\w.,])-?\d{1,3}(?:[  .,]\d{3})+(?:[.,]\d+)?(?![\w])|(?<![\w.,])-?\d+(?:[.,]\d+)?(?![\w])")


def _lecturas(token: str) -> set[tuple[float, int]]:
    """Posibles valores de un número escrito con convenciones española o inglesa: (valor, decimales)."""
    t = token.replace(" ", "").replace(" ", "")
    lecturas = set()
    for decimal, miles in ((",", "."), (".", ",")):
        partes = t.replace(miles, "").split(decimal)
        if len(partes) > 2:
            continue
        try:
            valor = float(".".join(partes))
        except ValueError:
            continue
        lecturas.add((valor, len(partes[1]) if len(partes) == 2 else 0))
    return lecturas


def comprobar_cifras(texto: str, evidencias: str) -> list[str]:
    """Cada número de la respuesta debe aparecer en las evidencias, como mucho redondeado.

    Comprobación aproximada: no entiende números escritos con palabras ni sabe a qué
    se refiere cada número; solo detecta cifras que no salen de ninguna evidencia.
    """
    sin_citas = CITA.sub("", texto)
    en_evidencias = [v for tok in NUMERO.findall(evidencias) for v, _ in _lecturas(tok)]
    no_encontradas = []
    for tok in NUMERO.findall(sin_citas):
        lecturas = _lecturas(tok)
        # Vale cualquier redondeo de un valor de las evidencias (también sin signo: «cayó un 32,7 %»).
        if not any(abs(abs(e) - abs(v)) <= 0.5 * 10 ** -dec + 1e-9
                   for v, dec in lecturas for e in en_evidencias):
            no_encontradas.append(tok.strip())
    return [f"cifras que no aparecen en las evidencias: {', '.join(dict.fromkeys(no_encontradas))}"] \
        if no_encontradas else []


_BLOQUE_EVIDENCIA = re.compile(r"^\[([DN]\d+)\] (.*?)(?=\n\n\[[DN]\d+\] |\n\nDATOS NO DISPONIBLES|\Z)", re.S | re.M)
# Un tramo de la respuesta que termina en una o varias citas seguidas.
_TRAMO_CITADO = re.compile(r"(.*?)((?:\s*\[[DN]\d+\])+)", re.S)
# Fin de frase: punto o cierre de interrogación/exclamación seguido de mayúscula, o salto de línea.
_FIN_FRASE = re.compile(r"(?<=[.!?])\s+(?=[¿¡«\"(]?[A-ZÁÉÍÓÚÑ])|\n+")


def comprobar_atribucion(texto: str, evidencias: str, exentos: set[str] = frozenset()) -> list[str]:
    """Cada país que nombra una frase debe aparecer en alguna de las evidencias que cita.

    Detecta atribuciones a un país de datos que proceden de un fragmento sobre otro
    (p. ej. cifras de la nota de la CEPAL sobre Brasil en una respuesta sobre la
    República Checa). En una evidencia cuentan el título, la ubicación (sección),
    el texto y el país de la serie. Limitaciones: solo revisa la última frase antes
    de cada grupo de citas y solo frases que nombran un país; no ve el sujeto
    implícito («su PIB cayó…») ni las regiones.

    «exentos»: países que no se comprueban. Se usa al corregir una premisa falsa
    («Estados Unidos no adoptó el euro»): la frase nombra el país de la pregunta
    para negar la premisa, y la evidencia que lo desmiente no tiene por qué nombrarlo.
    """
    paises_evidencia = {i: paises_en(b) for i, b in _BLOQUE_EVIDENCIA.findall(evidencias)}
    problemas = []
    for m in _TRAMO_CITADO.finditer(texto):
        tramo = re.sub(r"EE\.\s*UU\.", "EE.UU.", m.group(1))  # no es fin de frase
        frases = [f for f in _FIN_FRASE.split(tramo) if f.strip()]
        if not frases:
            continue
        citadas = CITA.findall(m.group(2))
        respaldo = set().union(*(paises_evidencia.get(c, {}).keys() for c in citadas))
        for clave, forma in paises_en(frases[-1]).items():
            if clave not in respaldo and clave not in exentos:
                problemas.append(f"«{forma}» con {''.join(f'[{c}]' for c in citadas)}")
    return [f"país sin respaldo en las evidencias citadas: {'; '.join(dict.fromkeys(problemas))}"] \
        if problemas else []


def paises_exentos(pregunta: str, redaccion: Redaccion) -> set[str]:
    """Países de la pregunta si la redacción corrige una premisa falsa; si no, ninguno."""
    return set(paises_en(pregunta)) if redaccion.premisa_corregida else set()


def motivo_para_repetir(pregunta: str, redaccion: Redaccion, evidencias: str) -> str:
    """Motivo para repetir la redacción (escritura o atribución), o cadena vacía."""
    texto = redaccion.respuesta
    return problema_de_escritura(texto) or         "; ".join(comprobar_atribucion(texto, evidencias, paises_exentos(pregunta, redaccion)))


def indicacion(redaccion: Redaccion, motivo: str) -> str:
    """Qué debe evitar el modelo al repetir la redacción. No se copia el texto extraño, para no repetirlo."""
    if problema_de_escritura(redaccion.respuesta):
        return ("Contenía palabras de otro idioma o de otro alfabeto, o le faltaban las tildes. Escribe cada "
                "palabra en español, solo con el alfabeto latino y con sus tildes.")
    return (f"Nombraba un país que no aparece en las evidencias que citaba ({motivo}). Cita la evidencia que "
            "trata de ese país o no lo nombres en esa frase.")


def gravedad(pregunta: str, redaccion: Redaccion, evidencias: str) -> int:
    """0: sin problemas; 1: dudas de atribución; 2: texto mal escrito. Sirve para elegir el mejor intento."""
    if problema_de_escritura(redaccion.respuesta):
        return 2
    return 1 if motivo_para_repetir(pregunta, redaccion, evidencias) else 0


def responder(pregunta: str, buscador: Buscador, series_db: ConsultaSeries) -> Respuesta:
    tiempos = {}
    t = time.perf_counter()
    interp = interpretar(pregunta)
    tiempos["interpretar"] = time.perf_counter() - t

    t = time.perf_counter()
    paquete = montar_paquete(interp, buscador, series_db)
    tiempos["evidencias"] = time.perf_counter() - t

    def abstenerse(motivo: str, redaccion: Redaccion | None = None) -> Respuesta:
        tiempos["total"] = sum(tiempos.values())
        return Respuesta(pregunta, f"{MENSAJE_ABSTENCION}: {MOTIVOS_ABSTENCION[motivo]}.", True, motivo,
                         interp, paquete, redaccion, tiempos=tiempos)

    if paquete.abstencion:
        return abstenerse(paquete.motivo_abstencion)

    t = time.perf_counter()
    evidencias = texto_evidencias(paquete)
    redaccion = redactar(pregunta, evidencias)
    descartadas, motivos = [], []
    # El modelo a veces (~5 % de las respuestas) inserta palabras de otro alfabeto, quita
    # todas las tildes o atribuye a un país datos de otro: se repite la redacción, la
    # última vez con más razonamiento.
    for esfuerzo in ESFUERZO_REINTENTOS:
        if not (motivo := motivo_para_repetir(pregunta, redaccion, evidencias)):
            break
        descartadas.append(redaccion)
        motivos.append(motivo)
        redaccion = redactar(pregunta, evidencias, esfuerzo=esfuerzo, correccion=indicacion(redaccion, motivo))
    # Si ningún intento ha salido limpio, se usa el menos malo (el último, en caso de empate).
    intentos = [*descartadas, redaccion]
    redaccion = min(reversed(intentos), key=lambda r: gravedad(pregunta, r, evidencias))
    descartadas = [r for r in intentos if r is not redaccion]
    tiempos["redactar"] = time.perf_counter() - t
    if redaccion.sin_evidencia_suficiente or not redaccion.respuesta.strip():
        return abstenerse("evidencias_no_responden", redaccion)

    avisos = comprobar_citas(redaccion.respuesta, paquete)
    # Los números de la pregunta también valen (p. ej. el año de una premisa que se corrige).
    avisos += comprobar_cifras(redaccion.respuesta, f"{pregunta}\n{evidencias}")
    avisos += comprobar_atribucion(redaccion.respuesta, evidencias, paises_exentos(pregunta, redaccion))
    if descartadas:
        avisos.append(f"redacción repetida {len(descartadas)} vez/veces ({'; '.join(motivos)})")
    if problema := problema_de_escritura(redaccion.respuesta):
        avisos.append(problema)
    tiempos["total"] = sum(tiempos.values())
    return Respuesta(pregunta, redaccion.respuesta, False, None, interp, paquete, redaccion,
                     avisos=avisos, tiempos=tiempos, descartadas=descartadas)
