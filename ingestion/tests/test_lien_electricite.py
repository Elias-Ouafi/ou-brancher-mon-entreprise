from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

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
