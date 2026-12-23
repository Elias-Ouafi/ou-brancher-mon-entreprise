from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from ingestion.tests.medallion import DBT_BIN

np = pytest.importorskip("numpy")
pytest.importorskip("sklearn", reason="scikit-learn non installé (uv sync --group ml)")

from ingestion import modele_implantation as modele  # noqa: E402

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


# Une base réduite aux colonnes lues ; la cible suit la population et les routes, avec du bruit
@pytest.fixture
def base(tmp_path: Path) -> Path:
    alea = np.random.default_rng(1)
    chemin = tmp_path / "base.duckdb"
    lignes = []
    for annee in (2017, 2020, 2023):
        for i in range(600):
            population, route = float(alea.lognormal(7, 1)), float(alea.uniform(0, 30))
            chance = 1 / (1 + np.exp(-(np.log(population) - 8 - route / 10)))
            passe = [int(alea.random() < chance / 2), 0, 0, 0]
            lignes.append(
                (
                    *(f"{i:05d}", f"{i % 12:02d}", annee, bool(alea.random() < chance)),
                    *(passe * 2),
                    *(population, route, 50.0),
                )
            )
    permis = ", ".join(
        f"{t}_permis_{d}_ans{z} integer"
        for d in (4, 7)
        for z in ("", "_15_km")
        for t in ("grands", "petits")
    )
    with duckdb.connect(str(chemin)) as connection:
        connection.execute("create schema gold")
        connection.execute(
            "create table gold.fct_apprentissage_implantation (code_insee_commune varchar,"
            f" code_departement varchar, annee_debut integer, est_positive boolean, {permis},"
            " population_15_ans_plus double, distance_route_km double, distance_fret_km double)"
        )
        connection.executemany(
            "insert into gold.fct_apprentissage_implantation values"
            f" ({', '.join('?' * len(lignes[0]))})",
            lignes,
        )
    return chemin


def test_reference_classe_les_permis_passes_avant_la_population() -> None:
    fenetre = modele.Fenetre(
        positive=np.array([True, False, False]),
        departement=np.array([0, 0, 1]),
        grands_permis=np.array([0.0, 2.0, 0.0]),
        population=np.array([900.0, 10.0, 5_000.0]),
        variables=np.zeros((3, 7)),
    )

    assert list(np.argsort(-modele.score_reference(fenetre))) == [1, 2, 0]


def test_rappel_compte_les_positives_des_5_pour_cent_de_tete() -> None:
    positive = np.zeros(100, dtype=bool)
    positive[[0, 3, 50, 99]] = True

    # Scores décroissants : les 5 % de tête sont les communes 0 à 4
    assert modele.rappel_en_tete(positive, -np.arange(100.0), np.ones(100)) == 0.5


def test_evaluation_sur_la_fenetre_suivante(
    base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    jugee = modele.lire_fenetre(base, 2023, 7)
    resultat = modele.evaluer(modele.lire_fenetre(base, 2020, 7), jugee, tirages=30)

    logistique = resultat.methodes["logistique"]
    assert logistique.precision_moyenne > jugee.positive.mean()
    assert resultat.gain_precision[0] <= resultat.gain_precision[1]
    assert len(resultat.calibration) == 4
    assert resultat == modele.evaluer(modele.lire_fenetre(base, 2020, 7), jugee, tirages=30)

    monkeypatch.setattr(modele, "TIRAGES", 5)
    monkeypatch.setattr(modele, "get_settings", lambda: type("S", (), {"duckdb_path": base}))
    modele.main()
    sortie = capsys.readouterr().out
    assert "Fenêtre 2020-2022 : 600 communes" in sortie and "Fenêtre 2023-2025" in sortie


@avec_dbt
def test_table_d_apprentissage_ne_voit_que_le_passe(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        lignes = connection.execute(
            "select code_insee_commune, annee_debut, nb_grands_permis_fenetre,"
            " grands_permis_4_ans, grands_permis_7_ans, petits_permis_7_ans,"
            " grands_permis_7_ans_15_km, petits_permis_7_ans_15_km, millesime_population"
            " from gold.fct_apprentissage_implantation"
            " where code_insee_commune in ('69123', '69290', '01001') order by 1, 2"
        ).fetchall()
        hors_champ = connection.execute(
            "select count(*) from gold.fct_apprentissage_implantation"
            " where code_departement in ('2A', '975')"
        ).fetchone()

    assert hors_champ == (0,)
    assert lignes == [
        ("01001", 2017, 0, 1, None, None, None, None, 2012),
        ("01001", 2020, 0, 0, 1, 0, 0, 0, 2017),
        ("01001", 2023, 0, 0, 0, 0, 0, 0, 2017),
        ("69123", 2017, 0, 0, None, None, None, None, 2012),
        ("69123", 2020, 0, 0, 0, 0, 1, 0, 2017),
        ("69123", 2023, 1, 0, 0, 0, 1, 1, 2017),
        # Permis du 31 décembre 2019 dans le passé, celui du 1er janvier 2020 dans la fenêtre
        ("69290", 2017, 1, 0, None, None, None, None, None),
        ("69290", 2020, 0, 1, 1, 0, 0, 0, None),
        ("69290", 2023, 0, 1, 1, 1, 0, 0, None),
    ]


@avec_dbt
def test_distance_a_la_route_au_plus_pres_du_segment(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        [(route,)] = connection.execute(
            "select distinct distance_route_km from gold.fct_apprentissage_implantation"
            " where code_insee_commune = '69123'"
        ).fetchall()

    # A7 synthétique au méridien 4,8758 : 0,0407° de longitude à la latitude de Lyon
    assert route == pytest.approx(3.16, abs=0.02)
