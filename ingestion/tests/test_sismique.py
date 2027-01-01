from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ingestion.config import Settings
from ingestion.diagnostic import avec_risques_locaux, formater_diagnostic, lire_diagnostic
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


def _risques_locaux(medallion_db: Path, commune: str, latitude: float, longitude: float) -> Any:
    diagnostic = lire_diagnostic(
        territoire(commune, latitude=latitude, longitude=longitude), database=medallion_db
    )
    reglages = Settings(_env_file=None, duckdb_path=medallion_db)
    return avec_risques_locaux(diagnostic, settings=reglages)


# Sans l'API Géorisques, la zone vient du polygone qui contient l'adresse, pas de son emprise
@avec_dbt
@pytest.mark.parametrize(
    ("commune", "latitude", "longitude", "zone", "niveau"),
    [
        ("69123", 45.76, 4.85, "2", "faible"),
        ("2A004", 41.92, 8.74, "4", "moyenne"),
        # Dans le trou du carré corse : le polygone du trou s'applique
        ("2A004", 42.2, 9.1, "1", "très faible"),
    ],
)
def test_local_fallback_adds_the_seismic_zone(
    medallion_db: Path, commune: str, latitude: float, longitude: float, zone: str, niveau: str
) -> None:
    diagnostic = _risques_locaux(medallion_db, commune, latitude, longitude)
    risques = diagnostic.risques
    assert risques is not None
    seisme = next(r for r in risques.risques if r.code == "seisme")
    assert seisme.libelle == f"Séisme, zone {zone}"
    assert seisme.niveau == niveau
    assert not any(r.code == "gaspar_13" for r in risques.risques)
    texte = formater_diagnostic(diagnostic)
    assert f"Séisme, zone {zone} ({niveau})" in texte
    assert "règles parasismiques des bâtiments neufs" in texte


@avec_dbt
def test_point_outside_every_polygon_keeps_gaspar_alone(medallion_db: Path) -> None:
    diagnostic = _risques_locaux(medallion_db, "2A004", 30.0, 30.0)
    assert diagnostic.risques is not None
    assert not any(r.code == "seisme" for r in diagnostic.risques.risques)
    assert "règles parasismiques" not in formater_diagnostic(diagnostic)
