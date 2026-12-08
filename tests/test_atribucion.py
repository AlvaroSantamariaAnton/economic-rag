from src.consulta.paises import paises_en
from src.consulta.responder import comprobar_atribucion

EVIDENCIAS = """[D1] Documento: «Estudio Económico 2008-2009», CEPAL. Ubicación: pág. 119.
Texto: El efecto más notorio de la crisis fue la pronunciada caída del PIB (-3,6%).

[D2] Documento: «Transition Report 2009», BERD. Ubicación: pág. 57.
Texto: Exports slowed, in turn slowing growth in the Czech Republic and Hungary.

[D3] Documento: «Estudio Económico 2008-2009», CEPAL. Ubicación: sección «Brasil», pág. 119.
Texto: La tasa de interés subió del 40,4% al 43,3%.

[N1] Cifra: Crecimiento del PIB real — Czechia (CZE). Fuente: Banco Mundial.
Datos: 2009: -4.80.

DATOS NO DISPONIBLES (declararlos en la respuesta): inflación de Chequia antes de 1995."""


def test_reconoce_nombres_en_espanol_ingles_y_gentilicios():
    assert set(paises_en("la República Checa, Czechia y la economía checa")) == {"CZE"}
    assert set(paises_en("La economía brasileña y Brazil")) == {"BRA"}
    assert set(paises_en("Corea del Norte frente a Corea del Sur")) == {"PRK", "KOR"}
    assert set(paises_en("Alemania Oriental")) == {"RDA"}
    assert set(paises_en("EE. UU. y Estados Unidos")) == {"USA"}


def test_palabras_corrientes_no_son_paises():
    assert paises_en("las tasas irán bajando y se usa el chile en la cocina") == {}


def test_dato_atribuido_a_un_pais_que_la_evidencia_no_nombra():
    texto = "En la República Checa el PIB cayó un 3,6 % en el último trimestre. [D1]"
    avisos = comprobar_atribucion(texto, EVIDENCIAS)
    assert avisos and "República Checa" in avisos[0] and "[D1]" in avisos[0]


def test_pais_nombrado_en_la_evidencia_citada_vale():
    texto = "Las exportaciones de la República Checa se frenaron. [D2] Su PIB cayó un -4,80 % en 2009. [N1]"
    assert comprobar_atribucion(texto, EVIDENCIAS) == []


def test_la_seccion_cuenta_como_respaldo():
    assert comprobar_atribucion("En Brasil el tipo de interés subió al 43,3 %. [D3]", EVIDENCIAS) == []
    assert comprobar_atribucion("En la República Checa el tipo subió al 43,3 %. [D3]", EVIDENCIAS)


def test_basta_con_una_de_las_evidencias_citadas():
    assert comprobar_atribucion("La República Checa sufrió la crisis. [D1][D2]", EVIDENCIAS) == []


def test_frase_sin_cita_no_se_comprueba():
    texto = "No hay datos de inflación de la República Checa antes de 1995. La crisis fue global. [D1]"
    assert comprobar_atribucion(texto, EVIDENCIAS) == []


def test_frase_sin_pais_no_se_comprueba():
    assert comprobar_atribucion("La caída del PIB fue la mayor desde 1990. [D1]", EVIDENCIAS) == []


def test_paises_exentos_no_se_comprueban():
    texto = "Estados Unidos no adoptó el euro en 2002. [D1]"
    assert comprobar_atribucion(texto, EVIDENCIAS)
    assert comprobar_atribucion(texto, EVIDENCIAS, exentos={"USA"}) == []


def test_solo_hay_exentos_si_se_corrige_una_premisa():
    from types import SimpleNamespace
    from src.consulta.responder import paises_exentos
    pregunta = "¿Por qué Estados Unidos adoptó el euro en 2002?"
    assert paises_exentos(pregunta, SimpleNamespace(premisa_corregida="No lo adoptó.")) == {"USA"}
    assert paises_exentos(pregunta, SimpleNamespace(premisa_corregida=None)) == set()
    # Sin premisa corregida (caso checo), el país de la pregunta se sigue comprobando.
    checa = "¿Cómo afectó la crisis de 2008 a la República Checa?"
    assert paises_exentos(checa, SimpleNamespace(premisa_corregida=None)) == set()


def test_formas_del_verbo_servir_no_son_serbia():
    assert paises_en("El oro servía de respaldo al dólar") == {}
    assert set(paises_en("Serbia y la economía serbia")) == {"SRB"}
