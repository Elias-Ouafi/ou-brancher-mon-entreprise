from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from ingestion.config import get_settings

GRAINE = 0
TIRAGES = 500
PART_LISTE = 0.05
# (fenêtre d'apprentissage, fenêtre jugée, années d'historique) : réglage, puis contrôle final
ESSAIS = ((2017, 2020, 4), (2020, 2023, 7))


@dataclass(frozen=True)
class Fenetre:
    positive: np.ndarray
    departement: np.ndarray
    grands_permis: np.ndarray
    population: np.ndarray
    variables: np.ndarray


@dataclass(frozen=True)
class Mesures:
    precision_moyenne: float
    rappel: float
    rappel_decouverte: float


@dataclass(frozen=True)
class Resultat:
    methodes: dict[str, Mesures]
    # Écart logistique moins référence, intervalle à 95 %
    gain_precision: tuple[float, float]
    gain_rappel: tuple[float, float]
    brier: float
    # (annoncé, observé) dans les quatre vingtièmes les mieux notés, du plus bas au plus haut
    calibration: list[tuple[float, float]]


def lire_fenetre(base: Path, annee_debut: int, historique: int) -> Fenetre:
    permis = [
        f"{taille}_permis_{historique}_ans{zone}"
        for zone in ("", "_15_km")
        for taille in ("grands", "petits")
    ]
    colonnes = [*permis, "population_15_ans_plus", "distance_route_km", "distance_fret_km"]
    with duckdb.connect(str(base), read_only=True) as connection:
        lignes = connection.execute(
            f"select est_positive, code_departement, {', '.join(colonnes)}"
            " from gold.fct_apprentissage_implantation"
            " where annee_debut = ? and population_15_ans_plus is not null"
            " order by code_insee_commune",
            [annee_debut],
        ).fetchnumpy()
    variables = np.column_stack([np.ma.filled(lignes[c].astype(float), np.nan) for c in colonnes])
    return Fenetre(
        positive=np.asarray(lignes["est_positive"], dtype=bool),
        departement=np.unique(
            np.asarray(lignes["code_departement"], dtype=str), return_inverse=True
        )[1],
        grands_permis=variables[:, 0],
        population=variables[:, 4],
        variables=variables,
    )


# Référence à battre : d'abord les communes qui ont déjà eu de grands permis, puis les plus peuplées
def score_reference(fenetre: Fenetre) -> np.ndarray:
    rangs = np.empty(len(fenetre.population))
    rangs[np.lexsort((fenetre.population, fenetre.grands_permis))] = np.arange(len(rangs))
    return rangs


def rappel_en_tete(positive: np.ndarray, score: np.ndarray, poids: np.ndarray) -> float:
    ordre = np.argsort(-score, kind="stable")
    cumul = np.cumsum(poids[ordre])
    en_tete = cumul <= PART_LISTE * cumul[-1]
    trouvees = poids[ordre] * positive[ordre]
    return float(trouvees[en_tete].sum() / trouvees.sum())


def mesurer(fenetre: Fenetre, score: np.ndarray) -> Mesures:
    poids = np.ones(len(score))
    nouvelles = fenetre.grands_permis == 0
    return Mesures(
        float(average_precision_score(fenetre.positive, score)),
        rappel_en_tete(fenetre.positive, score, poids),
        rappel_en_tete(fenetre.positive[nouvelles], score[nouvelles], poids[nouvelles]),
    )


# Par département entier : deux communes voisines ne sont pas deux observations indépendantes
def intervalles_du_gain(
    fenetre: Fenetre, score: np.ndarray, reference: np.ndarray, tirages: int
) -> tuple[tuple[float, float], tuple[float, float]]:
    alea = np.random.default_rng(GRAINE)
    nombre = fenetre.departement.max() + 1
    gains = []
    for _ in range(tirages):
        tirage = np.bincount(alea.integers(nombre, size=nombre), minlength=nombre)
        poids = tirage[fenetre.departement].astype(float)
        if not poids[fenetre.positive].any():
            continue
        precision = [
            average_precision_score(fenetre.positive, s, sample_weight=poids)
            for s in (score, reference)
        ]
        rappel = [rappel_en_tete(fenetre.positive, s, poids) for s in (score, reference)]
        gains.append((precision[0] - precision[1], rappel[0] - rappel[1]))
    bas, haut = np.percentile(gains, [2.5, 97.5], axis=0)
    return (float(bas[0]), float(haut[0])), (float(bas[1]), float(haut[1]))


def evaluer(apprentissage: Fenetre, jugee: Fenetre, tirages: int = TIRAGES) -> Resultat:
    modele = make_pipeline(
        FunctionTransformer(np.log1p), StandardScaler(), LogisticRegression(max_iter=1000)
    )
    modele.fit(apprentissage.variables, apprentissage.positive)
    probabilite = modele.predict_proba(jugee.variables)[:, 1]
    reference = score_reference(jugee)
    vingtiemes = np.array_split(np.argsort(probabilite, kind="stable"), 20)[-4:]
    gain_precision, gain_rappel = intervalles_du_gain(jugee, probabilite, reference, tirages)
    return Resultat(
        methodes={
            "population": mesurer(jugee, jugee.population),
            "référence": mesurer(jugee, reference),
            "logistique": mesurer(jugee, probabilite),
        },
        gain_precision=gain_precision,
        gain_rappel=gain_rappel,
        brier=float(brier_score_loss(jugee.positive, probabilite)),
        calibration=[
            (float(probabilite[v].mean()), float(jugee.positive[v].mean())) for v in vingtiemes
        ],
    )


def formater(annee_debut: int, jugee: Fenetre, resultat: Resultat) -> str:
    lignes = [
        f"Fenêtre {annee_debut}-{annee_debut + 2} : {len(jugee.positive)} communes,"
        f" {jugee.positive.sum()} positives ({jugee.positive.mean():.2%})",
        f"{'méthode':<12}{'précision moy.':>16}{'rappel à 5 %':>14}{'sans permis passé':>19}",
    ]
    lignes += [
        f"{nom:<12}{m.precision_moyenne:>16.3f}{m.rappel:>14.1%}{m.rappel_decouverte:>19.1%}"
        for nom, m in resultat.methodes.items()
    ]
    (p_bas, p_haut), (r_bas, r_haut) = resultat.gain_precision, resultat.gain_rappel
    lignes += [
        f"Gain sur la référence, à 95 % : précision {p_bas:+.3f} à {p_haut:+.3f},"
        f" rappel {100 * r_bas:+.1f} à {100 * r_haut:+.1f} points",
        f"Brier : {resultat.brier:.4f}",
        "Calibration, quatre derniers vingtièmes (annoncé / observé) : "
        + ", ".join(f"{a:.1%} / {o:.1%}" for a, o in resultat.calibration),
    ]
    return "\n".join(lignes)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    base = Path(get_settings().duckdb_path)
    for annee_apprentissage, annee_jugee, historique in ESSAIS:
        jugee = lire_fenetre(base, annee_jugee, historique)
        resultat = evaluer(lire_fenetre(base, annee_apprentissage, historique), jugee)
        print(formater(annee_jugee, jugee, resultat), end="\n\n")


if __name__ == "__main__":
    main()
