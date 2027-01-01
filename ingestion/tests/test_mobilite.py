from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.diagnostic import lire_diagnostic
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


@avec_dbt
def test_diagnosis_counts_nearby_chargers_and_road(medallion_db: Path) -> None:
    lyon = territoire("69123", latitude=45.75, longitude=4.85)

    d = lire_diagnostic(lyon, database=medallion_db)

    assert (d.recharge.nb_emplacements, d.recharge.nb_points) == (2, 12)
    assert d.recharge.puissance_mw == pytest.approx(1.288)
    assert d.trafic.route == "A0007"
    assert d.trafic.distance_km == pytest.approx(2, abs=0.05)
