"""Etapa 1: interpretar la pregunta (primera de las dos tareas del LLM).

El LLM no responde a la pregunta: la traduce a un JSON que dice qué ruta seguir
(documentos, series o ambas), qué buscar y qué cifras consultar. Las
instrucciones son fijas y valen para cualquier pregunta; lo único que cambia en
cada llamada es la pregunta del usuario, que se envía tal cual.

El catálogo de series (conceptos y ámbitos) se lee de SQLite y se incluye en las
instrucciones. El esquema JSON solo admite valores de ese catálogo, así que el
LLM no puede inventar un indicador ni un país. Después, el código valida lo que
el esquema no puede comprobar (años, coherencia entre campos) y anota avisos.
"""

import json
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache

from src.llm.cliente import RespuestaLLM, llamar_json
from src.series.nombres_ambitos import nombre_ambito
from src.series.catalogo import nombre_concepto
from src.series.consultas import ConsultaSeries
from src.series.equivalencias import con_equivalentes

ANIO_INICIO_ALCANCE = 1900
MAX_BUSQUEDAS = 3  # búsquedas documentales por pregunta (una por subpregunta)
# Último año que puede pedirse a las series: el anterior al actual (el actual no está cerrado).
ULTIMO_ANIO = date.today().year - 1

TIPOS = ["cualitativa", "cuantitativa", "mixta", "fuera_de_alcance"]
MOTIVOS = ["actualidad", "fuera_de_periodo", "prediccion", "consejo", "fuera_de_tema"]
OPERACIONES = {
    "valor": "el dato de un año concreto (desde = hasta)",
    "serie": "la evolución año a año en un periodo",
    "variacion": "el cambio entre dos años (desde < hasta)",
    "resumen": "media, mínimo y máximo de un periodo",
    "comparar": "la evolución de varios ámbitos en el mismo periodo",
}
# Si un concepto no tiene datos, se ofrece este otro, avisando de que no es lo mismo. El PIB
# total empieza en 1960; antes (y para países desaparecidos) solo hay PIB por habitante.
ALTERNATIVAS = {
    "pib_nominal": "pib_por_habitante_real",
    "pib_real": "pib_por_habitante_real",
    "pib_por_habitante_nominal": "pib_por_habitante_real",
}
NOMBRES_FUENTE = {"bm": "Banco Mundial", "fmi": "FMI", "mpd": "Maddison Project"}

INSTRUCCIONES = """\
Eres un analista experto en historia económica y en estadísticas macroeconómicas. \
Trabajas dentro de un sistema que responde preguntas sobre historia económica desde 1900 \
hasta hoy usando solo dos fuentes locales: (1) una colección de documentos (informes de \
bancos centrales y organismos internacionales, artículos de Wikipedia, ensayos históricos) \
y (2) una base de datos de series anuales.

TU ÚNICA TAREA es interpretar la pregunta del usuario y devolver el JSON pedido. NO respondes \
a la pregunta, NO aportas datos y NO corriges al usuario: otra etapa redactará la respuesta \
con las evidencias que se encuentren.

REGLAS INQUEBRANTABLES
1. Usa solo conceptos, operaciones y ámbitos del catálogo de abajo. Si la pregunta pide una \
cifra que el catálogo no tiene (por ejemplo, tipos de interés, salarios o precio del petróleo), \
no la conviertas en otro concepto parecido: anótala en "datos_no_disponibles".
2. Nunca mezcles conceptos: nominal y real, o PIB total y PIB por habitante, son conceptos \
distintos. Si la pregunta no aclara cuál quiere, incluye las dos consultas.
3. Para una región, usa agregados que cubran la región ENTERA, nunca subgrupos (los que \
llevan «excluding high income», «IDA & IBRD», «Emerging», «Developing» o una clasificación por \
renta), salvo que la pregunta pida justamente ese subgrupo. Si el nombre de la región admite \
varios agregados distintos, inclúyelos todos y explícalo en la nota. No hace falta repetir el \
mismo agregado de cada fuente: el sistema añade solo los equivalentes de las otras fuentes.
4. Años: si la pregunta los da, cópialos. Si nombra un episodio o periodo con fechas \
generalmente aceptadas (una guerra, una crisis, una década), usa esas fechas y explícalo en la \
nota. Si da solo el inicio («desde 2000»), deja "hasta" en null. Si no hay ninguna referencia \
temporal, deja ambos en null.
5. No juzgues si la premisa de la pregunta es cierta: interprétala tal como está escrita.
6. No decidas tú si existe un dato para un año o un país concretos. Si el concepto está en el \
catálogo y el ámbito también, crea la consulta aunque creas que no hay datos de esos años: el \
sistema comprobará los años y declarará lo que falte. Algunos conceptos tienen varias fuentes \
con coberturas distintas (unas empiezan en 1900 y otras en 1960 o 1980).

TIPOS
- "cualitativa": se responde con documentos (causas, consecuencias, explicaciones, hechos).
- "cuantitativa": se responde solo con cifras de las series.
- "mixta": necesita documentos y cifras. Es SIEMPRE mixta una pregunta sobre el efecto de un \
episodio en un país o una región concretos («¿cómo afectó…?», «¿qué consecuencias tuvo… para…?», \
«¿qué impacto tuvo… en…?»): los documentos explican el episodio y las series miden su efecto. \
Incluye las series del catálogo que lo miden (crecimiento del PIB real, desempleo, inflación, \
deuda pública…) para ese ámbito y ese periodo, empezando un año antes del episodio. Es también \
SIEMPRE mixta una pregunta sobre la situación o la evolución general de la economía de un país \
o una región en un año o un periodo, aunque no nombre ningún episodio («¿cómo estaba la economía \
de… en…?», «¿cómo era la economía de… en los años…?», «¿cómo evolucionó la economía de…?»): \
incluye las series generales del catálogo (crecimiento del PIB real, PIB por habitante, \
inflación, desempleo…) para ese ámbito y ese periodo, aunque creas que alguna no cubre esos años.
- "fuera_de_alcance": no puede responderse con estas fuentes. Indica el motivo:
  "actualidad" (hechos de este mes, esta semana, hoy o noticias recientes),
  "fuera_de_periodo" (hechos anteriores a 1900),
  "prediccion" (valores futuros o previsiones),
  "consejo" (recomendaciones personales, de inversión o financieras),
  "fuera_de_tema" (no trata de economía).
Una pregunta de historia económica con un dato que quizá no exista (un país o año poco común) \
NO es fuera de alcance: interprétala con normalidad y el sistema comprobará si el dato existe.

CAMPOS
- "busquedas_documentales": si el tipo es cualitativa o mixta, las búsquedas que hay que hacer \
en los documentos, cada una como una frase en español con los hechos, lugares y épocas clave. \
Si la pregunta pide UNA sola cosa, una sola búsqueda. Si pide varias cosas distintas que \
necesitan documentos diferentes (por ejemplo, el origen de un hecho y las respuestas que se le \
dieron, o dos episodios distintos), una búsqueda por cada parte, que se entienda sola sin la \
pregunta (máximo 3). En cada búsqueda puedes añadir los nombres con que se conocen \
habitualmente esos hechos (programas, leyes, acuerdos, instituciones), porque ayudan a encontrar \
los documentos; no son afirmaciones de la respuesta. En otro caso, lista vacía.
- "consultas_series": si el tipo es cuantitativa o mixta, una consulta por cada cifra necesaria \
(máximo 6). En otro caso, lista vacía.
- "datos_no_disponibles": solo cifras pedidas cuyo CONCEPTO no está en el catálogo (nunca por \
falta de años o de país: ver regla 6). Lista vacía si no hay.
- "nota": una frase breve que justifique la interpretación (para el registro, no la ve el usuario).

OPERACIONES
{operaciones}

CONCEPTOS (fuente y años con datos)
{conceptos}

ÁMBITOS: AGREGADOS (identificador: nombre). Cada agregado solo tiene datos de su fuente.
{agregados}

ÁMBITOS: PAÍSES (código ISO de 3 letras: nombre)
{paises}
"""


@lru_cache(maxsize=1)
def catalogo() -> tuple[list[str], list[dict], list[dict], dict[str, set[str]]]:
    """Conceptos, cobertura de indicadores, ámbitos y conceptos con datos de cada ámbito."""
    consulta = ConsultaSeries()
    try:
        return consulta.conceptos(), consulta.cobertura(), consulta.ambitos(), consulta.conceptos_por_ambito()
    finally:
        consulta.cerrar()


@lru_cache(maxsize=1)
def instrucciones() -> str:
    conceptos, cobertura, ambitos, _ = catalogo()
    lineas_conceptos = []
    for c in conceptos:
        partes = [f"{NOMBRES_FUENTE.get(i['fuente'], i['fuente'])}: {i['nombre']}, {i['unidad']}, "
                  f"{max(i['primer_anio'], ANIO_INICIO_ALCANCE)}-{i['ultimo_anio']}"
                  for i in cobertura if i["concepto"] == c]
        lineas_conceptos.append(f"- {c}: " + "; ".join(partes))
    agregados = [f"- {a['ambito_id']}: {a['nombre']} ({NOMBRES_FUENTE[a['ambito_id'].split(':')[0]]})"
                 for a in ambitos if a["tipo"] == "agregado"]
    paises = "; ".join(f"{a['ambito_id']}: {a['nombre']}" for a in ambitos if a["tipo"] == "pais")
    return INSTRUCCIONES.format(
        operaciones="\n".join(f"- {k}: {v}" for k, v in OPERACIONES.items()),
        conceptos="\n".join(lineas_conceptos),
        agregados="\n".join(agregados),
        paises=paises,
    )


@lru_cache(maxsize=1)
def esquema() -> dict:
    conceptos, _, ambitos, _ = catalogo()
    anio = {"type": ["integer", "null"]}
    consulta = {
        "type": "object",
        "properties": {
            "concepto": {"type": "string", "enum": conceptos},
            "operacion": {"type": "string", "enum": list(OPERACIONES)},
            "ambitos": {"type": "array", "items": {"type": "string", "enum": [a["ambito_id"] for a in ambitos]}},
            "desde": anio,
            "hasta": anio,
        },
        "required": ["concepto", "operacion", "ambitos", "desde", "hasta"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "tipo": {"type": "string", "enum": TIPOS},
            "fuera_de_alcance": {"type": ["string", "null"], "enum": MOTIVOS + [None]},
            "busquedas_documentales": {"type": "array", "items": {"type": "string"}},
            "consultas_series": {"type": "array", "items": consulta},
            "datos_no_disponibles": {"type": "array", "items": {"type": "string"}},
            "nota": {"type": "string"},
        },
        "required": ["tipo", "fuera_de_alcance", "busquedas_documentales", "consultas_series",
                     "datos_no_disponibles", "nota"],
        "additionalProperties": False,
    }


@dataclass
class ConsultaSerie:
    concepto: str
    operacion: str
    ambitos: list[str]
    desde: int | None
    hasta: int | None
    alternativa_de: str | None = None  # concepto pedido, si este lo sustituye (ver ALTERNATIVAS)


@dataclass
class Interpretacion:
    pregunta: str
    tipo: str
    fuera_de_alcance: str | None
    busquedas_documentales: list[str]  # una por subpregunta documental (máx. MAX_BUSQUEDAS)
    consultas_series: list[ConsultaSerie]
    datos_no_disponibles: list[str]
    nota: str
    avisos: list[str] = field(default_factory=list)  # problemas detectados por el código
    llamada: RespuestaLLM | None = None

    @property
    def usa_documentos(self) -> bool:
        return bool(self.busquedas_documentales)

    @property
    def usa_series(self) -> bool:
        return bool(self.consultas_series)


def validar(interp: Interpretacion, datos: dict[str, set[str]] | None = None,
            nombres: dict[str, str] | None = None) -> Interpretacion:
    """Corrige lo incoherente y descarta lo inválido, dejando constancia en «avisos».

    «datos» indica qué conceptos tienen datos en cada ámbito y «nombres» el nombre de cada
    ámbito (por defecto, los de SQLite).
    """
    if datos is None:
        datos = catalogo()[3]
    if nombres is None:
        nombres = {a["ambito_id"]: nombre_ambito(a["ambito_id"], a["nombre"]) for a in catalogo()[2]}
    av = interp.avisos
    if interp.tipo == "fuera_de_alcance":
        if interp.fuera_de_alcance is None:
            av.append("fuera de alcance sin motivo")
        interp.busquedas_documentales, interp.consultas_series = [], []
        return interp
    if interp.fuera_de_alcance is not None:
        av.append(f"motivo «{interp.fuera_de_alcance}» con tipo {interp.tipo}: se ignora el motivo")
        interp.fuera_de_alcance = None

    interp.busquedas_documentales = [b.strip() for b in interp.busquedas_documentales or [] if b.strip()]
    if interp.tipo == "cuantitativa" and interp.busquedas_documentales:
        av.append("cuantitativa con búsqueda documental: se descarta la búsqueda")
        interp.busquedas_documentales = []
    if interp.tipo in ("cualitativa", "mixta") and not interp.busquedas_documentales:
        av.append(f"{interp.tipo} sin búsqueda documental: se usa la pregunta")
        interp.busquedas_documentales = [interp.pregunta]
    if len(interp.busquedas_documentales) > MAX_BUSQUEDAS:
        av.append(f"más de {MAX_BUSQUEDAS} búsquedas documentales: se usan las primeras")
        interp.busquedas_documentales = interp.busquedas_documentales[:MAX_BUSQUEDAS]
    if interp.tipo == "cualitativa" and interp.consultas_series:
        av.append("cualitativa con consultas de series: se descartan")
        interp.consultas_series = []

    validas = []
    for c in interp.consultas_series:
        problema = None
        anios = [a for a in (c.desde, c.hasta) if a is not None]
        if not c.ambitos:
            problema = "sin ámbitos"
        elif any(a > ULTIMO_ANIO for a in anios):
            problema = f"año posterior a {ULTIMO_ANIO}"
        elif any(a < ANIO_INICIO_ALCANCE for a in anios):
            problema = f"año anterior a {ANIO_INICIO_ALCANCE}"
        elif c.desde is not None and c.hasta is not None and c.desde > c.hasta:
            problema = "desde > hasta"
        elif c.operacion == "valor" and (c.desde is None or c.desde != c.hasta):
            if c.desde is None and c.hasta is not None:
                c.desde = c.hasta
            elif c.desde is not None and c.hasta is None:
                c.hasta = c.desde
            else:
                problema = "«valor» necesita un único año"
        elif c.operacion == "variacion" and (c.desde is None or c.hasta is None or c.desde == c.hasta):
            problema = "«variacion» necesita dos años distintos"
        if problema:
            av.append(f"consulta descartada ({c.concepto}, {c.operacion}): {problema}")
            continue

        # Agregados equivalentes de otras fuentes: los añade el código, no el LLM.
        pedidos = list(dict.fromkeys(c.ambitos))
        ampliados = con_equivalentes(pedidos)
        con_datos = [a for a in ampliados if c.concepto in datos.get(a, set())]
        anadidos = [a for a in con_datos if a not in pedidos]
        sin_datos = [a for a in pedidos if a not in con_datos]
        if anadidos:
            av.append(f"{c.concepto}: añadidos agregados equivalentes {', '.join(anadidos)}")
        if sin_datos:
            av.append(f"{c.concepto}: sin datos en {', '.join(sin_datos)}")
        if not con_datos:
            interp.datos_no_disponibles.append(
                f"{nombre_concepto(c.concepto)} de {', '.join(nombres.get(a, a) for a in pedidos)}")
            av.append(f"consulta descartada ({c.concepto}, {c.operacion}): ningún ámbito tiene datos")
            # El concepto que lo sustituye se añade como una consulta más.
            alternativa = ALTERNATIVAS.get(c.concepto)
            con_datos = [a for a in ampliados if alternativa in datos.get(a, set())]
            if not con_datos:
                continue
            av.append(f"{c.concepto}: se ofrece {alternativa} en su lugar")
            c = ConsultaSerie(alternativa, c.operacion, con_datos, c.desde, c.hasta, c.concepto)
        c.ambitos = con_datos
        clave = (c.concepto, c.operacion, frozenset(c.ambitos), c.desde, c.hasta)
        if clave in {(v.concepto, v.operacion, frozenset(v.ambitos), v.desde, v.hasta) for v in validas}:
            continue  # repetida tras añadir equivalentes
        validas.append(c)
    interp.consultas_series = validas

    if interp.tipo in ("cuantitativa", "mixta") and not validas and not interp.datos_no_disponibles:
        av.append(f"{interp.tipo} sin consultas de series válidas")
    return interp


def interpretar(pregunta: str) -> Interpretacion:
    r = llamar_json(instrucciones(), pregunta, "interpretacion", esquema())
    d = r.contenido
    interp = Interpretacion(
        pregunta=pregunta,
        tipo=d["tipo"],
        fuera_de_alcance=d["fuera_de_alcance"],
        busquedas_documentales=d["busquedas_documentales"],
        consultas_series=[ConsultaSerie(**c) for c in d["consultas_series"]],
        datos_no_disponibles=d["datos_no_disponibles"],
        nota=d["nota"],
        llamada=r,
    )
    return validar(interp)


if __name__ == "__main__":
    import sys

    i = interpretar(" ".join(sys.argv[1:]) or "¿Cuál fue la inflación de España en 2022?")
    print(json.dumps({k: v for k, v in i.__dict__.items() if k != "llamada"}, ensure_ascii=False, indent=2,
                     default=lambda o: o.__dict__))
    r = i.llamada
    print(f"{r.modelo} | {r.segundos:.1f} s | tokens {r.tokens_entrada} (caché {r.tokens_cache}) → "
          f"{r.tokens_salida} (razonamiento {r.tokens_razonamiento}) | {r.coste_usd * 100:.3f} céntimos")
