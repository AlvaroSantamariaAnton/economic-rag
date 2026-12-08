from src.ingesta.fragmentacion import fragmentar, titulo_de_pagina, ventanas
from src.ingesta.limpieza import (
    normalizar_caracteres,
    quitar_cabeceras,
    quitar_lineas_numericas,
    unir_guiones,
)


# ── Limpieza ──────────────────────────────────────────────────────────────

def test_une_palabras_partidas_a_final_de_linea():
    assert unir_guiones("el escenario de ries-\ngo elevaría") == "el escenario de riesgo elevaría"


def test_une_guion_blando():
    assert unir_guiones("costes que se con­\nsideren") == "costes que se consideren"


def test_no_une_rangos_de_anios():
    assert unir_guiones("el periodo 2010-\n2013") == "el periodo 2010-\n2013"


def test_quita_cabeceras_que_solo_cambian_en_el_numero_de_pagina():
    bloques = [(i, f"BANCO DE ESPAÑA {30 + i} INFORME ANUAL\nTexto propio de la página {i}.") for i in range(1, 11)]
    limpios = quitar_cabeceras(bloques)
    assert all("BANCO DE ESPAÑA" not in texto for _, texto in limpios)
    assert all(f"página {i}" in texto for i, texto in limpios)


def test_quita_cabeceras_que_cambian_por_capitulo():
    # 40 páginas: dos capítulos con cabecera distinta (cada una en el 50 % de las páginas).
    bloques = [
        (i, f"BANCO DE ESPAÑA {i} INFORME ANUAL {'1. RASGOS' if i <= 20 else '2. LA CRISIS'}\nContenido {i}.")
        for i in range(1, 41)
    ]
    assert all(texto == f"Contenido {i}." for i, texto in quitar_cabeceras(bloques))


def test_no_quita_nada_en_documentos_muy_cortos():
    bloques = [(1, "Cabecera\nA"), (2, "Cabecera\nB")]
    assert quitar_cabeceras(bloques) == bloques


def test_quita_lineas_de_ejes_de_graficos():
    texto = "La deuda aumentó.\n40 30 20 10\n1970 1972 1974 1976\nEl 75% del PIB en 2013."
    assert quitar_lineas_numericas(texto) == "La deuda aumentó.\nEl 75% del PIB en 2013."


def test_corrige_glifos_mal_codificados():
    assert normalizar_caracteres("1970Œ1988, countries™ debt") == "1970–1988, countries’ debt"


# ── Fragmentación ─────────────────────────────────────────────────────────

def _bloques(n_frases: int, palabras_por_frase: int = 10) -> list[tuple[int, str]]:
    frase = " ".join(["palabra"] * (palabras_por_frase - 1))
    # Una frase por página para poder comprobar los rangos de páginas.
    return [(i + 1, f"Inicio {frase}.") for i in range(n_frases)]


def test_fragmentos_respetan_tamano_y_tienen_rango_de_paginas():
    fragmentos = fragmentar("doc", _bloques(100), "pagina", tamano=50, solapamiento=10, minimo=1)
    assert all(f.n_palabras <= 50 for f in fragmentos)
    assert fragmentos[0].pagina_inicio == 1 and fragmentos[0].pagina_fin == 5
    assert fragmentos[-1].pagina_fin == 100
    assert [f.fragmento_id for f in fragmentos[:2]] == ["doc#0001", "doc#0002"]


def test_fragmentos_consecutivos_se_solapan():
    fragmentos = fragmentar("doc", _bloques(100), "pagina", tamano=50, solapamiento=10, minimo=1)
    # Con frases de 10 palabras y solapamiento 10, cada fragmento repite la última frase del anterior.
    assert fragmentos[1].pagina_inicio == fragmentos[0].pagina_fin


def test_frase_mas_larga_que_el_fragmento_se_trocea():
    texto = " ".join(["palabra"] * 120) + "."
    fragmentos = fragmentar("doc", [(1, texto)], "pagina", tamano=50, solapamiento=10, minimo=1)
    assert [f.n_palabras for f in fragmentos] == [50, 50, 20]


def test_descarta_fragmentos_demasiado_cortos():
    assert fragmentar("doc", [(1, "INFORME ANUAL 2009")], "pagina", minimo=30) == []


def test_txt_usa_parrafos_como_ubicacion():
    fragmento = fragmentar("doc", _bloques(3), "parrafo", tamano=50, minimo=1)[0]
    assert (fragmento.parrafo_inicio, fragmento.parrafo_fin) == (1, 3)
    assert fragmento.pagina_inicio is None


def test_ventanas_siempre_avanzan():
    class F:
        def __init__(self, n):
            self.palabras = ["x"] * n

    rangos = ventanas([F(60), F(60), F(60)], tamano=50, solapamiento=100)
    assert rangos == [(0, 1), (1, 2), (2, 3)]


def test_titulos_de_seccion_van_a_metadatos_y_no_al_texto():
    bloques = [(1, "Introducción breve del artículo."), (2, "## Causas de la crisis"),
               (3, "Primera causa, la deuda."), (4, "## Consecuencias"), (5, "Una consecuencia.")]
    fragmentos = fragmentar("doc", bloques, "parrafo", tamano=4, solapamiento=0, minimo=1)
    assert all("#" not in f.texto for f in fragmentos)
    assert [f.seccion for f in fragmentos] == [None, "Causas de la crisis", "Consecuencias"]
    assert fragmentos[1].parrafo_inicio == 3  # los títulos cuentan como párrafo del fichero


def test_documento_sin_titulos_no_tiene_seccion():
    assert all(f.seccion is None for f in fragmentar("doc", _bloques(10), "pagina", tamano=50, minimo=1))


PROSA = "La crisis internacional interrumpió la trayectoria de crecimiento que se registraba desde 2003."


def test_titulo_de_pagina_seguido_de_prosa_abre_seccion():
    assert titulo_de_pagina(f"Brasil\n{PROSA}") == ("Brasil", True)
    assert titulo_de_pagina(f"Trinidad y Tabago\n{PROSA}") == ("Trinidad y Tabago", True)


def test_titulo_de_pagina_seguido_de_cuadro_o_lista_no_abre_seccion():
    assert titulo_de_pagina("América del Sur\nVenezuela (Rep. Bol. de)\nChile") == ("América del Sur", False)
    assert titulo_de_pagina("Capítulo II\nPolíticas para el empleo") == ("Capítulo II", False)


def test_lineas_que_no_son_titulos_de_pagina():
    assert titulo_de_pagina(f"BRASIL: PRINCIPALES INDICADORES\n{PROSA}") is None  # título de cuadro
    assert titulo_de_pagina(f"Liberalisation and\n{PROSA}") is None  # línea a medias
    assert titulo_de_pagina(f"por el segmento informal.\n{PROSA}") is None  # continuación de frase
    assert titulo_de_pagina(f"Cuadro 3\n{PROSA}") is None  # con cifras
    assert titulo_de_pagina("Brasil") is None  # página de una sola línea


def test_pdf_toma_el_pais_de_la_pagina_como_seccion_hasta_el_siguiente_titulo():
    bloques = [
        (1, f"Argentina\n{PROSA}"), (2, PROSA), (3, f"Brasil\n{PROSA}"), (4, PROSA),
        (5, "Bibliografía\nBanco Mundial (2002)"), (6, PROSA),
    ]
    fragmentos = fragmentar("doc", bloques, "pagina", tamano=14, solapamiento=0, minimo=1)
    secciones = {f.pagina_inicio: f.seccion for f in fragmentos}
    assert secciones == {1: "Argentina", 2: "Argentina", 3: "Brasil", 4: "Brasil", 5: None, 6: None}
    assert fragmentos[2].texto.startswith("Brasil")  # el título también se queda en el texto


def test_txt_no_busca_titulos_de_pagina():
    fragmentos = fragmentar("doc", [(1, f"Brasil\n{PROSA}")], "parrafo", minimo=1)
    assert fragmentos[0].seccion is None


def test_seccion_de_pdf_dura_como_mucho_quince_paginas():
    bloques = [(1, f"Brasil\n{PROSA}")] + [(n, PROSA) for n in range(2, 21)]
    fragmentos = fragmentar("doc", bloques, "pagina", tamano=14, solapamiento=0, minimo=1)
    secciones = {f.pagina_inicio: f.seccion for f in fragmentos}
    assert secciones[15] == "Brasil" and secciones[16] is None and secciones[20] is None
