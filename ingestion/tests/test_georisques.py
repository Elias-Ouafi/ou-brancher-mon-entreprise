from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from ingestion.config import Settings
from ingestion.diagnostic import completer_risques, formater_diagnostic, lire_diagnostic
from ingestion.georisques import (
    Exposition,
    exposition,
    lire_risques,
    risques_gaspar,
)
from ingestion.tests.conftest import FIXTURES_DIR
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

GEORISQUES_URL = "https://georisques.test/api/v1/"


def fixture(nom: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / nom).read_text(encoding="utf-8"))


@pytest.fixture
def reglages(settings: Settings) -> Settings:
    return settings.model_copy(update={"georisques_base_url": GEORISQUES_URL})


@pytest.mark.parametrize(
    ("statut", "attendu"),
    [
        ("Risque Existant", Exposition.EXPOSE),
        ("Risque Existant - important", Exposition.EXPOSE),
        ("Risque Concerne", Exposition.EXPOSE),
        ("Risque non Concerne", Exposition.NON_EXPOSE),
        ("Risque non Connu", Exposition.INCONNU),
        ("Risque Inconnu", Exposition.INCONNU),
        ("Risque recensé dans la commune - faible", Exposition.INCONNU),
        ("Statut jamais vu", Exposition.INCONNU),
        (None, Exposition.ABSENT),
    ],
)
def test_statuses_are_classified(statut: str | None, attendu: Exposition) -> None:
    assert exposition(statut) is attendu


def test_unreachable_report_falls_back_on_the_commune(
    httpx_mock: HTTPXMock, reglages: Settings
) -> None:
    httpx_mock.add_exception(
        httpx.RemoteProtocolError("Server disconnected"),
        url=f"{GEORISQUES_URL}resultats_rapport_risque?latlon=8.7386%2C41.9192",
        is_reusable=True,
    )
    # Le point peut rendre aussi une commune voisine : ses risques ne comptent pas
    gaspar = fixture("georisques_gaspar_ajaccio.json")
    gaspar["data"].insert(0, {"code_insee": "2A001", "risques_detail": [{"num_risque": "11"}]})
    httpx_mock.add_response(
        url=f"{GEORISQUES_URL}gaspar/risques?latlon=8.7386%2C41.9192", json=gaspar
    )
    httpx_mock.add_response(
        url=f"{GEORISQUES_URL}zonage_sismique?latlon=8.7386%2C41.9192",
        json={"data": [{"zone_sismicite": "1 - TRES FAIBLE"}]},
    )

    rapport = lire_risques(
        latitude=41.9192, longitude=8.7386, codes_commune={"2A004"}, settings=reglages
    )

    assert rapport.maille == "commune"
    assert rapport.url is None
    assert rapport.risques[0].libelle == "Séisme, zone 1"
    # 17 « Phénomène lié à l'atmosphère » s'efface devant son sous-type 172
    assert [r.code for r in rapport.risques[1:]] == [
        "gaspar_16",
        "gaspar_172",
        "gaspar_21",
        "gaspar_23",
        "gaspar_24",
    ]
    assert all(r.exposition is Exposition.INCONNU for r in rapport.risques)


dbt_requis = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


def _bloc_6(texte: str) -> str:
    return texte[texte.index("6. Risques") :]


@dbt_requis
def test_address_report_is_written_with_its_limit(
    httpx_mock: HTTPXMock, reglages: Settings, medallion_db: Path
) -> None:
    httpx_mock.add_response(json=fixture("georisques_rapport_lyon.json"))
    diagnostic = completer_risques(
        lire_diagnostic(territoire("69382", "Lyon"), database=medallion_db), settings=reglages
    )

    bloc = _bloc_6(formater_diagnostic(diagnostic))
    assert (
        "Naturels, à l'adresse : Inondation, Remontée de nappe, Séisme (faible),"
        " Retrait-gonflement des argiles (modéré), Radon (faible)" in bloc
    )
    assert "Technologiques, à l'adresse : Pollution des sols" in bloc
    assert "non évalués à l'adresse : Rupture de barrage" in bloc
    assert "l'adresse n'est pas concernée : Installations industrielles classées (ICPE)" in bloc
    assert "Rapport officiel : https://www.georisques.gouv.fr/" in bloc
    assert diagnostic.limites["risques_site"] in bloc
    latlon = f"{diagnostic.territoire.longitude},{diagnostic.territoire.latitude}"
    assert httpx_mock.get_requests()[0].url.params["latlon"] == latlon

    mairie = replace(diagnostic.territoire, precision="municipality")
    texte = formater_diagnostic(replace(diagnostic, territoire=mairie))
    assert "Adresse résolue à la commune seulement" in _bloc_6(texte)


@dbt_requis
def test_unreachable_georisques_never_breaks_the_diagnostic(
    httpx_mock: HTTPXMock, reglages: Settings, medallion_db: Path
) -> None:
    httpx_mock.add_exception(httpx.ConnectError("injoignable"), is_reusable=True)
    diagnostic = completer_risques(
        lire_diagnostic(territoire("69123"), database=medallion_db), settings=reglages
    )
    assert diagnostic.risques is None
    assert diagnostic.risques_erreur is not None
    bloc = _bloc_6(formater_diagnostic(diagnostic))
    assert "Géorisques n'a pas répondu, même après plusieurs tentatives" in bloc


@dbt_requis
def test_local_gaspar_export_replaces_the_silent_api(
    httpx_mock: HTTPXMock, reglages: Settings, medallion_db: Path
) -> None:
    httpx_mock.add_exception(httpx.ConnectError("injoignable"), is_reusable=True)
    reglages = reglages.model_copy(update={"duckdb_path": medallion_db})
    diagnostic = completer_risques(
        lire_diagnostic(territoire("69382", "Lyon"), database=medallion_db), settings=reglages
    )

    assert diagnostic.risques is not None and diagnostic.risques_erreur is None
    assert diagnostic.risques.maille == "commune"
    assert diagnostic.risques.millesime == date(2026, 10, 5)
    # Seul le rapport à l'adresse est tenté : l'API commune tomberait avec lui
    assert all("resultats_rapport_risque" in str(r.url) for r in httpx_mock.get_requests())
    bloc = _bloc_6(formater_diagnostic(diagnostic))
    assert "d'après l'export GASPAR du 05/10/2026" in bloc
    assert (
        "Naturels, recensés dans la commune :"
        " Inondation par une crue à débordement lent de cours d'eau" in bloc
    )
    assert "Technologiques, recensés dans la commune : Transport de marchandises" in bloc
    assert "à l'adresse :" not in bloc
    # Le séisme ne figure que dans un export plus ancien
    assert "gaspar_13" not in {r.code for r in diagnostic.risques.risques}


# Commune absente de GASPAR : « non évalué », jamais « aucun risque »
def test_sans_ligne_gaspar_rien_n_est_conclu() -> None:
    assert risques_gaspar([]) is None
