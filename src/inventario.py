"""Lectura y verificación del inventario de fuentes (data/fuentes.csv).

El inventario es la única puerta de entrada al sistema: solo se procesan las
fuentes registradas, y cada fichero debe coincidir con su huella sha256.
"""

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path

from src.config import DATA, INVENTARIO, RAW


@dataclass(frozen=True)
class Fuente:
    fuente_id: str
    tipo: str
    formato: str
    titulo: str
    autor_institucion: str
    fecha_publicacion: str
    url_origen: str
    fecha_descarga: str
    fichero: str
    idioma: str
    licencia: str
    url_licencia: str
    redistribuible: str
    cobertura_temporal: str
    temas: str
    sha256: str
    notas: str

    @property
    def ruta(self) -> Path:
        return DATA / self.fichero


class ErrorInventario(Exception):
    """Inventario incoherente con los ficheros en disco."""


def cargar_inventario(ruta: Path = INVENTARIO) -> list[Fuente]:
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        fuentes = [Fuente(**fila) for fila in csv.DictReader(f, delimiter=";")]
    ids = [f.fuente_id for f in fuentes]
    duplicados = {i for i in ids if ids.count(i) > 1}
    if duplicados:
        raise ErrorInventario(f"fuente_id duplicados en el inventario: {sorted(duplicados)}")
    return fuentes


def sha256_de(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def verificar(fuente: Fuente) -> Path:
    """Devuelve la ruta del fichero si existe y su sha256 coincide."""
    if not fuente.ruta.is_file():
        raise ErrorInventario(f"{fuente.fuente_id}: no existe el fichero {fuente.fichero}")
    if sha256_de(fuente.ruta) != fuente.sha256:
        raise ErrorInventario(
            f"{fuente.fuente_id}: el sha256 de {fuente.fichero} no coincide con el inventario "
            "(el fichero ha cambiado o el inventario está desactualizado)"
        )
    return fuente.ruta


def ficheros_sin_registrar(fuentes: list[Fuente]) -> list[Path]:
    """Ficheros presentes en data/raw que no figuran en el inventario."""
    registrados = {f.ruta.resolve() for f in fuentes}
    return sorted(
        p for p in RAW.rglob("*")
        if p.is_file() and p.name != ".gitkeep" and not p.name.startswith("~$")
        and p.resolve() not in registrados
    )
