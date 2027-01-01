from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from ingestion import extract_odre
from ingestion.config import Settings
from ingestion.extract_odre import (
    ExtractionWindow,
    OdreClient,
    PaginationLimitExceededError,
)

NOW = datetime(2026, 9, 7, 6, 0, tzinfo=UTC)


@pytest.fixture
def window() -> ExtractionWindow:
    return ExtractionWindow.last_hours(3, now=NOW)


def query_of(request: httpx.Request) -> dict[str, str]:
    return dict(httpx.QueryParams(request.url.query.decode()))


def page(count: int, *, start: datetime = NOW) -> dict[str, Any]:
    return {
        "total_count": count,
        "results": [
            {
                "date_heure": (start + timedelta(minutes=15 * i)).isoformat(),
                "consommation": 40000 + i,
            }
            for i in range(count)
        ],
    }


def test_fetch_records_sends_expected_query(
    httpx_mock: HTTPXMock,
    settings: Settings,
    window: ExtractionWindow,
    records_payload: dict[str, Any],
) -> None:
    httpx_mock.add_response(json=records_payload)

    with OdreClient(settings) as client:
        records = client.fetch_records(window)
        assert client.calls.count == 1

    assert len(records) == 2
    request = httpx_mock.get_requests()[0]
    assert request.url.path.endswith("/catalog/datasets/eco2mix-national-tr/records")
    assert query_of(request) == {
        "where": window.to_odsql(),
        "order_by": "date_heure",
        "limit": "100",
        "offset": "0",
        # Sans ce paramètre, l'interprétation du fuseau dépendrait du dataset
        "timezone": "UTC",
    }


def test_fetch_records_paginates_until_partial_page(
    httpx_mock: HTTPXMock,
    settings: Settings,
    window: ExtractionWindow,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(extract_odre, "RECORDS_PAGE_SIZE", 2)
    httpx_mock.add_response(json=page(2))
    httpx_mock.add_response(json=page(1))

    with OdreClient(settings) as client:
        records = client.fetch_records(window)

        assert len(records) == 3
        assert client.calls.count == 2

    offsets = [query_of(r)["offset"] for r in httpx_mock.get_requests()]
    assert offsets == ["0", "2"]


# Au-delà de la profondeur de `/records`, on échoue au lieu de perdre des lignes
def test_fetch_records_raises_beyond_pagination_depth(
    httpx_mock: HTTPXMock,
    settings: Settings,
    window: ExtractionWindow,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(extract_odre, "RECORDS_PAGE_SIZE", 2)
    monkeypatch.setattr(extract_odre, "RECORDS_MAX_OFFSET", 2)
    httpx_mock.add_response(json=page(2))
    httpx_mock.add_response(json=page(2))

    with (
        OdreClient(settings) as client,
        pytest.raises(PaginationLimitExceededError, match="exports/csv"),
    ):
        client.fetch_records(window)


def test_transient_status_is_retried(
    httpx_mock: HTTPXMock,
    settings: Settings,
    window: ExtractionWindow,
    records_payload: dict[str, Any],
) -> None:
    httpx_mock.add_response(status_code=503)
    httpx_mock.add_response(json=records_payload)

    with OdreClient(settings) as client:
        records = client.fetch_records(window)

        # Les deux tentatives comptent dans le quota mensuel
        assert client.calls.count == 2

    assert len(records) == 2


# ODRE prefixe ses exports d'un BOM, qui se colle au nom de la 1re colonne
def test_export_csv_strips_the_utf8_bom(
    httpx_mock: HTTPXMock,
    settings: Settings,
    window: ExtractionWindow,
) -> None:
    csv_text = "perimetre;date_heure;consommation\nFrance;2026-09-07T03:00:00+00:00;42000\n"
    httpx_mock.add_response(content=("\ufeff" + csv_text).encode("utf-8"))

    with OdreClient(settings) as client:
        records = client.fetch_export_csv(window)

    assert records == [
        {
            "perimetre": "France",
            "date_heure": "2026-09-07T03:00:00+00:00",
            "consommation": "42000",
        }
    ]


# `/records` s'arrête à 10 000 lignes : un rattrapage y perdrait les plus anciennes
@pytest.mark.parametrize(("jours", "chemin"), [(0.125, "/records"), (365, "/exports/csv")])
def test_une_longue_fenetre_passe_par_l_export(
    httpx_mock: HTTPXMock, settings: Settings, jours: float, chemin: str
) -> None:
    fenetre = ExtractionWindow(start=NOW - timedelta(days=jours), end=NOW)
    reponse = {"json": page(1)} if chemin == "/records" else {"text": "date_heure\n"}
    httpx_mock.add_response(**reponse)
    with OdreClient(settings) as client:
        client.fetch_window(fenetre)
    assert httpx_mock.get_request().url.path.endswith(chemin)
