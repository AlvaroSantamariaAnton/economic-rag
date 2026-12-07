"""Agregados equivalentes entre fuentes.

Cada fuente publica sus propios agregados regionales (la zona euro es «bm:EMU» en
el Banco Mundial y «fmi:G163» en el FMI) y cada uno solo tiene datos de su fuente.
Para no elegir una fuente en silencio, cuando la interpretación pide uno de estos
agregados el código añade los equivalentes de las demás fuentes.

«Equivalente» significa que cubren la misma región con el mismo nombre; su
composición exacta puede diferir, por eso la respuesta muestra cada serie con el
nombre de su agregado y su fuente, sin mezclarlas. Solo se incluyen grupos cuya
cobertura es claramente la misma región; los parecidos pero distintos (por ejemplo,
«South Asia» y «South and South East Asia») no se agrupan.
"""

GRUPOS = {
    "mundo": ["bm:WLD", "fmi:G001", "mpd:world"],
    "zona_euro": ["bm:EMU", "fmi:G163"],
    "union_europea": ["bm:EUU", "fmi:G998"],
    "america_latina": ["bm:LCN", "fmi:G205", "mpd:latin_america"],
    "africa_subsahariana": ["bm:SSF", "fmi:G603", "mpd:sub_saharan_africa"],
    "oriente_medio_y_norte_de_africa": ["bm:MEA", "mpd:middle_east_and_north_africa"],
    "asia_oriental": ["bm:EAS", "mpd:east_asia"],
}

_GRUPO_DE = {ambito: grupo for grupo, ambitos in GRUPOS.items() for ambito in ambitos}


def con_equivalentes(ambitos: list[str]) -> list[str]:
    """Los ámbitos pedidos seguidos de sus equivalentes de otras fuentes, sin repetidos."""
    salida = []
    for a in ambitos:
        for b in [a] + GRUPOS.get(_GRUPO_DE.get(a, ""), []):
            if b not in salida:
                salida.append(b)
    return salida
