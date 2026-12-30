from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np

from ingestion.config import get_settings

GRAINE = 0
TIRAGES = 1000
CLASSES = 10
# En dessous, l'ouverture d'un seul commerce fait varier la commune de plusieurs dizaines de %
SEUIL_MWH = 1_000
COLONNES = {
    "entreprises": "consommation_mwh",
    "industrie": "consommation_industrie_mwh",
    "tertiaire": "consommation_tertiaire_mwh",
}
PERMIS = (2022, 2023)
# Contrôle : trop récents pour être construits en 2025, ils ne devraient donner aucun surcroît
PERMIS_RECENTS = (2024, 2025)
# La période d'avant les permis sert de placebo : un écart y trahit une tendance déjà là
AVANT, PENDANT = (2019, 2022), (2022, 2025)


@dataclass(frozen=True)
class Communes:
    avec_permis: np.ndarray
    # Au moins un grand permis pendant la période placebo : tendance déjà lancée
    deja_permis: np.ndarray
    departement: np.ndarray
    consommation: dict[int, np.ndarray]


@dataclass(frozen=True)
class Ecart:
    valeur: float
    tirages: np.ndarray

    @property
    def intervalle(self) -> tuple[float, float]:
        bas, haut = np.percentile(self.tirages, [2.5, 97.5])
        return float(bas), float(haut)

    # Mêmes départements tirés dans les deux périodes : les tirages se retranchent un à un
    def __sub__(self, autre: Ecart) -> Ecart:
        return Ecart(self.valeur - autre.valeur, self.tirages - autre.tirages)


# Une commune sans ligne une année n'a plus d'entreprise raccordée à Enedis : zéro, pas « inconnu »
def lire_communes(base: Path, secteur: str, permis: tuple[int, int] = PERMIS) -> Communes:
    annees = sorted({*AVANT, *PENDANT})
    par_annee = ", ".join(
        f"coalesce(sum({COLONNES[secteur]}) filter (where annee = {a}), 0) as mwh_{a}"
        for a in annees
    )
    with duckdb.connect(str(base), read_only=True) as connection:
        lignes = connection.execute(
            f"""
            with permis as (
                select
                    code_insee_commune,
                    sum(nb_grands_permis) filter (where annee between ? and ?) as grands,
                    sum(nb_grands_permis) filter (where annee >= ? and annee < ?) as deja
                from gold.fct_permis_activite_commune
                group by code_insee_commune
            ),
            conso as (
                select
                    code_insee_commune,
                    any_value(code_departement) as code_departement,
                    {par_annee}
                from intermediaire.fct_conso_activite_commune
                group by code_insee_commune
            )
            select
                conso.*,
                coalesce(permis.grands, 0) > 0 as avec_permis,
                coalesce(permis.deja, 0) > 0 as deja_permis
            from conso
            left join permis using (code_insee_commune)
            order by code_insee_commune
            """,
            [*permis, *AVANT],
        ).fetchnumpy()
    departements = np.asarray(lignes["code_departement"], dtype=str)
    return Communes(
        avec_permis=np.asarray(lignes["avec_permis"], dtype=bool),
        deja_permis=np.asarray(lignes["deja_permis"], dtype=bool),
        departement=np.unique(departements, return_inverse=True)[1],
        consommation={a: np.asarray(lignes[f"mwh_{a}"], dtype=float) for a in annees},
    )


# Les communes à grand permis consomment plus : chacune est comparée à celles de sa classe
def _ecart(
    hausse: np.ndarray, avec_permis: np.ndarray, classe: np.ndarray, poids: np.ndarray
) -> float:
    def par_classe(valeurs: np.ndarray) -> np.ndarray:
        return np.bincount(classe, weights=valeurs, minlength=CLASSES)

    avec, sans = poids * avec_permis, poids * ~avec_permis
    total_avec, total_sans = par_classe(avec), par_classe(sans)
    utiles = (total_avec > 0) & (total_sans > 0)
    differences = (
        par_classe(avec * hausse)[utiles] / total_avec[utiles]
        - par_classe(sans * hausse)[utiles] / total_sans[utiles]
    )
    return float(np.average(differences, weights=total_avec[utiles]))


# Écart de croissance entre communes avec et sans grand permis, tiré par département entier.
# Croissance rapportée à la moyenne des deux années : bornée à ± 200 %, définie quand tout ferme
def mesurer(
    communes: Communes, periode: tuple[int, int], seuil: float = SEUIL_MWH, tirages: int = TIRAGES
) -> Ecart:
    debut, fin = (communes.consommation[a] for a in periode)
    gardees = debut >= seuil
    avant, apres = debut[gardees], fin[gardees]
    avec_permis, departement = communes.avec_permis[gardees], communes.departement[gardees]
    hausse = 2 * (apres - avant) / (apres + avant)
    bornes = np.quantile(avant[avec_permis], np.linspace(0, 1, CLASSES + 1)[1:-1])
    classe = np.searchsorted(bornes, avant)
    alea = np.random.default_rng(GRAINE)
    nombre = communes.departement.max() + 1
    valeurs = []
    for _ in range(tirages):
        tirage = np.bincount(alea.integers(nombre, size=nombre), minlength=nombre)
        valeurs.append(_ecart(hausse, avec_permis, classe, tirage[departement].astype(float)))
    return Ecart(
        _ecart(hausse, avec_permis, classe, np.ones(len(hausse))),
        np.array(valeurs),
    )


# Sans les communes déjà lancées : reste-t-il un effet quand le grand permis est une nouveauté ?
def premiers_permis(communes: Communes) -> Communes:
    neuves = ~communes.deja_permis
    return Communes(
        communes.avec_permis[neuves],
        communes.deja_permis[neuves],
        communes.departement[neuves],
        {annee: mwh[neuves] for annee, mwh in communes.consommation.items()},
    )


def formater(ecart: Ecart) -> str:
    bas, haut = ecart.intervalle
    return f"{100 * ecart.valeur:+.1f} ({100 * bas:+.1f} à {100 * haut:+.1f})"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    base = Path(get_settings().duckdb_path)
    entreprises = lire_communes(base, "entreprises")
    cas = {
        "entreprises": entreprises,
        "industrie": lire_communes(base, "industrie"),
        "tertiaire": lire_communes(base, "tertiaire"),
        "premier grand permis": premiers_permis(entreprises),
        f"permis {PERMIS_RECENTS[0]}-{PERMIS_RECENTS[1]}": lire_communes(
            base, "entreprises", PERMIS_RECENTS
        ),
    }
    print(
        f"Croissance de la consommation : communes à grand permis {PERMIS[0]}-{PERMIS[1]} moins"
        " communes de même consommation,\nen points, intervalle à 95 % par département\n"
        f"{'':<22}{f'{PENDANT[0]}-{PENDANT[1]}':>24}{f'{AVANT[0]}-{AVANT[1]}':>24}{'surcroît':>24}"
    )
    for nom, communes in cas.items():
        pendant, avant = mesurer(communes, PENDANT), mesurer(communes, AVANT)
        colonnes = (formater(e) for e in (pendant, avant, pendant - avant))
        print(f"{nom:<22}" + "".join(f"{c:>24}" for c in colonnes))


if __name__ == "__main__":
    main()
