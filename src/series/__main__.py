"""Construye la base de datos de series: data/generado/series.sqlite.

Uso: python -m src.series

1. Verifica en el inventario (sha256) los ficheros de series.
2. Normaliza cada fuente a formato largo (src/series/normalizar.py).
3. Crea la base de datos desde cero con el esquema de este módulo.

La base de datos es un resultado derivado: se puede borrar y regenerar en
cualquier momento a partir de data/raw/series/ y data/fuentes.csv.
"""

import sqlite3
import sys
from pathlib import Path

import pandas as pd

from src.config import SERIES_SQLITE
from src.inventario import ErrorInventario, cargar_inventario, verificar
from src.series.catalogo import INDICADORES
from src.series.normalizar import Lote, banco_mundial, fmi_weo, maddison

ESQUEMA = """
CREATE TABLE fuentes (
    fuente_id         TEXT PRIMARY KEY,
    titulo            TEXT NOT NULL,
    autor_institucion TEXT NOT NULL,
    url_origen        TEXT NOT NULL,
    fecha_descarga    TEXT NOT NULL,
    fecha_publicacion TEXT,
    fichero           TEXT NOT NULL,
    licencia          TEXT NOT NULL,
    url_licencia      TEXT,
    sha256            TEXT NOT NULL
);
CREATE TABLE indicadores (
    indicador_id  TEXT PRIMARY KEY,
    fuente        TEXT NOT NULL,   -- bm, fmi, mpd
    codigo_origen TEXT NOT NULL,
    nombre        TEXT NOT NULL,
    concepto      TEXT NOT NULL,   -- agrupa indicadores equivalentes de distintas fuentes
    magnitud      TEXT NOT NULL,   -- nivel, tasa, porcentaje_pib, poblacion
    unidad        TEXT NOT NULL,
    precios       TEXT,            -- corrientes, constantes, constantes_ppa
    anio_base     INTEGER,
    moneda        TEXT,
    notas         TEXT
);
CREATE TABLE ambitos (
    ambito_id   TEXT PRIMARY KEY,  -- ISO3 para países; «fuente:código» para agregados
    nombre      TEXT NOT NULL,
    tipo        TEXT NOT NULL CHECK (tipo IN ('pais', 'agregado')),
    fuente      TEXT,              -- fuente que define el agregado
    descripcion TEXT
);
CREATE TABLE composicion (
    agregado_id TEXT NOT NULL REFERENCES ambitos(ambito_id),
    pais_id     TEXT NOT NULL REFERENCES ambitos(ambito_id),
    PRIMARY KEY (agregado_id, pais_id)
);
CREATE TABLE observaciones (
    indicador_id  TEXT NOT NULL REFERENCES indicadores(indicador_id),
    ambito_id     TEXT NOT NULL REFERENCES ambitos(ambito_id),
    anio          INTEGER NOT NULL,
    valor         REAL NOT NULL,
    es_estimacion INTEGER NOT NULL CHECK (es_estimacion IN (0, 1)),  -- 1 = previsión o estimación
    fuente_id     TEXT NOT NULL REFERENCES fuentes(fuente_id),
    ubicacion     TEXT NOT NULL,   -- dónde está el dato en el fichero original
    PRIMARY KEY (indicador_id, ambito_id, anio)
);
CREATE INDEX obs_ambito ON observaciones (ambito_id, anio);
"""


def unir_ambitos(lotes: list[Lote]) -> dict[str, dict]:
    """Un país aparece en varias fuentes: se conserva el nombre de la primera."""
    ambitos = {}
    for lote in lotes:
        for ambito_id, datos in lote.ambitos.items():
            ambitos.setdefault(ambito_id, datos)
    return ambitos


def construir(destino: Path = SERIES_SQLITE) -> dict:
    fuentes = {f.fuente_id: f for f in cargar_inventario() if f.tipo == "serie"}
    for f in fuentes.values():
        verificar(f)

    lotes = [
        banco_mundial(fuentes),
        fmi_weo(fuentes["fmi_weo_2026_10"], fuentes["fmi_weo_estructura"]),
        maddison(fuentes["mpd2023"]),
    ]
    obs = pd.concat([l.observaciones for l in lotes], ignore_index=True)
    ambitos = unir_ambitos(lotes)
    composicion = sorted(set().union(*(l.composicion for l in lotes)))
    avisos = [a for l in lotes for a in l.avisos]

    # Comprobaciones de integridad antes de escribir.
    desconocidos = set(obs["indicador_id"]) - set(INDICADORES)
    if desconocidos or obs["indicador_id"].isna().any():
        raise ValueError(f"Indicadores fuera del catálogo: {desconocidos}")
    sin_ambito = set(obs["ambito_id"]) - set(ambitos)
    if sin_ambito:
        raise ValueError(f"Ámbitos sin definir: {sorted(sin_ambito)[:10]}")
    duplicados = obs.duplicated(["indicador_id", "ambito_id", "anio"])
    if duplicados.any():
        raise ValueError(f"Observaciones duplicadas:\n{obs[duplicados].head()}")

    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.unlink(missing_ok=True)
    with sqlite3.connect(destino) as db:
        db.executescript(ESQUEMA)
        db.executemany(
            "INSERT INTO fuentes VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(f.fuente_id, f.titulo, f.autor_institucion, f.url_origen, f.fecha_descarga, f.fecha_publicacion,
              f.fichero, f.licencia, f.url_licencia, f.sha256) for f in fuentes.values()],
        )
        db.executemany(
            "INSERT INTO indicadores VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(i.indicador_id, i.fuente, i.codigo_origen, i.nombre, i.concepto, i.magnitud, i.unidad,
              i.precios, i.anio_base, i.moneda, i.notas) for i in INDICADORES.values()],
        )
        db.executemany(
            "INSERT INTO ambitos VALUES (?,?,?,?,?)",
            [(a, d["nombre"], d["tipo"], d["fuente"], d["descripcion"]) for a, d in sorted(ambitos.items())],
        )
        db.executemany("INSERT INTO composicion VALUES (?,?)", composicion)
        db.executemany(
            "INSERT INTO observaciones VALUES (?,?,?,?,?,?,?)",
            obs.astype(object).itertuples(index=False, name=None),
        )
    db.close()

    return {
        "observaciones": len(obs),
        "ambitos": len(ambitos),
        "agregados": sum(d["tipo"] == "agregado" for d in ambitos.values()),
        "composicion": len(composicion),
        "avisos": avisos,
        "por_indicador": obs.groupby("indicador_id").agg(
            obs=("valor", "size"), ambitos=("ambito_id", "nunique"),
            desde=("anio", "min"), hasta=("anio", "max"), estimaciones=("es_estimacion", "sum"),
        ),
    }


def main() -> None:
    try:
        resumen = construir()
    except ErrorInventario as e:
        sys.exit(f"Error de inventario: {e}")
    for aviso in resumen.pop("avisos"):
        print(f"Aviso: {aviso}")
    print(resumen.pop("por_indicador").to_string())
    print(resumen)
    print(f"Base de datos: {SERIES_SQLITE}")


if __name__ == "__main__":
    main()
