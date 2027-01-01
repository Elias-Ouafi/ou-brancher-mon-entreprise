from __future__ import annotations

from dataclasses import dataclass

import duckdb
import numpy as np

NB_VOISINES = 100
# Hors du champ des ventes apprises (mêmes bornes que silver) : aucune estimation
SURFACES_M2 = (15, 5000)
RAYON_TERRE_KM = 6371
# Part basse, centre et part haute : une vente sur deux tombe entre les deux bornes
QUANTILES = (0.25, 0.5, 0.75)

VENTES_SQL = """
select
    year(date_mutation) as annee,
    code_insee_commune as commune,
    code_departement as departement,
    latitude,
    longitude,
    ln(surface_bati_m2) as log_surface,
    ln(prix_m2) as log_prix
from silver.fct_ventes_locaux
where latitude is not null
    and longitude is not null
    and date_mutation > (select max(date_mutation) from silver.fct_ventes_locaux) - interval 5 year
order by id_mutation
"""


# Prix attendu à l'adresse pour la surface du projet ; une vente sur deux tombe dans la fourchette
@dataclass(frozen=True, slots=True)
class EstimationPrix:
    prix_m2: float
    prix_m2_bas: float
    prix_m2_haut: float


# Ce que le modèle voit d'un local : sa surface, sa position et les ventes autour, de la plus proche
# à la plus lointaine. Le même calcul sert à l'apprentissage et à l'adresse
def variables(
    log_surface: np.ndarray,
    latitude: np.ndarray,
    longitude: np.ndarray,
    distances_km: np.ndarray,
    log_surfaces: np.ndarray,
    log_prix: np.ndarray,
) -> np.ndarray:
    # Une vente pèse d'autant plus qu'elle est proche et de surface voisine
    poids = np.exp(-(((log_surfaces - log_surface[:, None]) / 0.5) ** 2) / 2)
    poids /= 0.1 + distances_km
    comparables = (poids * log_prix).sum(axis=1) / np.maximum(poids.sum(axis=1), 1e-12)
    return np.column_stack(
        [
            log_surface,
            latitude,
            longitude,
            *(np.median(log_prix[:, :k], axis=1) for k in (5, 20, NB_VOISINES)),
            np.log(0.05 + distances_km[:, 19]),
            comparables,
        ]
    )


def _distances_km(ventes: dict[str, np.ndarray], latitude: float, longitude: float) -> np.ndarray:
    la, lo = np.radians(ventes["latitude"]), np.radians(ventes["longitude"])
    la0, lo0 = np.radians(latitude), np.radians(longitude)
    corde = np.sin((la - la0) / 2) ** 2
    corde += np.cos(la) * np.cos(la0) * np.sin((lo - lo0) / 2) ** 2
    return 2 * RAYON_TERRE_KM * np.arcsin(np.sqrt(corde))


# Les arbres se lisent dans une table : l'application n'embarque pas scikit-learn. Une feuille se
# désigne elle-même comme suite, donc avancer d'un pas de plus n'y change rien
def lire_arbres(connection: duckdb.DuckDBPyConnection, x: np.ndarray) -> np.ndarray:
    n = connection.execute("select * from gold.modele_prix_locaux order by noeud").fetchnumpy()
    position = n["noeud"][n["racine"]]
    while True:
        a_gauche = x[n["variable"][position]] <= n["seuil"][position]
        suite = np.where(a_gauche, n["gauche"][position], n["droite"][position])
        if (suite == position).all():
            break
        position = suite
    return np.bincount(
        n["borne"][position], weights=n["valeur"][position], minlength=len(QUANTILES)
    )


def estimer(
    connection: duckdb.DuckDBPyConnection, latitude: float, longitude: float, surface_m2: float
) -> EstimationPrix | None:
    if not SURFACES_M2[0] <= surface_m2 <= SURFACES_M2[1]:
        return None
    # Table absente : `refresh` lancé sans scikit-learn, la médiane suffit alors
    if not connection.execute(
        "select 1 from duckdb_tables()"
        " where schema_name = 'gold' and table_name = 'modele_prix_locaux'"
    ).fetchone():
        return None
    ventes = connection.execute(VENTES_SQL).fetchnumpy()
    distances = _distances_km(ventes, latitude, longitude)
    if len(distances) < NB_VOISINES:
        return None
    proches = np.argsort(distances, kind="stable")[:NB_VOISINES]
    x = variables(
        np.log([surface_m2]),
        np.array([latitude]),
        np.array([longitude]),
        distances[proches][None],
        ventes["log_surface"][proches][None],
        ventes["log_prix"][proches][None],
    )[0]
    # Trois modèles séparés : rien ne garantit que leurs réponses se suivent
    bas, centre, haut = np.sort(np.exp(lire_arbres(connection, x)))
    return EstimationPrix(float(centre), float(bas), float(haut))
