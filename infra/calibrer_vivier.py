"""Repères du vivier : `python -m infra.calibrer_vivier` (warehouse et réseau requis)."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from statistics import quantiles

import duckdb

from ingestion.config import get_settings
from ingestion.diagnostic.completer import compter_vivier
from ingestion.main_oeuvre import MainOeuvreError, lire_zone_trajet

NB_TIRAGES = 500

# Tirage systématique au prorata des établissements : la répartition décrit là où sont les
# entreprises, pas les communes, dont la moitié n'en compte presque aucune. Sans hasard, donc
# rejouable ; l'ordre par code répartit les tirages dans tous les départements
TIRAGE_SQL = f"""
with communes as (
    select
        dim.code_insee_commune, dim.longitude, dim.latitude,
        sum(tissu.nb_etablissements) as poids
    from gold.fct_tissu_economique as tissu
    inner join silver.dim_commune as dim on dim.code_insee_commune = tissu.code_zone
    where tissu.maille = 'commune' and dim.longitude is not null
    group by all
),
cumul as (
    select
        *, sum(poids) over (order by code_insee_commune) as fin, sum(poids) over () as total
    from communes
)
select code_insee_commune, longitude, latitude, count(*) as nb
from cumul
inner join range({NB_TIRAGES}) as t(k)
    on (k + 0.5) * total / {NB_TIRAGES} > fin - poids
    and (k + 0.5) * total / {NB_TIRAGES} <= fin
group by all
order by code_insee_commune
"""


def mesurer(commune: tuple[str, float, float, int]) -> tuple[str, float | None, int]:
    code, longitude, latitude, nb = commune
    # Cinq minutes en tout ; à cinq fils, la Géoplateforme répond plus lentement
    time.sleep(0.5)
    try:
        zone = lire_zone_trajet(latitude=latitude, longitude=longitude)
    except MainOeuvreError as error:
        print(f"{code} : {error}")
        return code, None, nb
    vivier = compter_vivier(zone)
    return code, vivier.nb_diplomes if vivier.nb_communes else None, nb


def main() -> None:
    with duckdb.connect(str(get_settings().duckdb_path), read_only=True) as connection:
        communes = connection.execute(TIRAGE_SQL).fetchall()
    with ThreadPoolExecutor(2) as fils:
        mesures = list(fils.map(mesurer, communes))
    valeurs = [v for _, v, nb in mesures if v is not None for _ in range(nb)]
    perdus = sum(nb for _, v, nb in mesures if v is None)
    print(f"{len(communes)} communes, {len(valeurs)} tirages mesurés, {perdus} sans mesure")
    print("déciles :", [round(q, -3) for q in quantiles(valeurs, n=10)])
    bas, mediane, haut = quantiles(valeurs, n=4)
    print(f"quart bas {bas:.0f}, médiane {mediane:.0f}, quart haut {haut:.0f}")


if __name__ == "__main__":
    main()
