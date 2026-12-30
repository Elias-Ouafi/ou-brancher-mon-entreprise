from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sklearn", reason="scikit-learn non installé (uv sync --group ml)")

from ingestion import modele_survie as modele  # noqa: E402


# Zones favorables et défavorables, avec du bruit : `effet` règle ce que le lieu change vraiment
def _base(chemin: Path, effet: float) -> Path:
    alea = np.random.default_rng(3)
    cohortes = (*modele.APPRENTISSAGE_JUGEMENT, modele.CHOIX, modele.JUGEMENT)
    lignes = []
    for cohorte in cohortes:
        for zone in range(120):
            ecart = float(alea.normal(0, 0.05))
            for naf2, taux in (("56", 0.7), ("62", 0.85)):
                ouvertures = int(alea.integers(5, 40))
                actives = int(alea.binomial(ouvertures, np.clip(taux + effet * ecart, 0, 1)))
                autres = [0.0] * (len(modele.VARIABLES_LIEU) - 2) + [None]
                lignes.append(
                    (cohorte, f"{zone:05d}", f"{zone % 24:02d}", naf2,
                     "antenne" if zone % 3 == 0 else "entreprise", ouvertures, actives, taux,
                     ecart, *autres)
                )  # fmt: skip
    colonnes = ", ".join(f"{v} double" for v in modele.VARIABLES_LIEU)
    with duckdb.connect(str(chemin)) as connection:
        connection.execute("create schema intermediaire")
        connection.execute(
            "create table intermediaire.fct_apprentissage_survie (cohorte integer,"
            " code_insee_commune varchar, code_departement varchar, code_naf2 varchar,"
            " type_ouverture varchar,"
            f" nb_ouvertures integer, nb_actives_3_ans integer, taux_secteur double, {colonnes})"
        )
        connection.executemany(
            "insert into intermediaire.fct_apprentissage_survie values"
            f" ({', '.join(['?'] * (8 + len(modele.VARIABLES_LIEU)))})",
            lignes,
        )
    return chemin


def test_une_cohorte_n_apprend_que_d_issues_deja_connues() -> None:
    for apprentissage, jugee in (
        (modele.APPRENTISSAGE_CHOIX, modele.CHOIX),
        (modele.APPRENTISSAGE_JUGEMENT, modele.JUGEMENT),
    ):
        assert max(apprentissage) + 3 < jugee


def test_un_effet_du_lieu_est_retrouve(tmp_path: Path) -> None:
    base = _base(tmp_path / "effet.duckdb", effet=1.5)
    choisi, mesures = modele.choisir(base)
    assert choisi in modele.MODELES
    assert mesures[modele.SECTEUR].gain == 0

    jugement = modele.juger(base, "logistique")
    m = jugement.methodes["logistique"]
    assert m.gain_bas > 0
    assert m.ecart > modele.ECART_UTILE and m.ecart_bas > 0
    assert set(jugement.detail) == {
        "sociétés nouvelles",
        "antennes de sociétés existantes",
        "hors Seine-Saint-Denis",
        "hors Île-de-France",
    }
    tenues = modele.conditions(jugement)
    assert tenues["le lieu ajoute un gain établi au secteur"]


# Garde-fou contre la conclusion flatteuse : sans effet du lieu, aucun gain établi
def test_sans_effet_du_lieu_le_gain_n_est_pas_etabli(tmp_path: Path) -> None:
    jugement = modele.juger(_base(tmp_path / "nul.duckdb", effet=0.0), "logistique")
    assert jugement.methodes["logistique"].gain_bas <= 0
    assert not all(modele.conditions(jugement).values())


def test_rang_a_activite_et_type_egaux() -> None:
    cohorte = modele.Cohorte(
        ouvertures=np.array([1.0, 1.0, 2.0, 2.0]),
        actives=np.array([1.0, 0.0, 2.0, 0.0]),
        departement=np.array(["01", "02", "01", "02"]),
        secteur=np.array(["56a", "56a", "62a", "62a"]),
        antenne=np.zeros(4),
        taux_secteur=np.full(4, 0.5),
        lieu=np.zeros((4, len(modele.VARIABLES_LIEU))),
    )
    # Le secteur 62 est mieux noté partout : seul l'ordre à l'intérieur du secteur compte
    rangs = modele._rang_dans_secteur(cohorte, np.array([0.3, 0.2, 0.9, 0.8]))
    assert rangs.tolist() == [0.75, 0.25, 0.75, 0.25]


def test_commande(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from ingestion.config import Settings

    base = _base(tmp_path / "base.duckdb", effet=1.5)
    monkeypatch.setattr(modele, "get_settings", lambda: Settings(_env_file=None, duckdb_path=base))
    monkeypatch.setattr("sys.argv", ["modele_survie"])
    modele.main()
    sortie = capsys.readouterr().out
    assert "Modèle retenu" in sortie and "Jugement" not in sortie

    monkeypatch.setattr("sys.argv", ["modele_survie", "--jugement"])
    modele.main()
    assert "Gain du lieu, sociétés nouvelles" in capsys.readouterr().out
