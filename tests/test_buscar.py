"""Pruebas de la parte de la búsqueda que no necesita modelos ni índice."""

from src.indice.buscar import Resultado, limitar_por_fuente


def _r(fuente: str, n: int) -> Resultado:
    return Resultado(f"{fuente}#{n}", fuente, "texto", 1.0 - n / 100, {})


def test_limite_por_fuente_conserva_orden_y_descarta_el_exceso():
    resultados = [_r("a", 1), _r("a", 2), _r("b", 3), _r("a", 4), _r("c", 5), _r("b", 6), _r("b", 7)]
    salida = limitar_por_fuente(resultados, 2)
    assert [r.fragmento_id for r in salida] == ["a#1", "a#2", "b#3", "c#5", "b#6"]


def test_limite_por_fuente_no_toca_listas_ya_variadas():
    resultados = [_r("a", 1), _r("b", 2), _r("c", 3)]
    assert limitar_por_fuente(resultados, 2) == resultados


def test_combinar_alterna_busquedas_sin_repetir_y_con_limite():
    from src.indice.buscar import combinar

    a = [_r("a", 1), _r("a", 2), _r("a", 3), _r("b", 4)]
    b = [_r("c", 5), _r("a", 1), _r("d", 6)]
    salida = combinar([a, b], maximo=5, max_por_fuente=2)
    # Alterna: a#1, c#5, a#2, (a#1 repetido), (a#3 supera el límite de a), d#6, b#4
    assert [r.fragmento_id for r in salida] == ["a#1", "c#5", "a#2", "d#6", "b#4"]
    assert len(combinar([a, b], maximo=2)) == 2
    assert combinar([], maximo=5) == []
