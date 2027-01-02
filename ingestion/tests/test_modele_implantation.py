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
            passe = int(alea.random() < chance / 2)
            # Une commune sur dix hors du réseau Enedis : consommation inconnue
            conso = None if i % 10 == 0 else population * 2
            lignes.append(
                (
                    *(f"{i:05d}", f"{i % 12:02d}", annee, bool(alea.random() < chance), passe),
                    *(
                        passe,
                        0,
                        0,
                        0,
                        6_000.0 * passe,
                        passe,
                        0.0,
                        *(population / 10, 0.0, 0.0, 0.0),
                        population,
                        route,
                        50.0,
                        conso,
                        conso,
                    ),
                )
            )
    colonnes = ", ".join(f"{c} double" for c in ("grands_permis_7_ans", *modele.VARIABLES))
    with duckdb.connect(str(chemin)) as connection:
        connection.execute("create schema intermediaire")
        connection.execute(
            "create table intermediaire.fct_apprentissage_implantation (code_insee_commune varchar,"
            f" code_departement varchar, annee_debut integer, est_positive boolean, {colonnes})"
        )
        connection.executemany(
            "insert into intermediaire.fct_apprentissage_implantation values"
            f" ({', '.join('?' * len(lignes[0]))})",
            lignes,
        )
    return chemin


def test_evaluation_reproductible_sur_la_fenetre_suivante(
    base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    jugee = modele.lire_fenetre(base, 2023)
    passe = [modele.lire_fenetre(base, annee) for annee in (2017, 2020)]
    resultat = modele.evaluer(passe, jugee, tirages=20)

    assert resultat.methodes["combinaison"].precision_moyenne > jugee.positive.mean()
    assert len(resultat.methodes["combinaison"].calibration) == 4
    assert resultat.gain_precision[0] <= resultat.gain_precision[1]
    assert resultat == modele.evaluer(passe, jugee, tirages=20)

    monkeypatch.setattr(modele, "get_settings", lambda: type("S", (), {"duckdb_path": base}))
    modele.main()
    sortie = capsys.readouterr().out
    assert "Fenêtre 2020-2022 : 600 communes" in sortie
    # Déjà lue pour juger : la relire à chaque variable serait choisir dessus
    assert "2023-2025" not in sortie


def test_departement_mis_de_cote_jamais_appris(base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vus: list[tuple[set[str], set[str]]] = []

    def espion(_, apprentissage, jugee):
        vus.append((set(apprentissage[0].departement), set(jugee.departement)))
        return np.zeros(len(jugee.positive))

    monkeypatch.setattr(modele, "probabilites", espion)
    modele.probabilites_departements_mis_de_cote(
        [modele.lire_fenetre(base, 2020)], modele.lire_fenetre(base, 2023)
    )

    assert len(vus) == 5 and all(not appris & notes for appris, notes in vus)
    assert len(set().union(*(notes for _, notes in vus))) == 12


@pytest.mark.parametrize(
    ("gain", "rappel", "decouverte", "observe", "attendu"),
    [
        ((0.01, 0.03), 0.66, 0.56, 0.10, [True, True, True, True]),
        # Un intervalle qui touche zéro n'est pas un gain
        ((-0.01, 0.03), 0.64, 0.54, 0.13, [False, False, False, False]),
    ],
)
def test_conditions_d_arret(gain, rappel, decouverte, observe, attendu) -> None:
    mesures = modele.Mesures(0.4, rappel, decouverte, 0.02, ((0.10, observe),))
    resultat = modele.Resultat({"combinaison": mesures}, gain, (0.01, 0.05), (0.0, 0.1))

    assert list(modele.conditions(resultat).values()) == attendu


@avec_dbt
def test_table_d_apprentissage_ne_voit_que_le_passe(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        lignes = connection.execute(
            "select code_insee_commune, annee_debut, nb_grands_permis_fenetre,"
            " grands_permis_4_ans, grands_permis_7_ans, petits_permis_7_ans,"
            " grands_permis_7_ans_15_km, petits_permis_7_ans_15_km, millesime_population"
            " from intermediaire.fct_apprentissage_implantation"
            " where code_insee_commune in ('69123', '69290', '01001') order by 1, 2"
        ).fetchall()
        hors_champ = connection.execute(
            "select count(*) from intermediaire.fct_apprentissage_implantation"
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
