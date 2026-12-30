from __future__ import annotations

import sys
from dataclasses import dataclass, fields, replace
from pathlib import Path

import duckdb
import numpy as np
from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from ingestion.config import get_settings

GRAINE = 0
TIRAGES = 500
PART_LISTE = 0.05
# (fenêtres d'apprentissage, fenêtre jugée). 2023-2025 a déjà servi à juger : la relire à chaque
# variable reviendrait à choisir dessus. Le jugement final attend 2026 et 2027
ESSAIS = (((2017,), 2020),)
# Permis sur 4 ans : le seul recul que leur liste, ouverte en 2013, permette pour la fenêtre 2017 ;
# surfaces sur 15 ans : celui de la série communale, ouverte en 2002
VARIABLES = (
    "grands_permis_4_ans",
    "petits_permis_4_ans",
    "grands_permis_4_ans_15_km",
    "petits_permis_4_ans_15_km",
    "surface_15_ans_m2",
    "grandes_annees_15_ans",
    "surface_15_ans_m2_15_km",
    "salaries_industrie",
    "salaries_logistique",
    "salaries_industrie_15_km",
    "salaries_logistique_15_km",
    "population_15_ans_plus",
    "distance_route_km",
    "distance_fret_km",
    "consommation_industrie_mwh",
    "consommation_tertiaire_mwh",
)
SEUIL_RAPPEL, SEUIL_DECOUVERTE = 0.65, 0.55
CALIBRATION = (0.8, 1.25)


@dataclass(frozen=True)
class Fenetre:
    positive: np.ndarray
    departement: np.ndarray
    # Sur 7 ans : une « découverte » est une commune sans grand permis connu
    grands_permis: np.ndarray
    grandes_annees: np.ndarray
    surface: np.ndarray
    population: np.ndarray
    variables: np.ndarray


@dataclass(frozen=True)
class Mesures:
    precision_moyenne: float
    rappel: float
    rappel_decouverte: float
    brier: float | None = None
    # (annoncé, observé) dans les quatre vingtièmes les mieux notés, du plus bas au plus haut
    calibration: tuple[tuple[float, float], ...] = ()


@dataclass(frozen=True)
class Resultat:
    methodes: dict[str, Mesures]
    # Écart combinaison moins référence, intervalle à 95 %
    gain_precision: tuple[float, float]
    gain_rappel: tuple[float, float]
    gain_decouverte: tuple[float, float]


def lire_fenetre(base: Path, annee_debut: int) -> Fenetre:
    with duckdb.connect(str(base), read_only=True) as connection:
        lignes = connection.execute(
            f"select est_positive, code_departement, grands_permis_7_ans, {', '.join(VARIABLES)}"
            " from intermediaire.fct_apprentissage_implantation"
            " where annee_debut = ? and population_15_ans_plus is not null"
            " order by code_insee_commune",
            [annee_debut],
        ).fetchnumpy()

    def nombres(colonne: str) -> np.ndarray:
        return np.ma.filled(np.ma.asarray(lignes[colonne]).astype(float), np.nan)

    return Fenetre(
        positive=np.asarray(lignes["est_positive"], dtype=bool),
        departement=np.asarray(lignes["code_departement"], dtype=str),
        grands_permis=nombres("grands_permis_7_ans"),
        grandes_annees=nombres("grandes_annees_15_ans"),
        surface=nombres("surface_15_ans_m2"),
        population=nombres("population_15_ans_plus"),
        variables=np.column_stack([nombres(c) for c in VARIABLES]),
    )


# Référence à battre, avec le même historique que le modèle : le nombre d'années à 5 000 m² ou
# plus, puis la surface, puis la population
def score_reference(fenetre: Fenetre) -> np.ndarray:
    rangs = np.empty(len(fenetre.population))
    ordre = np.lexsort((fenetre.population, fenetre.surface, fenetre.grandes_annees))
    rangs[ordre] = np.arange(len(rangs))
    return rangs


def rappel_en_tete(positive: np.ndarray, score: np.ndarray, poids: np.ndarray) -> float:
    ordre = np.argsort(-score, kind="stable")
    cumul = np.cumsum(poids[ordre])
    en_tete = cumul <= PART_LISTE * cumul[-1]
    trouvees = poids[ordre] * positive[ordre]
    return float(trouvees[en_tete].sum() / trouvees.sum())


def mesurer(fenetre: Fenetre, score: np.ndarray, *, probabilite: bool = False) -> Mesures:
    poids = np.ones(len(score))
    nouvelles = fenetre.grands_permis == 0
    mesures = Mesures(
        float(average_precision_score(fenetre.positive, score)),
        rappel_en_tete(fenetre.positive, score, poids),
        rappel_en_tete(fenetre.positive[nouvelles], score[nouvelles], poids[nouvelles]),
    )
    if not probabilite:
        return mesures
    vingtiemes = np.array_split(np.argsort(score, kind="stable"), 20)[-4:]
    return replace(
        mesures,
        brier=float(brier_score_loss(fenetre.positive, score)),
        calibration=tuple(
            (float(score[v].mean()), float(fenetre.positive[v].mean())) for v in vingtiemes
        ),
    )


# Par département entier : deux communes voisines ne sont pas deux observations indépendantes
def intervalles_du_gain(
    fenetre: Fenetre, score: np.ndarray, reference: np.ndarray, tirages: int
) -> list[tuple[float, float]]:
    alea = np.random.default_rng(GRAINE)
    departement = np.unique(fenetre.departement, return_inverse=True)[1]
    nombre = departement.max() + 1
    nouvelles = fenetre.grands_permis == 0
    gains = []
    for _ in range(tirages):
        tirage = np.bincount(alea.integers(nombre, size=nombre), minlength=nombre)
        poids = tirage[departement].astype(float)
        if not poids[fenetre.positive & nouvelles].any():
            continue
        precision = [
            average_precision_score(fenetre.positive, s, sample_weight=poids)
            for s in (score, reference)
        ]
        rappel = [rappel_en_tete(fenetre.positive, s, poids) for s in (score, reference)]
        decouverte = [
            rappel_en_tete(fenetre.positive[nouvelles], s[nouvelles], poids[nouvelles])
            for s in (score, reference)
        ]
        gains.append([a - b for a, b in (precision, rappel, decouverte)])
    bas, haut = np.percentile(gains, [2.5, 97.5], axis=0)
    return [(float(b), float(h)) for b, h in zip(bas, haut, strict=True)]


def logistique() -> Pipeline:
    return make_pipeline(
        # Consommation inconnue : la logistique n'accepte pas de vide
        FunctionTransformer(lambda x: np.log1p(np.nan_to_num(x))),
        StandardScaler(),
        LogisticRegression(max_iter=1000),
    )


# Arbres courts et feuilles larges : 700 à 800 communes positives par fenêtre seulement
def arbres() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        learning_rate=0.04,
        max_iter=150,
        max_leaf_nodes=8,
        min_samples_leaf=100,
        l2_regularization=5,
        early_stopping=False,
        random_state=GRAINE,
    )


def foret() -> Pipeline:
    return make_pipeline(
        # Consommation inconnue : une valeur à part, hors du domaine des autres
        FunctionTransformer(lambda x: np.nan_to_num(x, nan=-1)),
        # Sur un seul cœur : en parallèle, l'ordre des additions change le dernier chiffre
        ExtraTreesClassifier(
            n_estimators=300, min_samples_leaf=20, max_features=0.5, random_state=GRAINE
        ),
    )


# Le modèle retenu : la moyenne classe aussi bien que la forêt, la meilleure des trois, et reste
# mieux calibrée. Moyenne des logits : sur des probabilités si basses, celle des probabilités
# suivrait surtout le modèle le plus confiant
class Combinaison:
    def __init__(self) -> None:
        self.modeles = (logistique(), arbres(), foret())

    def fit(self, variables: np.ndarray, positive: np.ndarray) -> Combinaison:
        for modele in self.modeles:
            modele.fit(variables, positive)
        return self

    def predict_proba(self, variables: np.ndarray) -> np.ndarray:
        # Une feuille de la forêt peut ne contenir aucune positive : logit infini sans la borne
        notes = [np.clip(m.predict_proba(variables)[:, 1], 1e-6, 1 - 1e-6) for m in self.modeles]
        logit = np.mean([np.log(p / (1 - p)) for p in notes], axis=0)
        positive = 1 / (1 + np.exp(-logit))
        return np.column_stack([1 - positive, positive])


def probabilites(modele, apprentissage: list[Fenetre], jugee: Fenetre) -> np.ndarray:
    modele.fit(
        np.concatenate([f.variables for f in apprentissage]),
        np.concatenate([f.positive for f in apprentissage]),
    )
    return modele.predict_proba(jugee.variables)[:, 1]


# Chaque commune notée par un modèle qui n'a jamais vu son département
def probabilites_departements_mis_de_cote(
    apprentissage: list[Fenetre], jugee: Fenetre
) -> np.ndarray:
    notes = np.empty(len(jugee.positive))
    for _, exclues in GroupKFold(5).split(jugee.variables, groups=jugee.departement):
        departements = np.unique(jugee.departement[exclues])
        gardees = [_filtrer(f, ~np.isin(f.departement, departements)) for f in apprentissage]
        masque = np.isin(np.arange(len(notes)), exclues)
        notes[exclues] = probabilites(Combinaison(), gardees, _filtrer(jugee, masque))
    return notes


def _filtrer(fenetre: Fenetre, masque: np.ndarray) -> Fenetre:
    return Fenetre(**{c.name: getattr(fenetre, c.name)[masque] for c in fields(Fenetre)})


def evaluer(apprentissage: list[Fenetre], jugee: Fenetre, tirages: int = TIRAGES) -> Resultat:
    reference = score_reference(jugee)
    notes = probabilites(Combinaison(), apprentissage, jugee)
    return Resultat(
        {
            "population": mesurer(jugee, jugee.population),
            "référence": mesurer(jugee, reference),
            "logistique": mesurer(
                jugee, probabilites(logistique(), apprentissage, jugee), probabilite=True
            ),
            "arbres": mesurer(
                jugee, probabilites(arbres(), apprentissage, jugee), probabilite=True
            ),
            "forêt": mesurer(jugee, probabilites(foret(), apprentissage, jugee), probabilite=True),
            "combinaison": mesurer(jugee, notes, probabilite=True),
            "combinaison, dép. non vus": mesurer(
                jugee,
                probabilites_departements_mis_de_cote(apprentissage, jugee),
                probabilite=True,
            ),
        },
        *intervalles_du_gain(jugee, notes, reference, tirages),
    )


# Les conditions d'arrêt de PLAN, sur le modèle retenu
def conditions(resultat: Resultat) -> dict[str, bool]:
    modele = resultat.methodes["combinaison"]
    bas, haut = CALIBRATION
    return {
        "gain sur la référence établi": resultat.gain_precision[0] > 0
        and resultat.gain_rappel[0] > 0,
        f"rappel d'au moins {SEUIL_RAPPEL:.0%}": modele.rappel >= SEUIL_RAPPEL,
        f"découverte d'au moins {SEUIL_DECOUVERTE:.0%}": modele.rappel_decouverte
        >= SEUIL_DECOUVERTE,
        f"observé / annoncé entre {bas} et {haut}": all(
            bas <= observe / annonce <= haut for annonce, observe in modele.calibration
        ),
    }


def formater(annee_debut: int, jugee: Fenetre, resultat: Resultat) -> str:
    lignes = [
        f"Fenêtre {annee_debut}-{annee_debut + 2} : {len(jugee.positive)} communes,"
        f" {jugee.positive.sum()} positives ({jugee.positive.mean():.2%})",
        f"{'méthode':<30}{'précision moy.':>15}{'rappel à 5 %':>14}{'sans permis passé':>19}"
        f"{'Brier':>9}  observé / annoncé, 4 derniers vingtièmes",
    ]
    for nom, m in resultat.methodes.items():
        brier = "" if m.brier is None else f"{m.brier:.4f}"
        rapports = "  ".join(f"{observe / annonce:.2f}" for annonce, observe in m.calibration)
        lignes.append(
            f"{nom:<30}{m.precision_moyenne:>15.3f}{m.rappel:>14.1%}{m.rappel_decouverte:>19.1%}"
            f"{brier:>9}  {rapports}".rstrip()
        )
    (p_bas, p_haut), (r_bas, r_haut) = resultat.gain_precision, resultat.gain_rappel
    d_bas, d_haut = resultat.gain_decouverte
    lignes.append(
        f"Gain de la combinaison sur la référence, à 95 % : précision {p_bas:+.3f} à {p_haut:+.3f},"
        f" rappel {100 * r_bas:+.1f} à {100 * r_haut:+.1f} points,"
        f" découverte {100 * d_bas:+.1f} à {100 * d_haut:+.1f} points"
    )
    lignes += [f"{'oui' if ok else 'NON'} : {c}" for c, ok in conditions(resultat).items()]
    return "\n".join(lignes)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    base = Path(get_settings().duckdb_path)
    for annees, annee_jugee in ESSAIS:
        jugee = lire_fenetre(base, annee_jugee)
        resultat = evaluer([lire_fenetre(base, a) for a in annees], jugee)
        print(formater(annee_jugee, jugee, resultat), end="\n\n")


if __name__ == "__main__":
    main()
