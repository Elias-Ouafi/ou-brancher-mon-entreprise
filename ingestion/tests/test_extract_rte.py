from __future__ import annotations

from datetime import date
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from pytest_httpx import HTTPXMock

from ingestion import manifeste
from ingestion.config import Settings
from ingestion.extract_rte import (
    CALENDAR_PATH,
    TOKEN_PATH,
    DayRange,
    RteTempoClient,
)

RTE_BASE = "https://rte.test"
TOKEN_URL = f"{RTE_BASE}{TOKEN_PATH}"
TODAY = date(2026, 10, 3)


@pytest.fixture
def rte_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "rte_api_base_url": RTE_BASE,
            "rte_client_id": "client-test",
            "rte_client_secret": SecretStr("secret-test"),
        }
    )


# Réponse au format RTE, jours du plus récent au plus ancien comme l'API
def _calendar(*days: tuple[str, str]) -> dict[str, Any]:
    values = [
        {
            "start_date": f"{start}T00:00:00+02:00",
            "end_date": f"{start}T23:59:59+02:00",
            "value": color,
            "updated_date": f"{start}T10:20:00+02:00",
        }
        for start, color in reversed(days)
    ]
    return {"tempo_like_calendars": {"values": values}}


def _is_calendar(request: httpx.Request) -> bool:
    return request.url.path == CALENDAR_PATH


def test_la_demande_de_jeton_reste_hors_du_manifeste(
    httpx_mock: HTTPXMock, rte_settings: Settings
) -> None:
    httpx_mock.add_response(url=TOKEN_URL, json={"access_token": "jeton", "expires_in": 7200})
    httpx_mock.add_response(json=_calendar(("2026-09-01", "BLUE")))
    with manifeste.suivre(), RteTempoClient(rte_settings) as client:
        client.fetch_calendar(DayRange.month(2026, 9), today=date(2026, 10, 1))
        [fichier] = manifeste.prendre()
    assert fichier.url.startswith(RTE_BASE) and TOKEN_PATH not in fichier.url


def test_long_ranges_are_split_and_token_is_reused(
    httpx_mock: HTTPXMock, rte_settings: Settings
) -> None:
    httpx_mock.add_response(url=TOKEN_URL, json={"access_token": "jeton", "expires_in": 7200})
    httpx_mock.add_response(json=_calendar(("2024-01-01", "BLUE")), is_reusable=True)

    with RteTempoClient(rte_settings) as client:
        client.fetch_calendar(DayRange(date(2024, 1, 1), date(2026, 1, 1)), today=TODAY)

    # 731 jours -> 2 tranches de 366 jours au plus, un seul jeton pour les deux
    assert len([r for r in httpx_mock.get_requests() if _is_calendar(r)]) == 2
    assert len(httpx_mock.get_requests(url=TOKEN_URL)) == 1


# RTE répond 400 au-delà de demain
def test_les_jours_a_venir_ne_sont_pas_demandes(
    httpx_mock: HTTPXMock, rte_settings: Settings
) -> None:
    httpx_mock.add_response(url=TOKEN_URL, json={"access_token": "jeton", "expires_in": 7200})
    httpx_mock.add_response(json=_calendar(("2026-10-03", "BLUE"), ("2026-10-04", "BLUE")))
    with RteTempoClient(rte_settings) as client:
        assert (
            client.fetch_calendar(DayRange(date(2027, 1, 1), date(2027, 2, 1)), today=TODAY) == []
        )
        client.fetch_calendar(DayRange(date(2026, 10, 3), date(2026, 11, 1)), today=TODAY)
    [demande] = [r for r in httpx_mock.get_requests() if _is_calendar(r)]
    assert demande.url.params["end_date"].startswith("2026-10-05")
