from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, fields
from pathlib import Path

import duckdb
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from ingestion.config import get_settings

# Une cohorte n'apprend que de celles dont les trois ans étaient finis à son 1er janvier. Le choix
# du modèle se fait sur la moyenne de quatre cohortes : la survie nationale change d'une année à
# l'autre, une seule cohorte départagerait au hasard. 2022 a déjà servi à juger : elle n'entre ni
# dans un choix ni dans un nouveau jugement. 2023 juge une seule fois le modèle choisi
PREMIERE_COHORTE = 2014
ESSAIS = (2018, 2019, 2020, 2021)
JUGEMENT = 2023
GRAINE = 0
TIRAGES = 2000
PLIS = 5
# Seuils de réussite, tous exigés pour afficher une probabilité ; objectifs de projet, sans norme
ECART_UTILE = 0.05
CALIBRATION = (0.8, 1.25)

# Connues au 1er janvier de l'année d'ouverture (test dbt `assert_survie_sans_fuite`). Routes, fret,
# prix et diplômes sont exclus : le warehouse n'en a pas de valeur passée assez ancienne
VARIABLES_LIEU = (
    "ecart_zone",
    "ecart_zone_secteur",
    "ecart_commune",
    "ouvertures_zone_3_ans",
    "ouvertures_commune_3_ans",
    "evolution_ouvertures_zone",
    "specialisation_zone",
    "salaries_industrie",
    "salaries_logistique",
    "surface_activite_5_ans_m2",
    "consommation_industrie_mwh",
    "consommation_tertiaire_mwh",
)
# Très étalées : leur ordre de grandeur compte, pas l'écart entre deux grandes villes
_EN_LOG = tuple(
    k for k, nom in enumerate(VARIABLES_LIEU) if not nom.startswith(("ecart", "evol", "special"))
)


def cohortes_connues(jugee: int) -> tuple[int, ...]:
    return tuple(range(PREMIERE_COHORTE, jugee - 3))


# Une ligne par commune, activité et type : `ouvertures` établissements, dont `actives` à 3 ans
@dataclass(frozen=True)
class Cohorte:
    ouvertures: np.ndarray
    actives: np.ndarray
    departement: np.ndarray
    # Activité et type d'ouverture réunis : le groupe à l'intérieur duquel on compare les lieux
    secteur: np.ndarray
    antenne: np.ndarray
    taux_secteur: np.ndarray
    ecart_activite: np.ndarray
    lieu: np.ndarray

    @property
    def variables(self) -> np.ndarray:
        return np.column_stack(
            [_logit(self.taux_secteur), self.antenne, self.ecart_activite, self.lieu]
        )


@dataclass(frozen=True)
class Mesures:
    log_perte: float
    brier: float
    # Gain relatif de log-perte sur la survie passée du secteur, intervalle à 95 %
    gain: float
    gain_bas: float
    gain_haut: float
    # Survie observée : cinquième des lieux les mieux notés moins cinquième des moins bien notés, à
    # activité et type égaux
    ecart: float
    ecart_bas: float
    ecart_haut: float
    # (fermetures annoncées, observées) par dixième, du moins au plus risqué
    calibration: tuple[tuple[float, float], ...]


def lire_cohortes(base: Path, annees: tuple[int, ...]) -> Cohorte:
    with duckdb.connect(str(base), read_only=True) as connection:
        lignes = connection.execute(
            "select nb_ouvertures, nb_actives_3_ans, code_departement, code_naf, type_ouverture,"
            f" taux_secteur, ecart_activite, {', '.join(VARIABLES_LIEU)}"
            " from intermediaire.fct_apprentissage_survie where cohorte in (select unnest(?))"
            " order by cohorte, code_insee_commune, code_naf, type_ouverture",
            [list(annees)],
        ).fetchnumpy()

    def nombres(colonne: str) -> np.ndarray:
        return np.ma.filled(np.ma.asarray(lignes[colonne]).astype(float), np.nan)

    types = np.asarray(lignes["type_ouverture"], dtype=str)
    return Cohorte(
        ouvertures=nombres("nb_ouvertures"),
        actives=nombres("nb_actives_3_ans"),
        departement=np.asarray(lignes["code_departement"], dtype=str),
        secteur=np.char.add(np.asarray(lignes["code_naf"], dtype=str), types),
        antenne=(types == "antenne").astype(float),
        taux_secteur=nombres("taux_secteur"),
        ecart_activite=nombres("ecart_activite"),
        lieu=np.column_stack([nombres(c) for c in VARIABLES_LIEU]),
    )


def _filtrer(cohorte: Cohorte, masque: np.ndarray) -> Cohorte:
    return Cohorte(**{c.name: getattr(cohorte, c.name)[masque] for c in fields(Cohorte)})


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


# Références : la survie passée de l'activité, au code complet, et du type, sans le lieu ;
# puis la même avec l'écart passé de la zone d'emploi, déjà ramené vers zéro quand elle compte peu
# d'ouvertures. Elles apprennent sur les mêmes cohortes que le modèle : la survie monte d'année en
# année, et un taux passé laissé brut prêterait au lieu un gain qui ne vient que de ce rattrapage
SECTEUR, ZONE = "secteur", "secteur et zone"
# Rang de la première variable du lieu
_LIEU = 3
_COLONNES_REFERENCE = {
    SECTEUR: [0, 1, 2],
    ZONE: [
        0,
        1,
        2,
        *(_LIEU + VARIABLES_LIEU.index(v) for v in ("ecart_zone", "ecart_zone_secteur")),
    ],
}


def reference(nom: str, apprentissage: Cohorte, jugee: Cohorte) -> np.ndarray:
    colonnes = _COLONNES_REFERENCE[nom]
    modele = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    _apprendre(modele, apprentissage, colonnes)
    return modele.predict_proba(jugee.variables[:, colonnes])[:, 1]


def _en_log(x: np.ndarray) -> np.ndarray:
    x = np.nan_to_num(x)
    colonnes = [_LIEU + k for k in _EN_LOG]
    x[:, colonnes] = np.log1p(x[:, colonnes])
    return x


def logistique():
    return make_pipeline(
        FunctionTransformer(_en_log), StandardScaler(), LogisticRegression(max_iter=1000)
    )


# Arbres courts et feuilles larges : le signal du lieu est faible, un arbre profond l'inventerait
def arbres() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        learning_rate=0.05,
        max_iter=150,
        max_leaf_nodes=8,
        min_samples_leaf=500,
        l2_regularization=5,
        early_stopping=False,
        random_state=GRAINE,
    )


# Chaque ligne compte pour ses établissements actifs, puis pour ses fermetures
def _apprendre(modele, cohorte: Cohorte, colonnes: list[int] | slice = slice(None)):
    x = np.concatenate([cohorte.variables[:, colonnes]] * 2)
    y = np.repeat([1, 0], len(cohorte.ouvertures))
    poids = np.concatenate([cohorte.actives, cohorte.ouvertures - cohorte.actives])
    garde = poids > 0
    etape = "logisticregression__sample_weight" if hasattr(modele, "steps") else "sample_weight"
    return modele.fit(x[garde], y[garde], **{etape: poids[garde]})


def _logistique(apprentissage: Cohorte, jugee: Cohorte) -> np.ndarray:
    return _apprendre(logistique(), apprentissage).predict_proba(jugee.variables)[:, 1]


def _arbres(apprentissage: Cohorte, jugee: Cohorte) -> np.ndarray:
    return _apprendre(arbres(), apprentissage).predict_proba(jugee.variables)[:, 1]


def _moyenne(apprentissage: Cohorte, jugee: Cohorte) -> np.ndarray:
    notes = [f(apprentissage, jugee) for f in (_logistique, _arbres)]
    return 1 / (1 + np.exp(-np.mean([_logit(p) for p in notes], axis=0)))


MODELES = {"logistique": _logistique, "arbres": _arbres, "moyenne des deux": _moyenne}


# Chaque département noté par un modèle qui n'en a vu aucune ouverture
def departements_non_vus(nom: str, apprentissage: Cohorte, jugee: Cohorte) -> np.ndarray:
    notes = np.empty(len(jugee.ouvertures))
    for _, exclues in GroupKFold(PLIS).split(notes, groups=jugee.departement):
        vus = ~np.isin(apprentissage.departement, np.unique(jugee.departement[exclues]))
        masque = np.isin(np.arange(len(notes)), exclues)
        notes[exclues] = MODELES[nom](_filtrer(apprentissage, vus), _filtrer(jugee, masque))
    return notes


def _pertes(cohorte: Cohorte, p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-4, 1 - 1e-4)
    fermees = cohorte.ouvertures - cohorte.actives
    return -(cohorte.actives * np.log(p) + fermees * np.log(1 - p))


# Position du lieu parmi les ouvertures de même activité et de même type, de 0 à 1
def _rang_dans_secteur(cohorte: Cohorte, p: np.ndarray) -> np.ndarray:
    # Départage au hasard : à note égale, l'ordre des codes de commune trierait les régions
    alea = np.random.default_rng(GRAINE).random(len(p))
    ordre = np.lexsort((alea, p, cohorte.secteur))
    poids = cohorte.ouvertures[ordre]
    _, debuts, groupe = np.unique(cohorte.secteur[ordre], return_index=True, return_inverse=True)
    cumul = np.cumsum(poids) - poids / 2
    avant = np.concatenate([[0], np.cumsum(poids)])[debuts]
    totaux = np.add.reduceat(poids, debuts)
    rangs = np.empty(len(p))
    rangs[ordre] = (cumul - avant[groupe]) / totaux[groupe]
    return rangs


def _par_departement(cohorte: Cohorte, valeurs: np.ndarray) -> np.ndarray:
    return np.bincount(np.unique(cohorte.departement, return_inverse=True)[1], weights=valeurs)


# Tirage de départements entiers : deux ouvertures d'une même ville ne sont pas indépendantes
def _tirages(cohorte: Cohorte) -> np.ndarray:
    nombre = len(np.unique(cohorte.departement))
    alea = np.random.default_rng(GRAINE)
    return alea.multinomial(nombre, np.full(nombre, 1 / nombre), size=TIRAGES)


def gain_relatif(
    cohorte: Cohorte, p: np.ndarray, p_reference: np.ndarray
) -> tuple[float, float, float]:
    modele = _par_departement(cohorte, _pertes(cohorte, p))
    base = _par_departement(cohorte, _pertes(cohorte, p_reference))
    tirages = _tirages(cohorte)
    gains = 1 - (tirages @ modele) / (tirages @ base)
    bas, haut = np.percentile(gains, [2.5, 97.5])
    return float(1 - modele.sum() / base.sum()), float(bas), float(haut)


def ecart_entre_lieux(cohorte: Cohorte, p: np.ndarray) -> tuple[float, float, float]:
    rangs = _rang_dans_secteur(cohorte, p)
    tirages = _tirages(cohorte)
    survie, survie_tiree = [], []
    for masque in (rangs >= 0.8, rangs < 0.2):
        actives = _par_departement(cohorte, cohorte.actives * masque)
        ouvertures = _par_departement(cohorte, cohorte.ouvertures * masque)
        survie.append(actives.sum() / ouvertures.sum())
        survie_tiree.append((tirages @ actives) / np.maximum(tirages @ ouvertures, 1))
    bas, haut = np.percentile(survie_tiree[0] - survie_tiree[1], [2.5, 97.5])
    return float(survie[0] - survie[1]), float(bas), float(haut)


def mesurer(cohorte: Cohorte, p: np.ndarray, p_secteur: np.ndarray) -> Mesures:
    n, actives = cohorte.ouvertures, cohorte.actives
    ordre = np.argsort(-p, kind="stable")
    dixieme = np.minimum((np.cumsum(n[ordre]) - n[ordre] / 2) / n.sum() * 10, 9).astype(int)
    calibration = []
    for k in range(10):
        i = ordre[dixieme == k]
        total = n[i].sum()
        # Une référence qui ne connaît que le secteur donne peu de notes : un dixième peut être vide
        if total:
            calibration.append(
                (float((n[i] * (1 - p[i])).sum() / total), float(1 - actives[i].sum() / total))
            )
    return Mesures(
        float(_pertes(cohorte, p).sum() / n.sum()),
        float((actives * (1 - p) ** 2 + (n - actives) * p**2).sum() / n.sum()),
        *gain_relatif(cohorte, p, p_secteur),
        *ecart_entre_lieux(cohorte, p),
        tuple(calibration),
    )


@dataclass(frozen=True)
class Jugement:
    modele: str
    methodes: dict[str, Mesures]
    # Gain relatif du modèle sur la référence « secteur et zone », intervalle à 95 %
    gain_sur_zone: tuple[float, float, float]
    # D'où vient le gain sur le secteur : même modèle, mêmes notes, sur une partie des ouvertures
    detail: dict[str, tuple[float, float, float]]


def _notes_references(apprentissage: Cohorte, jugee: Cohorte) -> dict[str, np.ndarray]:
    # Le même taux partout : dit combien pèse l'activité, à côté de quoi se lit le poids du lieu
    france = apprentissage.actives.sum() / apprentissage.ouvertures.sum()
    return {"France": np.full(len(jugee.ouvertures), france)} | {
        nom: reference(nom, apprentissage, jugee) for nom in _COLONNES_REFERENCE
    }


def essayer(base: Path, annee: int) -> dict[str, Mesures]:
    apprentissage = lire_cohortes(base, cohortes_connues(annee))
    jugee = lire_cohortes(base, (annee,))
    notes = _notes_references(apprentissage, jugee) | {
        nom: f(apprentissage, jugee) for nom, f in MODELES.items()
    }
    return {nom: mesurer(jugee, p, notes[SECTEUR]) for nom, p in notes.items()}


def choisir(base: Path) -> tuple[str, dict[int, dict[str, Mesures]]]:
    essais = {annee: essayer(base, annee) for annee in ESSAIS}
    return max(MODELES, key=lambda nom: gain_moyen(essais, nom)), essais


def gain_moyen(essais: dict[int, dict[str, Mesures]], nom: str) -> float:
    return float(np.mean([mesures[nom].gain for mesures in essais.values()]))


def juger(base: Path, modele: str) -> Jugement:
    apprentissage = lire_cohortes(base, cohortes_connues(JUGEMENT))
    jugee = lire_cohortes(base, (JUGEMENT,))
    if not len(jugee.ouvertures):
        raise SystemExit(
            f"Jugement impossible : les trois ans des ouvertures de {JUGEMENT} ne sont complets que"
            f" dans le fichier Sirene de décembre {JUGEMENT + 4}"
        )
    notes = _notes_references(apprentissage, jugee) | {
        modele: MODELES[modele](apprentissage, jugee),
        f"{modele}, dép. non vus": departements_non_vus(modele, apprentissage, jugee),
    }
    return Jugement(
        modele,
        {nom: mesurer(jugee, p, notes[SECTEUR]) for nom, p in notes.items()},
        gain_relatif(jugee, notes[modele], notes[ZONE]),
        detailler(jugee, notes[modele], notes[SECTEUR]),
    )


ILE_DE_FRANCE = ("75", "77", "78", "91", "92", "93", "94", "95")


def detailler(
    jugee: Cohorte, p: np.ndarray, p_secteur: np.ndarray
) -> dict[str, tuple[float, float, float]]:
    parties = {
        "sociétés nouvelles": jugee.antenne == 0,
        "antennes de sociétés existantes": jugee.antenne == 1,
        "hors Seine-Saint-Denis": jugee.departement != "93",
        "hors Île-de-France": ~np.isin(jugee.departement, ILE_DE_FRANCE),
    }
    return {
        nom: gain_relatif(_filtrer(jugee, masque), p[masque], p_secteur[masque])
        for nom, masque in parties.items()
        if masque.any()
    }


def conditions(jugement: Jugement) -> dict[str, bool]:
    m = jugement.methodes[jugement.modele]
    non_vus = jugement.methodes[f"{jugement.modele}, dép. non vus"]
    bas, haut = CALIBRATION
    return {
        "le lieu ajoute un gain établi au secteur": m.gain_bas > 0,
        "gain établi aussi dans des départements jamais vus": non_vus.gain_bas > 0,
        "le modèle fait mieux que la survie passée de la zone": jugement.gain_sur_zone[1] > 0,
        f"au moins {100 * ECART_UTILE:.0f} points de survie entre lieux extrêmes": (
            m.ecart >= ECART_UTILE and m.ecart_bas > 0
        ),
        f"fermetures observées / annoncées entre {bas} et {haut}": all(
            bas <= observe / annonce <= haut for annonce, observe in m.calibration
        ),
    }


def formater(titre: str, methodes: dict[str, Mesures]) -> str:
    lignes = [
        titre,
        f"{'méthode':<32}{'log-perte':>10}{'Brier':>8}{'gain sur secteur (95 %)':>32}"
        f"{'écart entre lieux, points (95 %)':>36}  fermetures observées / annoncées, par dixième",
    ]
    for nom, m in methodes.items():
        gain = f"{100 * m.gain:+.2f} % ({100 * m.gain_bas:+.2f} à {100 * m.gain_haut:+.2f})"
        ecart = f"{100 * m.ecart:+.1f} ({100 * m.ecart_bas:+.1f} à {100 * m.ecart_haut:+.1f})"
        rapports = " ".join(f"{observe / annonce:.2f}" for annonce, observe in m.calibration)
        lignes.append(
            f"{nom:<32}{m.log_perte:>10.4f}{m.brier:>8.4f}{gain:>32}{ecart:>36}  {rapports}"
        )
    return "\n".join(lignes)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description="Survie à 3 ans : le lieu ajoute-t-il au secteur ?"
    )
    parser.add_argument(
        "--jugement", action="store_true", help=f"juge le modèle choisi sur {JUGEMENT}"
    )
    arguments = parser.parse_args()
    base = Path(get_settings().duckdb_path)
    choisi, essais = choisir(base)
    for annee, methodes in essais.items():
        print(formater(f"Essai sur les ouvertures de {annee}", methodes), end="\n\n")
    for nom in (ZONE, *MODELES):
        print(f"Gain moyen sur le secteur, {nom} : {100 * gain_moyen(essais, nom):+.2f} %")
    print(f"Modèle retenu : {choisi}")
    if not arguments.jugement:
        return
    jugement = juger(base, choisi)
    print()
    print(formater(f"Jugement sur les ouvertures de {JUGEMENT}", jugement.methodes))
    gain, bas, haut = jugement.gain_sur_zone
    print(
        f"Gain du modèle sur « secteur et zone » : {100 * gain:+.2f} %"
        f" ({100 * bas:+.2f} à {100 * haut:+.2f})"
    )
    for partie, (gain, bas, haut) in jugement.detail.items():
        print(
            f"Gain du lieu, {partie} : {100 * gain:+.2f} % ({100 * bas:+.2f} à {100 * haut:+.2f})"
        )
    for condition, tenue in conditions(jugement).items():
        print(f"{'oui' if tenue else 'NON'} : {condition}")


if __name__ == "__main__":
    main()
