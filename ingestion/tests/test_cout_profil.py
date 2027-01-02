from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pytest

from ingestion.diagnostic import CoutProfil, formater_diagnostic, lire_diagnostic
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

pytestmark = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")

# Grille du 1er février 2026, € HTVA = prix HT + accise de 30,85 €/MWh
PRIX_HP = 0.1351 + 0.03085
PRIX_HC = 0.0989 + 0.03085


@pytest.fixture(scope="module")
def warehouse(medallion_db: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect(str(medallion_db), read_only=True)
    yield connection
    connection.close()


def _rows(connection: duckdb.DuckDBPyConnection, query: str) -> list[tuple[Any, ...]]:
    return connection.execute(query).fetchall()


def test_shifting_flexible_load_saves_the_peak_off_peak_gap(
    warehouse: duckdb.DuckDBPyConnection,
) -> None:
    # Juin 2026 : seul le 30 est mesuré
    kwh, gain, co2, complet = _rows(
        warehouse,
        "SELECT kwh_decales, gain_decalage_eur, co2_evite_kg, est_complet"
        " FROM gold.fct_cout_mensuel_profil WHERE profil = 'bureau_36kva' AND mois = '2026-06-01'",
    )[0]
    assert kwh == 24.0
    assert gain == pytest.approx(24 * (PRIX_HP - PRIX_HC))
    # 20 gCO2/kWh le matin comme la nuit : rien d'évité
    assert co2 == pytest.approx(0.0)
    assert complet is False


COUT = CoutProfil(
    mois=date(2026, 9, 1),
    libelle="Bureau tertiaire, 36 kVA",
    conso_kwh=9_600.0,
    part_hc=0.15,
    cout_htva_eur=1_586.0,
    prix_moyen_htva_eur_kwh=0.1652,
    intensite_moyenne_g_kwh=22.2,
    kwh_decales=528.0,
    gain_decalage_eur=21.54,
    co2_evite_kg=-1.4,
)


def test_cost_section_reports_price_and_carbon_backfire(medallion_db: Path) -> None:
    diagnostic = dataclasses.replace(
        lire_diagnostic(territoire("69123"), database=medallion_db), cout=COUT
    )
    texte = formater_diagnostic(diagnostic)
    assert "septembre 2026" in texte
    assert "1 586 € HTVA, soit 0,1652 €/kWh" in texte
    assert "22 € économisés, mais 1,4 kgCO₂ émis en plus" in texte
    assert "identique sur tout le territoire" in texte

    corse = dataclasses.replace(
        lire_diagnostic(territoire("2A004"), database=medallion_db),
        cout=dataclasses.replace(COUT, co2_evite_kg=3.0),
    )
    texte = formater_diagnostic(corse)
    assert "3,0 kgCO₂ évités" in texte
    assert "la Corse et l'outre-mer ont leurs propres barèmes" in texte


def test_measured_sector_profiles_are_weighted_by_points_and_hidden_curves_are_dropped(
    warehouse: duckdb.DuckDBPyConnection,
) -> None:
    # Industrie, jour ouvré à 10 h locale : 300 kW dans les deux régions
    assert _rows(
        warehouse,
        "SELECT puissance_kw, puissance_flexible_kw FROM gold.profils_charge_reels"
        " WHERE profil = 'industrie_sup250kva' AND type_jour = 'ouvre' AND heure_debut = 10",
    ) == [(300.0, 0.0)]
    assert _rows(
        warehouse,
        "SELECT sum(nb_mesures) FROM gold.profils_charge_reels"
        " WHERE profil = 'industrie_sup250kva'",
    ) == [(30 * 48 * 2 - 1,)]
