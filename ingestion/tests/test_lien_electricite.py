from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from ingestion.tests.medallion import DBT_BIN

np = pytest.importorskip("numpy")

from ingestion import lien_electricite as lien  # noqa: E402

DEPARTEMENTS = 10


# 400 communes : une sur quatre a un grand permis, une sur huit en avait déjà un en 2020
def _base(chemin: Path, *, tendance: float, effet: float) -> Path:
    alea = np.random.default_rng(3)
    permis, conso = [], []
    for i in range(400):
        code, avec = f"{i:05d}", i % 4 == 0
        if avec:
            permis.append((code, 2022, 1))
        if i % 8 == 0:
            permis.append((code, 2020, 1))
        mwh = float(alea.uniform(2_000, 50_000))
        for annee, hausse in (
            (2019, 0.0),
            (2022, tendance * avec),
            (2025, (tendance + effet) * avec),
        ):
            mwh *= 1 + hausse + float(alea.normal(0, 0.01))
            conso.append((code, annee, f"{i % DEPARTEMENTS:02d}", mwh))
    with duckdb.connect(str(chemin)) as connection:
        connection.execute("create schema gold")
        connection.execute("create schema intermediaire")
        connection.execute(
            "create table gold.fct_permis_activite_commune"
            " (code_insee_commune varchar, annee integer, nb_grands_permis integer)"
        )
        connection.executemany(
            "insert into gold.fct_permis_activite_commune values (?, ?, ?)", permis
        )
        connection.execute(
            "create table intermediaire.fct_conso_activite_commune (code_insee_commune varchar,"
            " annee integer, code_departement varchar, consommation_mwh double)"
        )
        connection.executemany(
            "insert into intermediaire.fct_conso_activite_commune values (?,?,?,?)", conso
        )
        connection.execute(
            "create or replace table intermediaire.fct_conso_activite_commune as select *,"
            " consommation_mwh as consommation_industrie_mwh,"
            " consommation_mwh as consommation_tertiaire_mwh"
            " from intermediaire.fct_conso_activite_commune"
        )
    return chemin


def test_surcroit_retire_la_tendance_d_avant_les_permis(tmp_path: Path) -> None:
    communes = lien.lire_communes(
        _base(tmp_path / "a.duckdb", tendance=0.05, effet=0.10), "entreprises"
    )
    pendant = lien.mesurer(communes, lien.PENDANT, tirages=100)
    avant = lien.mesurer(communes, lien.AVANT, tirages=100)

    assert avant.valeur == pytest.approx(0.05, abs=0.01)
    assert pendant.valeur == pytest.approx(0.14, abs=0.01)
    bas, haut = (pendant - avant).intervalle
    assert 0.07 < bas < haut < 0.11


def test_une_tendance_seule_ne_donne_aucun_surcroit(tmp_path: Path) -> None:
    communes = lien.lire_communes(
        _base(tmp_path / "b.duckdb", tendance=0.05, effet=0.0), "industrie"
    )
    surcroit = lien.mesurer(communes, lien.PENDANT, tirages=100) - lien.mesurer(
        communes, lien.AVANT, tirages=100
    )

    assert abs(surcroit.valeur) < 0.01


def test_commune_qui_ferme_et_commune_sous_le_seuil() -> None:
    communes = lien.Communes(
        avec_permis=np.array([True, False, False]),
        deja_permis=np.array([False, False, True]),
        departement=np.array([0, 0, 0]),
        consommation={
            2022: np.array([5_000.0, 5_000.0, 10.0]),
            2025: np.array([5_000.0, 0.0, 9_000.0]),
        },
    )

    # Fermeture complète : - 200 %, borne basse ; la commune de 10 MWh ne compte pas
    assert lien.mesurer(communes, (2022, 2025), tirages=2).valeur == pytest.approx(2.0)
    assert len(lien.premiers_permis(communes).avec_permis) == 2


def test_la_commande_affiche_les_cinq_controles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _base(tmp_path / "c.duckdb", tendance=0.05, effet=0.10)
    with duckdb.connect(str(base)) as connection:
        connection.execute(
            "insert into gold.fct_permis_activite_commune"
            " select code_insee_commune, 2024, 1 from gold.fct_permis_activite_commune"
        )
    monkeypatch.setattr(lien, "get_settings", lambda: type("S", (), {"duckdb_path": base}))
    lien.main()

    sortie = capsys.readouterr().out
    for nom in ("entreprises", "industrie", "tertiaire", "premier grand permis", "permis 2024"):
        assert f"\n{nom}" in sortie


@pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")
def test_consommation_sommee_a_la_commune_en_vigueur(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        lignes = connection.execute(
            "select code_insee_commune, annee, consommation_industrie_mwh,"
            " consommation_tertiaire_mwh, consommation_mwh, nb_sites"
            " from intermediaire.fct_conso_activite_commune order by 1, 2"
        ).fetchall()

    assert lignes == [
        ("01001", 2016, 150.0, 0.0, 150.0, 3),
        ("69123", 2025, 300.0, 120.0, 420.0, 4),
    ]
