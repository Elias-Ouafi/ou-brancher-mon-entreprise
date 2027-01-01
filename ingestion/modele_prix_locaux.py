from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.neighbors import BallTree

from ingestion.config import get_settings
from ingestion.prix_locaux import (
    NB_VOISINES,
    QUANTILES,
    RAYON_TERRE_KM,
    VENTES_SQL,
    variables,
)

GRAINE = 0
TIRAGES = 2000
# Comme gold.fct_prix_locaux : sous ce nombre, la médiane du département remplace la commune
MIN_VENTES_COMMUNE = 5


def lire_ventes(connection: duckdb.DuckDBPyConnection) -> dict[str, np.ndarray]:
    return connection.execute(VENTES_SQL).fetchnumpy()


# Une vente n'est décrite que par celles des années d'avant, comme le sera une adresse
def variables_annee(ventes: dict[str, np.ndarray], annee: int) -> np.ndarray:
    avant, jugees = ventes["annee"] < annee, ventes["annee"] == annee
    position = np.radians(np.column_stack([ventes["latitude"], ventes["longitude"]]))
    arbre = BallTree(position[avant], metric="haversine")
    distances, rangs = arbre.query(position[jugees], k=NB_VOISINES)
    return variables(
        ventes["log_surface"][jugees],
        ventes["latitude"][jugees],
        ventes["longitude"][jugees],
        distances * RAYON_TERRE_KM,
        ventes["log_surface"][avant][rangs],
        ventes["log_prix"][avant][rangs],
    )


def apprendre(x: np.ndarray, log_prix: np.ndarray) -> list[HistGradientBoostingRegressor]:
    return [
        HistGradientBoostingRegressor(
            loss="quantile",
            quantile=quantile,
            learning_rate=0.1,
            max_iter=150,
            max_leaf_nodes=31,
            min_samples_leaf=60,
            l2_regularization=5,
            early_stopping=False,
            random_state=GRAINE,
        ).fit(x, log_prix)
        for quantile in QUANTILES
    ]


# Une ligne par nœud, numérotés d'un arbre à l'autre ; le point de départ du modèle est un arbre
# réduit à une feuille
def noeuds(modeles: list[HistGradientBoostingRegressor]) -> dict[str, np.ndarray]:
    lots: list[tuple[np.ndarray, ...]] = []
    debut = 0
    for borne, modele in enumerate(modeles):
        depart = float(np.ravel(modele._baseline_prediction)[0])
        zero = np.zeros(1)
        lots.append(
            (np.array([debut]), np.array([borne]), np.array([True]), zero, zero,
             np.array([debut]), np.array([debut]), np.array([depart]))
        )  # fmt: skip
        debut += 1
        for (arbre,) in modele._predictors:
            n = arbre.nodes
            ids = debut + np.arange(len(n))
            feuille = n["is_leaf"].astype(bool)
            lots.append(
                (
                    ids,
                    np.full(len(n), borne),
                    ids == debut,
                    np.where(feuille, 0, n["feature_idx"]),
                    np.where(feuille, 0, n["num_threshold"]),
                    np.where(feuille, ids, debut + n["left"].astype(np.int64)),
                    np.where(feuille, ids, debut + n["right"].astype(np.int64)),
                    np.where(feuille, n["value"], 0),
                )
            )
            debut += len(n)
    noms = ("noeud", "borne", "racine", "variable", "seuil", "gauche", "droite", "valeur")
    return {
        nom: np.concatenate(valeurs)
        for nom, valeurs in zip(noms, zip(*lots, strict=True), strict=True)
    }


def _ecrire(connection: duckdb.DuckDBPyConnection, modeles: list) -> None:
    table = noeuds(modeles)
    connection.register("arbres", table)
    connection.execute(
        "create or replace table gold.modele_prix_locaux as"
        " select noeud::integer as noeud, borne::tinyint as borne, racine,"
        " variable::tinyint as variable, seuil::double as seuil, gauche::integer as gauche,"
        " droite::integer as droite, valeur::double as valeur from arbres"
    )
    connection.unregister("arbres")


# La première année n'a pas d'année d'avant : elle ne sert que de voisinage
def _apprentissage(
    ventes: dict[str, np.ndarray], annees: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    gardees = [a for a in annees if (ventes["annee"] < a).sum() >= NB_VOISINES]
    if not gardees:
        raise ValueError("trop peu de ventes de locaux pour apprendre un prix")
    return (
        np.concatenate([variables_annee(ventes, a) for a in gardees]),
        np.concatenate([ventes["log_prix"][ventes["annee"] == a] for a in gardees]),
    )


def entrainer(base: Path) -> None:
    with duckdb.connect(str(base)) as connection:
        ventes = lire_ventes(connection)
        _ecrire(connection, apprendre(*_apprentissage(ventes, np.unique(ventes["annee"]))))


def mediane_commune(ventes: dict[str, np.ndarray], annee: int) -> np.ndarray:
    avant, jugees = ventes["annee"] < annee, ventes["annee"] == annee
    prix = ventes["log_prix"][avant]

    def medianes(maille: str, minimum: int) -> dict[str, float]:
        codes, rang, nombre = np.unique(
            ventes[maille][avant].astype(str), return_inverse=True, return_counts=True
        )
        groupes = np.split(prix[np.argsort(rang, kind="stable")], np.cumsum(nombre)[:-1])
        return {
            code: float(np.median(g))
            for code, g in zip(codes, groupes, strict=True)
            if len(g) >= minimum
        }

    communes, departements = medianes("commune", MIN_VENTES_COMMUNE), medianes("departement", 1)
    france = float(np.median(prix))
    return np.array(
        [
            communes.get(c, departements.get(d, france))
            for c, d in zip(
                ventes["commune"][jugees].astype(str),
                ventes["departement"][jugees].astype(str),
                strict=True,
            )
        ]
    )


# Dernière année de ventes, jamais vue à l'apprentissage, face à la médiane affichée sans modèle.
# Intervalle par département entier : deux ventes d'une même ville ne sont pas indépendantes
def evaluer(base: Path) -> dict[str, float]:
    with duckdb.connect(str(base), read_only=True) as connection:
        ventes = lire_ventes(connection)
    annees = np.unique(ventes["annee"])
    annee = int(annees[-1])
    jugees = ventes["annee"] == annee
    vrai = ventes["log_prix"][jugees]
    modeles = apprendre(*_apprentissage(ventes, annees[:-1]))
    x = variables_annee(ventes, annee)
    bas, centre, haut = np.sort([m.predict(x) for m in modeles], axis=0)
    reference = mediane_commune(ventes, annee)
    erreurs = [np.abs(vrai - p) for p in (centre, reference)]
    departement = np.unique(ventes["departement"][jugees].astype(str), return_inverse=True)[1]
    nombre = departement.max() + 1
    tirages = np.random.default_rng(GRAINE).multinomial(
        nombre, np.full(nombre, 1 / nombre), size=TIRAGES
    )
    modele, mediane = (tirages @ np.bincount(departement, weights=e) for e in erreurs)
    gain_bas, gain_haut = np.percentile(1 - modele / mediane, [2.5, 97.5])
    return {
        "annee": annee,
        "ventes": len(vrai),
        "gain": float(1 - erreurs[0].mean() / erreurs[1].mean()),
        "gain_bas": float(gain_bas),
        "gain_haut": float(gain_haut),
        "erreur_mediane": float(np.median(np.abs(np.expm1(centre - vrai)))),
        "erreur_mediane_reference": float(np.median(np.abs(np.expm1(reference - vrai)))),
        "couverture": float(((vrai >= bas) & (vrai <= haut)).mean()),
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    r = evaluer(Path(get_settings().duckdb_path))
    print(
        f"Prix au m² des {r['ventes']} ventes de {r['annee']}, face à la médiane de la commune\n"
        f"Erreur réduite de {100 * r['gain']:.1f} %"
        f" ({100 * r['gain_bas']:.1f} à {100 * r['gain_haut']:.1f}, en logarithme)\n"
        f"Erreur médiane : {100 * r['erreur_mediane']:.0f} %"
        f" au lieu de {100 * r['erreur_mediane_reference']:.0f} %\n"
        f"Ventes dans la fourchette : {100 * r['couverture']:.0f} % (50 % attendus)"
    )


if __name__ == "__main__":
    main()
