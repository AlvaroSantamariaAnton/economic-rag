"""Consultas de cifras: plantillas SQL fijas y cálculos deterministas (decisión D3).

El LLM nunca escribe SQL. La aplicación (a partir de la interpretación validada
de la pregunta) llama a estas funciones con parámetros: concepto, ámbito y años.
Cada plantilla es una consulta parametrizada; los cálculos se hacen en Python y
cada resultado guarda la fórmula aplicada para que pueda reproducirse.

Reglas que garantizan las plantillas:
- Nunca se mezclan indicadores: una serie, variación o comparación usa siempre
  el mismo indicador (misma fuente, unidad, precios y año base). Si un concepto
  existe en varias fuentes, se devuelve un resultado por fuente, sin elegir una.
- Las previsiones y estimaciones se excluyen salvo que se pidan expresamente.
- Los años sin dato se informan explícitamente; nunca se rellenan.
- Las variaciones de niveles se expresan en %; las de tasas, en puntos
  porcentuales (p. p.), porque la diferencia entre dos porcentajes no es un %.
"""

import sqlite3
import statistics
from dataclasses import dataclass, field
from pathlib import Path

from src.config import SERIES_SQLITE


class ErrorConsulta(ValueError):
    """Parámetros que no existen en el catálogo o no tienen sentido."""


# --------------------------------------------------------------------------- plantillas SQL

SQL_INDICADORES_DE_CONCEPTO = """
    SELECT * FROM indicadores WHERE concepto = :concepto ORDER BY fuente
"""
SQL_AMBITO = "SELECT * FROM ambitos WHERE ambito_id = :ambito_id"
SQL_COMPOSICION = "SELECT pais_id FROM composicion WHERE agregado_id = :agregado_id ORDER BY pais_id"
SQL_FUENTE = "SELECT * FROM fuentes WHERE fuente_id = :fuente_id"
SQL_SERIE = """
    SELECT anio, valor, es_estimacion, fuente_id, ubicacion
    FROM observaciones
    WHERE indicador_id = :indicador_id AND ambito_id = :ambito_id
      AND anio BETWEEN :desde AND :hasta
      AND (es_estimacion = 0 OR :incluir_estimaciones)
    ORDER BY anio
"""
SQL_CONCEPTOS = "SELECT DISTINCT concepto FROM indicadores ORDER BY concepto"
SQL_AMBITOS = "SELECT ambito_id, nombre, tipo FROM ambitos ORDER BY tipo DESC, ambito_id"
SQL_CONCEPTOS_POR_AMBITO = """
    SELECT DISTINCT o.ambito_id, i.concepto
    FROM observaciones o JOIN indicadores i USING (indicador_id)
    WHERE o.es_estimacion = 0
"""
SQL_COBERTURA = """
    SELECT i.*, MIN(o.anio) AS primer_anio, MAX(o.anio) AS ultimo_anio
    FROM indicadores i JOIN observaciones o USING (indicador_id)
    WHERE o.es_estimacion = 0
    GROUP BY i.indicador_id
    ORDER BY i.concepto, i.fuente
"""


# --------------------------------------------------------------------------- resultados

@dataclass
class Observacion:
    anio: int
    valor: float
    es_estimacion: bool
    ubicacion: str


@dataclass
class Serie:
    """Datos de un indicador para un ámbito y un periodo."""
    indicador: dict
    ambito: dict
    fuente: dict
    desde: int
    hasta: int
    observaciones: list[Observacion]
    faltan: list[int] = field(default_factory=list)  # años del periodo sin dato

    @property
    def valores(self) -> dict[int, float]:
        return {o.anio: o.valor for o in self.observaciones}


@dataclass
class Variacion:
    serie: Serie            # contiene solo los dos años comparados
    anio_inicial: int
    anio_final: int
    valor_inicial: float
    valor_final: float
    cambio: float
    unidad_cambio: str      # «%» o «p. p.»
    formula: str


@dataclass
class Resumen:
    serie: Serie
    n: int
    media: float
    minimo: tuple[int, float]   # (año, valor)
    maximo: tuple[int, float]
    formula: str


# --------------------------------------------------------------------------- consultas

class ConsultaSeries:
    def __init__(self, ruta: Path = SERIES_SQLITE):
        if not ruta.is_file():
            raise FileNotFoundError(f"No existe {ruta}. Ejecuta: python -m src.series")
        # Solo lectura: la aplicación nunca modifica la base de datos.
        self.db = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row

    def cerrar(self) -> None:
        self.db.close()

    # ---- catálogo

    def conceptos(self) -> list[str]:
        return [f["concepto"] for f in self.db.execute(SQL_CONCEPTOS)]

    def ambitos(self) -> list[dict]:
        """Todos los países y agregados (primero países)."""
        return [dict(f) for f in self.db.execute(SQL_AMBITOS)]

    def conceptos_por_ambito(self) -> dict[str, set[str]]:
        """Para cada ámbito, los conceptos con algún dato (sin estimaciones)."""
        resultado: dict[str, set[str]] = {}
        for f in self.db.execute(SQL_CONCEPTOS_POR_AMBITO):
            resultado.setdefault(f["ambito_id"], set()).add(f["concepto"])
        return resultado

    def cobertura(self) -> list[dict]:
        """Cada indicador con su primer y último año con datos (sin estimaciones)."""
        return [dict(f) for f in self.db.execute(SQL_COBERTURA)]

    def indicadores(self, concepto: str) -> list[dict]:
        filas = [dict(f) for f in self.db.execute(SQL_INDICADORES_DE_CONCEPTO, {"concepto": concepto})]
        if not filas:
            raise ErrorConsulta(f"Concepto desconocido: {concepto}")
        return filas

    def ambito(self, ambito_id: str) -> dict:
        fila = self.db.execute(SQL_AMBITO, {"ambito_id": ambito_id}).fetchone()
        if fila is None:
            raise ErrorConsulta(f"Ámbito desconocido: {ambito_id}")
        return dict(fila)

    def composicion(self, agregado_id: str) -> list[str]:
        """Países del agregado, si la fuente publica su composición (lista vacía si no)."""
        if self.ambito(agregado_id)["tipo"] != "agregado":
            raise ErrorConsulta(f"{agregado_id} no es un agregado")
        return [f["pais_id"] for f in self.db.execute(SQL_COMPOSICION, {"agregado_id": agregado_id})]

    # ---- plantillas

    def series(self, concepto: str, ambito_id: str, desde: int, hasta: int,
               incluir_estimaciones: bool = False) -> list[Serie]:
        """Una serie por cada fuente que tiene datos del concepto en ese ámbito y periodo."""
        if desde > hasta:
            raise ErrorConsulta(f"Periodo inválido: {desde}-{hasta}")
        ambito = self.ambito(ambito_id)
        resultado = []
        for indicador in self.indicadores(concepto):
            filas = self.db.execute(SQL_SERIE, {
                "indicador_id": indicador["indicador_id"], "ambito_id": ambito_id,
                "desde": desde, "hasta": hasta, "incluir_estimaciones": int(incluir_estimaciones),
            }).fetchall()
            if not filas:
                continue
            observaciones = [Observacion(f["anio"], f["valor"], bool(f["es_estimacion"]), f["ubicacion"])
                             for f in filas]
            fuente = dict(self.db.execute(SQL_FUENTE, {"fuente_id": filas[0]["fuente_id"]}).fetchone())
            presentes = {o.anio for o in observaciones}
            resultado.append(Serie(indicador, ambito, fuente, desde, hasta, observaciones,
                                   [a for a in range(desde, hasta + 1) if a not in presentes]))
        return resultado

    def valor(self, concepto: str, ambito_id: str, anio: int, incluir_estimaciones: bool = False) -> list[Serie]:
        """El dato de un año, en todas las fuentes que lo tengan."""
        return self.series(concepto, ambito_id, anio, anio, incluir_estimaciones)

    def variacion(self, concepto: str, ambito_id: str, anio_inicial: int, anio_final: int) -> list[Variacion]:
        """Cambio entre dos años, calculado dentro de cada indicador (nunca entre indicadores)."""
        if anio_inicial >= anio_final:
            raise ErrorConsulta("El año inicial debe ser anterior al final")
        resultado = []
        for serie in self.series(concepto, ambito_id, anio_inicial, anio_final):
            v = serie.valores
            if anio_inicial not in v or anio_final not in v:
                continue
            a, b = v[anio_inicial], v[anio_final]
            if serie.indicador["magnitud"] in ("nivel", "poblacion"):
                if a == 0:
                    continue
                cambio, unidad = (b / a - 1) * 100, "%"
                formula = f"({b} / {a} - 1) × 100"
            else:
                cambio, unidad = b - a, "p. p."
                formula = f"{b} - {a}"
            # La variación solo usa los dos extremos: los años intermedios no intervienen.
            serie.observaciones = [o for o in serie.observaciones if o.anio in (anio_inicial, anio_final)]
            serie.faltan = []
            resultado.append(Variacion(serie, anio_inicial, anio_final, a, b, cambio, unidad, formula))
        return resultado

    def resumen(self, concepto: str, ambito_id: str, desde: int, hasta: int) -> list[Resumen]:
        """Media, mínimo y máximo del periodo para cada fuente."""
        resultado = []
        for serie in self.series(concepto, ambito_id, desde, hasta):
            obs = serie.observaciones
            minimo = min(obs, key=lambda o: o.valor)
            maximo = max(obs, key=lambda o: o.valor)
            resultado.append(Resumen(
                serie, len(obs), statistics.fmean(o.valor for o in obs),
                (minimo.anio, minimo.valor), (maximo.anio, maximo.valor),
                f"media aritmética de {len(obs)} valores anuales"
                + (f" (faltan {len(serie.faltan)} años)" if serie.faltan else ""),
            ))
        return resultado

    def comparar(self, concepto: str, ambitos: list[str], desde: int, hasta: int) -> dict[str, list[Serie]]:
        """Series de varios ámbitos agrupadas por indicador: solo se comparan dentro del mismo indicador."""
        por_indicador: dict[str, list[Serie]] = {}
        for ambito_id in ambitos:
            for serie in self.series(concepto, ambito_id, desde, hasta):
                por_indicador.setdefault(serie.indicador["indicador_id"], []).append(serie)
        return por_indicador
