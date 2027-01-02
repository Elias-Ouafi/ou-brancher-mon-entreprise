from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import duckdb
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sklearn", reason="scikit-learn non installé (uv sync --group ml)")

from ingestion import modele_prix_locaux as modele  # noqa: E402
from ingestion.comparaison import lignes as lignes_compare  # noqa: E402
from ingestion.diagnostic import formater_diagnostic, lecture, lire_diagnostic  # noqa: E402
from ingestion.prix_locaux import EstimationPrix, estimer, lire_arbres  # noqa: E402
from ingestion.tests.test_diagnostic import territoire  # noqa: E402

CENTRE, PERIPHERIE = (45.75, 4.85), (45.75, 5.05)


# Une seule commune, chère au centre et bon marché à 15 km : la médiane communale ne voit ni l'un
# ni l'autre ; les grandes surfaces valent moins au m²
@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    alea = np.random.default_rng(1)
    n = 1500
    cher = alea.random(n) < 0.5
    surface = np.exp(alea.uniform(np.log(40), np.log(2000), n))
    prix = np.where(cher, 3000, 1000) * (surface / 300) ** -0.1 * np.exp(alea.normal(0, 0.1, n))
    ventes = {
        "id_mutation": np.arange(n),
        "annee": alea.integers(2023, 2026, n),
        "latitude": 45.75 + alea.normal(0, 0.005, n),
        "longitude": np.where(cher, CENTRE[1], PERIPHERIE[1]) + alea.normal(0, 0.005, n),
        "surface_bati_m2": surface,
        "prix_m2": prix,
    }
    chemin = tmp_path_factory.mktemp("prix") / "prix.duckdb"
    with duckdb.connect(str(chemin)) as connection:
        connection.execute("create schema silver; create schema gold")
        connection.register("ventes", ventes)
        connection.execute(
            "create table silver.fct_ventes_locaux as select * exclude (annee),"
            " make_date(annee::integer, 6, 1) as date_mutation, '69123' as code_insee_commune,"
            " '69' as code_departement from ventes"
        )
    return chemin


@pytest.fixture(scope="module")
def base_entrainee(base: Path) -> Path:
    modele.entrainer(base)
    return base


def test_la_table_redonne_les_reponses_de_scikit_learn(base: Path, tmp_path: Path) -> None:
    with duckdb.connect(str(base), read_only=True) as connection:
        ventes = modele.lire_ventes(connection)
    x = modele.variables_annee(ventes, 2025)
    modeles = modele.apprendre(x, ventes["log_prix"][ventes["annee"] == 2025])
    with duckdb.connect(str(tmp_path / "arbres.duckdb")) as connection:
        connection.execute("create schema gold")
        modele._ecrire(connection, modeles)
        for ligne in x[:25]:
            attendu = [float(m.predict(ligne[None])[0]) for m in modeles]
            assert lire_arbres(connection, ligne) == pytest.approx(attendu)


# Une vente n'est décrite que par celles des années d'avant : changer les prix de son année ou des
# suivantes ne change rien à sa description
def test_aucun_prix_du_futur_dans_les_variables(base: Path) -> None:
    with duckdb.connect(str(base), read_only=True) as connection:
        ventes = modele.lire_ventes(connection)
    futur = ventes["annee"] >= 2024
    changees = {**ventes, "log_prix": np.where(futur, 99.0, ventes["log_prix"])}
    attendu = modele.variables_annee(ventes, 2024)
    np.testing.assert_array_equal(modele.variables_annee(changees, 2024), attendu)


def test_l_estimation_suit_le_quartier(base_entrainee: Path) -> None:
    with duckdb.connect(str(base_entrainee), read_only=True) as connection:
        centre = estimer(connection, *CENTRE, 300)
        peripherie = estimer(connection, *PERIPHERIE, 300)
        # Hors des surfaces apprises : aucune estimation
        assert estimer(connection, *CENTRE, 10) is None
        assert estimer(connection, *CENTRE, 5001) is None
    assert centre is not None and peripherie is not None
    assert centre.prix_m2 == pytest.approx(3000, rel=0.1)
    assert peripherie.prix_m2 == pytest.approx(1000, rel=0.1)
    assert centre.prix_m2_bas <= centre.prix_m2 <= centre.prix_m2_haut


def test_sans_modele_ou_sans_assez_de_ventes_aucune_estimation(medallion_db: Path) -> None:
    with duckdb.connect(":memory:") as connection:
        assert estimer(connection, *CENTRE, 300) is None
        connection.execute(f"attach '{medallion_db}' as source (read_only)")
        connection.execute("create schema gold; create schema silver")
        connection.execute("create table gold.modele_prix_locaux (noeud integer)")
        connection.execute(
            "create table silver.fct_ventes_locaux as from source.silver.fct_ventes_locaux"
        )
        assert estimer(connection, *CENTRE, 300) is None
        with pytest.raises(ValueError, match="trop peu de ventes"):
            modele._apprentissage(modele.lire_ventes(connection), np.array([2025]))


def test_le_modele_bat_la_mediane_de_la_commune(
    base: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    resultat = modele.evaluer(base)
    assert resultat["annee"] == 2025
    assert resultat["gain_bas"] > 0.5
    monkeypatch.setattr(modele, "evaluer", lambda _: resultat)
    modele.main()
    assert "Erreur réduite de" in capsys.readouterr().out


def test_les_sorties_donnent_le_prix_a_l_adresse(
    medallion_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    estimation = EstimationPrix(2004.0, 1500.0, 2600.0)
    monkeypatch.setattr(lecture, "estimer", lambda *_: estimation)
    lyon = territoire("69123", "Lyon")
    diagnostic = lire_diagnostic(lyon, surface_m2=1000, database=medallion_db)

    assert diagnostic.prix_locaux is not None
    assert diagnostic.prix_locaux.estimation == estimation
    achat = next(p for p in diagnostic.couts_site if p.libelle == "achat des locaux")
    assert achat.montant_eur == pytest.approx(2_004_000)
    assert achat.detail == "estimé d'après les ventes voisines"
    texte = formater_diagnostic(diagnostic)
    assert "à cette adresse : environ 2 000 €/m² d'après les ventes voisines" in texte.replace(
        "\u202f", " "
    ).replace("\xa0", " ")
    tableau = {li.indicateur: li.valeurs for li in lignes_compare([diagnostic])}
    assert "à cette adresse" in tableau["Locaux d'activité (vente DVF)"][0]

    # L'avis compare des villes : l'estimation ne le change pas
    sans = replace(diagnostic.prix_locaux, estimation=None)
    assert sans.avis == diagnostic.prix_locaux.avis


def test_ni_surface_ni_voie_aucune_estimation(
    medallion_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lecture, "estimer", lambda *_: pytest.fail("estimation inattendue"))
    lire_diagnostic(territoire("69123"), database=medallion_db)
    commune = territoire("69123", precision="municipality")
    lire_diagnostic(commune, surface_m2=1000, database=medallion_db)
