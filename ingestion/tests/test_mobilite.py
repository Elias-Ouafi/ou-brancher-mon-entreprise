from __future__ import annotations

from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from ingestion.config import Settings
from ingestion.diagnostic import lire_diagnostic
from ingestion.extract_mobilite import (
    MobiliteError,
    _wgs84,
    lire_bornes,
    telecharger_bornes,
    telecharger_trafic,
)
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")

IRVE = (
    b"consolidated_latitude,consolidated_longitude,puissance_nominale,code_insee_commune\n"
    b"45.75,4.85,22,69123\n45.75,4.85,150,69123\n45.75,4.85,150000,69123\n,,22,69123\n"
)

ENTETE = "route;xD;yD;xF;yF;TMJA;anneeMesureTrafic;concessionPrD;ratio_PL\n"


def test_charging_points_are_grouped_by_location(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(content=IRVE)

    [site] = telecharger_bornes(settings=Settings(_env_file=None))

    # La puissance saisie en watts est ignorée, le point de charge reste compté
    assert (site["nb_pdc"], site["nb_pdc_rapides"], site["puissance_kw"]) == (3, 1, 172)


def test_missing_columns_are_reported() -> None:
    with pytest.raises(MobiliteError, match="colonnes"):
        lire_bornes(b"a,b\n1,2\n")


def test_lambert93_origin_is_converted() -> None:
    longitude, latitude = _wgs84(700000.0, 6600000.0)

    assert (longitude, latitude) == pytest.approx((3.0, 46.5), abs=1e-6)


def test_older_counts_only_fill_the_other_roads(httpx_mock: HTTPXMock) -> None:
    recent = ENTETE + "A0001;700000;6600000;701000;6600000;9000;2024;C;10\n"
    ancien = ENTETE + (
        "A0001;700000;6600000;701000;6600000;1;2019;C;\n"
        "A0001;710000;6600000;711000;6600000;3000;2019;N;\n"
        "N0007;652000,5;6862000;653000;6862000;5000;2019;N;8,5\n"
        "N0008;652000;6862000;653000;6862000;;2019;N;\n"
        "A0006;652000;6862000;653000;6862000;4000;2019;C;\n"
    )
    httpx_mock.add_response(content=recent.encode("latin-1"))
    httpx_mock.add_response(content=ancien.encode("latin-1"))

    sections = telecharger_trafic(settings=Settings(_env_file=None))

    assert [(s["route"], s["annee"]) for s in sections] == [
        ("A0001", 2024),
        ("A0001", 2019),
        ("N0007", 2019),
    ]


@avec_dbt
def test_diagnosis_counts_nearby_chargers_and_road(medallion_db: Path) -> None:
    lyon = territoire("69123", latitude=45.75, longitude=4.85)

    d = lire_diagnostic(lyon, database=medallion_db)

    assert (d.recharge.nb_emplacements, d.recharge.nb_points) == (2, 12)
    assert d.recharge.puissance_mw == pytest.approx(1.288)
    assert d.trafic.route == "A0007"
    assert d.trafic.distance_km == pytest.approx(2, abs=0.05)
