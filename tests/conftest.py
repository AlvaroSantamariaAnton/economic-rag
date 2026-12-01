import pytest

from src.series.__main__ import construir


@pytest.fixture(scope="session")
def ruta_series(tmp_path_factory):
    """Base de datos de series construida una sola vez para toda la sesión de tests."""
    ruta = tmp_path_factory.mktemp("series") / "series.sqlite"
    construir(ruta)
    return ruta
