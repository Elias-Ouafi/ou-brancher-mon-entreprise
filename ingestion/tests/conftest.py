from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ingestion.config import Settings
from ingestion.courbe import Courbe
from ingestion.turpe import PARIS_TZ

FIXTURES_DIR = Path(__file__).parent / "fixtures"

TEST_BASE_URL = "https://odre.test/api/explore/v2.1"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--maj-references",
        action="store_true",
        help="réécrit les sorties de ingestion/tests/references au lieu de les comparer",
    )


# Neutralise toute variable ECO2MIX_* de la machine hôte
@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in [k for k in os.environ if k.startswith("ECO2MIX_")]:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        api_base_url=TEST_BASE_URL,
        dataset_id="eco2mix-national-tr",
        retry_wait_seconds=0.0,
        bronze_dir=tmp_path / "bronze",
        duckdb_path=tmp_path / "warehouse" / "eco2mix.duckdb",
    )


@pytest.fixture
def records_payload() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "records_page.json").read_text(encoding="utf-8"))


@pytest.fixture
def export_csv() -> str:
    return (FIXTURES_DIR / "export_sample.csv").read_text(encoding="utf-8")


@pytest.fixture
def records_url() -> str:
    return f"{TEST_BASE_URL}/catalog/datasets/eco2mix-national-tr/records"


@pytest.fixture
def export_url() -> str:
    return f"{TEST_BASE_URL}/catalog/datasets/eco2mix-national-tr/exports/csv"


@pytest.fixture(scope="session")
def medallion_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from ingestion.tests import medallion

    if medallion.DBT_BIN is None:
        pytest.skip("dbt non installé (uv sync --group dbt)")
    return medallion.build_warehouse(tmp_path_factory.mktemp("medaillon"))


# Zonage et réseau HTA se lisent même dans la réponse courte : sans réseau, un échec propre
@pytest.fixture
def urbanisme_injoignable(monkeypatch: pytest.MonkeyPatch) -> None:
    from ingestion.diagnostic import completer
    from ingestion.reseau_hta import ReseauHtaError
    from ingestion.urbanisme import UrbanismeError

    def en_panne(**_: Any) -> None:
        raise UrbanismeError("coupure")

    def hta_en_panne(**_: Any) -> None:
        raise ReseauHtaError("coupure")

    monkeypatch.setattr(completer, "lire_urbanisme", en_panne)
    monkeypatch.setattr(completer, "lire_reseau_hta", hta_en_panne)


# Garde-fou explicite : toute tentative de connexion réelle échoue bruyamment
@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    import socket

    def _blocked(*args: object, **kwargs: object) -> None:
        raise RuntimeError("appel réseau réel interdit dans la suite de tests")

    monkeypatch.setattr(socket.socket, "connect", _blocked)
    yield


# Un an au pas d'une heure : `hiver` kW de novembre à mars, `ete` kW le reste de l'année
def courbe_annuelle(hiver: float, ete: float, jours: int = 365) -> Courbe:
    depart = datetime(2025, 1, 1, tzinfo=PARIS_TZ)
    points = []
    for heure in range(jours * 24):
        instant = depart + timedelta(hours=heure)
        kw = hiver if instant.month in {11, 12, 1, 2, 3} else ete
        points.append((instant, kw))
    return Courbe(pas_minutes=60, points=tuple(points))
