from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from ingestion.config import Settings
from ingestion.diagnostic import (
    essentiel_en_dict,
    formater_diagnostic,
    lire_diagnostic,
)
from ingestion.eau import SituationEau, ZoneRestriction, lire_situation_eau
from ingestion.tests.conftest import FIXTURES_DIR
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

VIGIEAU_URL = "https://vigieau.test/api/"
avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


def fixture() -> list[dict[str, Any]]:
    return json.loads((FIXTURES_DIR / "vigieau_zones_chilly.json").read_text(encoding="utf-8"))


def zone(niveau: str, type_zone: str = "SUP") -> ZoneRestriction:
    return ZoneRestriction(type_zone, "Zone", niveau, date(2026, 12, 31), 3, None)


@pytest.fixture
def reglages(settings: Settings) -> Settings:
    return settings.model_copy(update={"vigieau_base_url": VIGIEAU_URL})


@pytest.mark.parametrize(
    ("niveaux", "maximum", "contraignante"),
    [
        (["vigilance", "alerte"], "alerte", False),
        (["alerte", "alerte_renforcee"], "alerte_renforcee", True),
        (["vigilance", "crise"], "crise", True),
    ],
)
def test_highest_level_decides(niveaux: list[str], maximum: str, contraignante: bool) -> None:
    eau = SituationEau([zone(n) for n in niveaux])
    assert (eau.niveau_max, eau.est_contraignante) == (maximum, contraignante)


def test_zones_are_asked_at_the_exact_point_for_companies(
    httpx_mock: HTTPXMock, reglages: Settings
) -> None:
    httpx_mock.add_response(json=fixture())

    eau = lire_situation_eau(latitude=48.6735, longitude=2.3415, settings=reglages)

    assert sorted(z.type_zone for z in eau.zones) == ["AEP", "SOU", "SUP"]
    assert eau.niveau_max == "vigilance" and not eau.est_contraignante
    assert max(z.date_fin for z in eau.zones if z.date_fin) == date(2026, 12, 31)
    requete = httpx_mock.get_requests()[0]
    assert requete.url.path == "/api/zones"
    assert dict(requete.url.params) == {"lon": "2.3415", "lat": "48.6735", "profil": "entreprise"}


@avec_dbt
def test_water_line_follows_the_level(medallion_db: Path) -> None:
    base = lire_diagnostic(territoire("69123", "Lyon"), database=medallion_db)

    vigilance = replace(base, eau=SituationEau([zone("vigilance")]))
    texte = formater_diagnostic(vigilance)
    assert "Eau : niveau vigilance en vigueur : eau superficielle (vigilance)" in texte
    assert "jusqu'au 31/12/2026" in texte and "appelle surtout à la sobriété" in texte

    crise = replace(base, eau=SituationEau([zone("vigilance", "SOU"), zone("crise")]))
    assert "niveau crise en vigueur" in formater_diagnostic(crise)
    assert "très réduits ou suspendus" in formater_diagnostic(crise)
    assert essentiel_en_dict(crise)["eau"]["est_contraignante"] is True
    assert "restrictions_eau" in essentiel_en_dict(crise)["limites"]

    aucune = replace(base, eau=SituationEau([]))
    assert "aucun arrêté de restriction des usages de l'eau" in formater_diagnostic(aucune)
