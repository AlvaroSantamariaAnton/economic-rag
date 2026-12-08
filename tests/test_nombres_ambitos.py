from src.series.nombres_ambitos import nombre_ambito


def test_nombres_en_espanol():
    assert nombre_ambito("CZE", "Czechia") == "República Checa"
    assert nombre_ambito("ESP", "Spain") == "España"
    assert nombre_ambito("fmi:G110", "Advanced Economies") == "Economías avanzadas"
    assert nombre_ambito("bm:TEC").startswith("Europa y Asia central")


def test_ambito_desconocido_conserva_su_nombre():
    assert nombre_ambito("XXX", "Somewhere") == "Somewhere"
    assert nombre_ambito("XXX") == "XXX"
