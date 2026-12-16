"""Etapas 2 y 3: ejecutar la interpretación y montar el paquete de evidencias.

Todo es código determinista; el LLM no interviene aquí.
- Ruta documental: búsqueda con reranker y límite por fuente (D7). Los fragmentos
  por debajo de UMBRAL_RERANKER se descartan. Si la pregunta tiene varias partes que
  necesitan documentos distintos, se hace una búsqueda por parte y se combinan.
- Ruta numérica: cada consulta de la interpretación se ejecuta con las plantillas
  SQL de src/series/consultas.py (D3), una serie por fuente y ámbito.
  Si una pregunta de cifras no encuentra ninguna, se busca en los documentos.
- Las evidencias se numeran [D1], [D2]… (documentos) y [N1], [N2]… (cifras), cada
  una con su procedencia completa, para que la respuesta pueda citarlas.
- Abstención (decidida por código): si la pregunta está fuera de alcance, o si no
  queda ninguna evidencia, no se llama al LLM de redacción.
"""

import re
from dataclasses import dataclass, field

from src.config import MAX_DOCUMENTOS, TOP_K, UMBRAL_RERANKER
from src.indice.buscar import Buscador, Resultado, combinar
from src.inventario import Fuente, cargar_inventario
from src.llm.interpretar import ALTERNATIVAS, ANIO_INICIO_ALCANCE, ULTIMO_ANIO, ConsultaSerie, Interpretacion
from src.series.nombres_ambitos import nombre_ambito
from src.series.catalogo import nombre_concepto
from src.series.consultas import ConsultaSeries, Resumen, Serie, Variacion

MENSAJE_ABSTENCION = "No dispongo de evidencia suficiente para responder"
MOTIVOS_ABSTENCION = {
    "actualidad": "la pregunta trata de hechos recientes y las fuentes son históricas",
    "fuera_de_periodo": "la pregunta trata de una época anterior a 1900, fuera del alcance",
    "prediccion": "la pregunta pide una predicción y el sistema solo informa de datos pasados",
    "consejo": "la pregunta pide un consejo personal o financiero, fuera del alcance",
    "fuera_de_tema": "la pregunta queda fuera de lo que cubren las fuentes",
    "sin_evidencias": "no se ha encontrado ningún documento relevante ni dato aplicable",
    # El LLM de redacción ha recibido evidencias, pero ninguna responde a la pregunta.
    "evidencias_no_responden": "las evidencias encontradas no responden a la pregunta",
}
MAX_PAISES_COMPOSICION = 30


@dataclass
class EvidenciaDocumento:
    id: str
    fuente_id: str
    titulo: str
    autor: str
    url: str
    ubicacion: str
    texto: str
    puntuacion: float  # del reranker


@dataclass
class EvidenciaCifra:
    id: str
    concepto: str
    operacion: str
    indicador: str            # nombre del indicador
    unidad: str
    precios: str              # corrientes, constantes… (vacío si no aplica)
    anio_base: int | None
    ambito: str               # nombre del ámbito
    ambito_id: str
    composicion: list[str]    # países del agregado, si la fuente la publica
    fuente: str               # institución y título de la serie
    url: str
    fecha_descarga: str
    datos: list[tuple[int, float]]
    faltan: list[int]
    calculo: str = ""         # resultado y fórmula de variaciones y resúmenes
    nota: str = ""            # aviso si el dato sustituye a otro que no existe


@dataclass
class Paquete:
    interpretacion: Interpretacion
    documentos: list[EvidenciaDocumento] = field(default_factory=list)
    cifras: list[EvidenciaCifra] = field(default_factory=list)
    no_disponibles: list[str] = field(default_factory=list)
    descartados: list[Resultado] = field(default_factory=list)  # fragmentos bajo el umbral (para el registro)
    motivo_abstencion: str | None = None

    @property
    def abstencion(self) -> bool:
        return self.motivo_abstencion is not None


# --------------------------------------------------------------------------- formato

def formato_valor(v: float) -> str:
    """Valores grandes sin decimales; tasas y porcentajes con dos."""
    return f"{v:,.0f}".replace(",", " ") if abs(v) >= 1000 else f"{v:.2f}"


def rangos(anios: list[int]) -> str:
    """[1900, 1901, 1902, 1950] → «1900-1902, 1950»."""
    partes, inicio = [], None
    for i, a in enumerate(anios):
        inicio = a if inicio is None else inicio
        if i + 1 == len(anios) or anios[i + 1] != a + 1:
            partes.append(str(a) if inicio == a else f"{inicio}-{a}")
            inicio = None
    return ", ".join(partes)


def texto_evidencias(p: Paquete) -> str:
    """Las evidencias tal como las recibirá el LLM de redacción."""
    bloques = []
    for d in p.documentos:
        bloques.append(f"[{d.id}] Documento: «{d.titulo}», {d.autor}. Ubicación: {d.ubicacion or 'documento completo'}.\n"
                       f"Texto: {d.texto}")
    for c in p.cifras:
        unidad = c.unidad + (f"; precios {c.precios}" if c.precios else "") + \
            (f", año base {c.anio_base}" if c.anio_base else "")
        lineas = [f"[{c.id}] Cifra: {c.indicador} — {c.ambito} ({c.ambito_id}). Fuente: {c.fuente}.",
                  f"Unidad: {unidad}."]
        if c.composicion:
            lineas.append(f"Agregado formado por {len(c.composicion)} países"
                          + (f": {', '.join(c.composicion)}." if len(c.composicion) <= MAX_PAISES_COMPOSICION else "."))
        lineas.append("Datos: " + "; ".join(f"{a}: {formato_valor(v)}" for a, v in c.datos) + ".")
        if c.faltan:
            lineas.append(f"Años sin dato: {rangos(c.faltan)}.")
        if c.calculo:
            lineas.append(f"Cálculo: {c.calculo}.")
        if c.nota:
            lineas.append(f"Nota: {c.nota}")
        bloques.append("\n".join(lineas))
    if p.no_disponibles:
        bloques.append("DATOS NO DISPONIBLES (declararlos en la respuesta): " + "; ".join(p.no_disponibles) + ".")
    return "\n\n".join(bloques)


# --------------------------------------------------------------------------- documentos

def consultas_documentales(interp: Interpretacion) -> list[str]:
    """Con una sola parte se busca con la pregunta original (la configuración evaluada en 3.1
    y 3.2); si la interpretación separó varias partes, una búsqueda por cada una."""
    return interp.busquedas_documentales if len(interp.busquedas_documentales) > 1 else [interp.pregunta]


def buscar_documentos(buscador: Buscador, interp: Interpretacion, k: int = TOP_K,
                      umbral: float | None = UMBRAL_RERANKER) -> tuple[list[Resultado], list[Resultado]]:
    """Fragmentos de todas las búsquedas (combinados) y fragmentos descartados por el umbral."""
    consultas = consultas_documentales(interp)
    # Con varias partes, cada búsqueda trae más candidatos: lo relevante para una parte
    # concreta puede quedar justo por debajo de los primeros puestos.
    k_busqueda = k if len(consultas) == 1 else max(k, MAX_DOCUMENTOS)
    listas, descartados = [], []
    for consulta in consultas:
        resultados = buscador.buscar(consulta, k=k_busqueda)
        if umbral is not None:
            descartados += [r for r in resultados if (r.puntuacion_reranker or 0) < umbral]
            resultados = [r for r in resultados if (r.puntuacion_reranker or 0) >= umbral]
        listas.append(resultados)
    maximo = k if len(consultas) == 1 else max(k, MAX_DOCUMENTOS)
    return combinar(listas, maximo), descartados


def evidencias_documentales(buscador: Buscador, interp: Interpretacion, fuentes: dict[str, Fuente],
                            umbral: float = UMBRAL_RERANKER) -> tuple[list[EvidenciaDocumento], list[Resultado]]:
    validos, descartados = buscar_documentos(buscador, interp, umbral=umbral)
    evidencias = []
    for n, r in enumerate(validos, 1):
        f = fuentes.get(r.fuente_id)
        evidencias.append(EvidenciaDocumento(
            f"D{n}", r.fuente_id, f.titulo if f else r.fuente_id, f.autor_institucion if f else "",
            f.url_origen if f else "", r.ubicacion, r.texto, round(r.puntuacion_reranker, 3)))
    return evidencias, descartados


# --------------------------------------------------------------------------- cifras

def _periodo(c: ConsultaSerie, primer_anio: int) -> tuple[int, int]:
    return (c.desde if c.desde is not None else primer_anio,
            c.hasta if c.hasta is not None else ULTIMO_ANIO)


def nombre_fuente(fuente: dict, indicador: dict) -> str:
    """Institución, título del fichero sin la lista de códigos final y código de la serie concreta.

    Un fichero puede contener varios indicadores (el WEO del FMI) y su título los nombra todos.
    """
    titulo = re.sub(r"\s*\([^()]*\)\s*$", "", fuente["titulo"])
    return f"{fuente['autor_institucion']}, {titulo} (serie {indicador['codigo_origen']})"


ESCALAS = [(1e12, "billones (millones de millones) de"), (1e9, "miles de millones de"), (1e6, "millones de")]


def escala(serie: Serie) -> tuple[float, str]:
    """Factor y prefijo de unidad para que las cifras enormes sean legibles.

    Se elige con el valor más pequeño de la serie, para que ninguno quede por debajo
    de 1 (p. ej. 12,4 y 1 290 miles de millones, no 0,01 y 1,29 billones). Las unidades
    que ya vienen en miles no se tocan.
    """
    valores = [abs(o.valor) for o in serie.observaciones if o.valor]
    if not valores or serie.indicador["unidad"].startswith(("miles", "millones")):
        return 1.0, ""
    minimo = min(valores)
    return next(((f, p) for f, p in ESCALAS if minimo >= f), (1.0, ""))


def _cifra(serie: Serie, c: ConsultaSerie, series_db: ConsultaSeries, calculo: str = "") -> EvidenciaCifra:
    ind, amb, fue = serie.indicador, serie.ambito, serie.fuente
    composicion = [nombre_ambito(p) for p in series_db.composicion(amb["ambito_id"])] if amb["tipo"] == "agregado" else []
    factor, prefijo = escala(serie)
    return EvidenciaCifra(
        id="", concepto=c.concepto, operacion=c.operacion, indicador=ind["nombre"],
        unidad=f"{prefijo} {ind['unidad']}" if prefijo else ind["unidad"],
        precios=ind["precios"] or "", anio_base=ind["anio_base"], ambito=nombre_ambito(amb["ambito_id"], amb["nombre"]), ambito_id=amb["ambito_id"],
        composicion=composicion, fuente=nombre_fuente(fue, ind), url=fue["url_origen"],
        fecha_descarga=fue["fecha_descarga"], datos=[(o.anio, o.valor / factor) for o in serie.observaciones],
        faltan=serie.faltan, calculo=calculo,
    )


def _formula_variacion(v: Variacion) -> str:
    factor, _ = escala(v.serie)
    signo = "+" if v.cambio >= 0 else ""
    a, b = formato_valor(v.valor_inicial / factor), formato_valor(v.valor_final / factor)
    formula = f"({b} / {a} - 1) × 100" if v.unidad_cambio == "%" else f"{b} - {a}"
    return f"variación {v.anio_inicial}-{v.anio_final} = {signo}{v.cambio:.2f} {v.unidad_cambio} (fórmula: {formula})"


def _formula_resumen(r: Resumen) -> str:
    factor, _ = escala(r.serie)
    return (f"media {formato_valor(r.media / factor)}, mínimo {formato_valor(r.minimo[1] / factor)} en {r.minimo[0]}, "
            f"máximo {formato_valor(r.maximo[1] / factor)} en {r.maximo[0]} ({r.formula})")


def _nota_alternativa(c: ConsultaSerie) -> str:
    if not c.alternativa_de:
        return ""
    return (f"no existe el dato pedido ({nombre_concepto(c.alternativa_de)}); se ofrece en su lugar "
            f"{nombre_concepto(c.concepto)}, que no es lo mismo. Da este dato y aclara en la respuesta la diferencia.")


def _cifras_de(c: ConsultaSerie, ambito_id: str, desde: int, hasta: int, series_db: ConsultaSeries) -> list[EvidenciaCifra]:
    if c.operacion == "variacion":
        cifras = [_cifra(v.serie, c, series_db, _formula_variacion(v))
                  for v in series_db.variacion(c.concepto, ambito_id, desde, hasta)]
    elif c.operacion == "resumen":
        cifras = [_cifra(r.serie, c, series_db, _formula_resumen(r))
                  for r in series_db.resumen(c.concepto, ambito_id, desde, hasta)]
    else:  # valor, serie y comparar: los datos tal cual
        cifras = [_cifra(s, c, series_db) for s in series_db.series(c.concepto, ambito_id, desde, hasta)]
    for cifra in cifras:
        cifra.nota = _nota_alternativa(c)
    return cifras


def evidencias_cifras(interp: Interpretacion, series_db: ConsultaSeries) -> tuple[list[EvidenciaCifra], list[str]]:
    cifras, no_disponibles = [], []
    # Primero lo pedido y después las alternativas, para no repetir un dato que ya se pidió.
    pendientes = sorted(interp.consultas_series, key=lambda c: c.alternativa_de is not None)
    vistas = set()
    while pendientes:
        c = pendientes.pop(0)
        desde, hasta = _periodo(c, ANIO_INICIO_ALCANCE)
        hay_datos = False
        for ambito_id in c.ambitos:
            clave = (c.concepto, c.operacion, ambito_id, desde, hasta)
            if c.alternativa_de and clave in vistas:
                continue
            vistas.add(clave)
            if encontradas := _cifras_de(c, ambito_id, desde, hasta, series_db):
                cifras.extend(encontradas)
                hay_datos = True
            else:
                nombre = nombre_ambito(ambito_id, series_db.ambito(ambito_id)["nombre"])
                periodo = str(desde) if desde == hasta else f"{desde}-{hasta}"
                no_disponibles.append(f"{nombre_concepto(c.concepto)} de {nombre} en {periodo}")
        # El concepto existe para el ámbito, pero no en esos años (p. ej. PIB total antes de 1960).
        if not hay_datos and not c.alternativa_de and (alternativa := ALTERNATIVAS.get(c.concepto)):
            pendientes.append(ConsultaSerie(alternativa, c.operacion, c.ambitos, c.desde, c.hasta, c.concepto))
    for n, cifra in enumerate(cifras, 1):
        cifra.id = f"N{n}"
    return cifras, no_disponibles


# --------------------------------------------------------------------------- paquete

def montar_paquete(interp: Interpretacion, buscador: Buscador | None, series_db: ConsultaSeries,
                   fuentes: dict[str, Fuente] | None = None) -> Paquete:
    p = Paquete(interp, no_disponibles=list(interp.datos_no_disponibles))
    if interp.tipo == "fuera_de_alcance":
        p.motivo_abstencion = interp.fuera_de_alcance or "fuera_de_tema"
        return p
    if interp.usa_documentos:
        if buscador is None:
            raise ValueError("La interpretación necesita documentos y no hay buscador")
        fuentes = fuentes if fuentes is not None else {f.fuente_id: f for f in cargar_inventario()}
        p.documentos, p.descartados = evidencias_documentales(buscador, interp, fuentes)
    if interp.usa_series:
        p.cifras, faltan = evidencias_cifras(interp, series_db)
        p.no_disponibles.extend(faltan)
    # Pregunta de cifras sin ninguna serie: el dato puede estar en los documentos (p. ej. la
    # hiperinflación argentina de 1989, cuya serie empieza después). Solo se llega aquí
    # cuando, si no, habría abstención.
    if interp.tipo == "cuantitativa" and not p.cifras and buscador is not None:
        interp.avisos.append("sin cifras en las series: se busca en los documentos")
        fuentes = fuentes if fuentes is not None else {f.fuente_id: f for f in cargar_inventario()}
        p.documentos, p.descartados = evidencias_documentales(buscador, interp, fuentes)
        p.no_disponibles = [f"{d} (no está en las series estadísticas; usa los documentos si dan ese dato)"
                            for d in p.no_disponibles]
    if not p.documentos and not p.cifras:
        p.motivo_abstencion = "sin_evidencias"
    return p
