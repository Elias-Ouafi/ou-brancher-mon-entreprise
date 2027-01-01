from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pytest
from pytest_httpx import HTTPXMock

from ingestion import cli, extract_voisins
from ingestion.config import Settings
from ingestion.europe import Localisation
from ingestion.geocode import GeocodingError
from ingestion.regions_ue import RATTACHEMENTS, _region_belge

NOMINATIM_URL = "https://nominatim.test/search"
INVERSE_URL = "https://nominatim.test/reverse"
CONSEILS_URL = "https://conseils.test/query"
DISTRICTS_URL = "https://districts.test/query"


def test_irish_rents_ask_each_council_but_cork(httpx_mock: HTTPXMock, settings: Settings) -> None:
    entete = "Census Year,Sex,Administrative Counties 2019,C03753V04502,VALUE"
    lignes = [
        f"2022,Both Sexes,{nom},{code},1"
        for nom in (
            "Ireland",
            "Cork City Council",
            "Carlow County Council",
            "Dún Laoghaire-Rathdown County Council",
        )
        for code in ("HC", "OD", "HD", "PD", "D", "T")
    ]
    httpx_mock.add_response(text="\n".join([entete, *lignes]))
    httpx_mock.add_response(json=[], is_reusable=True)

    assert extract_voisins._loyers_irlande(extract_voisins._Acces(settings)) == []
    conseils = {r.url.params.get("LocalAuthority") for r in httpx_mock.get_requests()[1:]}
    assert conseils == {"CARLOW COUNTY COUNCIL", "DUN LAOGHAIRE RATHDOWN CO CO"}


def reglages(settings: Settings, database: Path) -> Settings:
    return settings.model_copy(
        update={
            "nominatim_url": NOMINATIM_URL,
            "nominatim_inverse_url": INVERSE_URL,
            "nominatim_pause_seconds": 0.0,
            "conseils_irlande_url": CONSEILS_URL,
            "districts_ons_url": DISTRICTS_URL,
            "duckdb_path": database,
        }
    )


def osm(nom: str, adresse: dict[str, str] | None = None, **codes: str) -> dict[str, Any]:
    return {"name": nom, "address": adresse or {}, "extratags": codes or None}


def conseil(**attributs: str) -> dict[str, Any]:
    return {"features": [{"attributes": attributs}]}


MUNICH = osm("München", **{"de:amtlicher_gemeindeschluessel": "09162000"})
ZURICH = osm(
    "Zürich", {"ISO3166-2-lvl4": "CH-ZH", "state": "Zurich"}, **{"swisstopo:BFS_NUMMER": "261"}
)


@pytest.mark.parametrize(
    ("pays", "reponse", "attendu"),
    [
        ("DE", MUNICH, ("DE212", "09162000", "München")),
        ("DE", osm("Mare"), None),
        ("AT", osm("Eisenstadt", **{"ref:at:gkz": "10101"}), ("AT112", "10101", "Eisenstadt")),
        ("AT", osm("Mare"), None),
        ("PT", osm("Alvalade", **{"ref:ine": "110654"}), ("PT1A0", "1106", "Lisboa")),
        ("PT", osm("Mare"), None),
        ("BE", osm("", {"town": "Nergens", "city": "Gent"}), ("BE2", "44021", "Gent")),
        ("BE", osm("", {"town": "Nergens"}), None),
        ("LU", osm("Luxembourg", **{"ref:lau2": "0304"}), ("LU000", "0304", "Luxembourg")),
        ("LU", osm("Mare"), None),
        ("CH", ZURICH, ("ZH", "261", "Zürich")),
        ("CH", osm("Mare"), None),
        (
            "IE",
            conseil(ENG_NAME_VALUE="DUBLIN CITY COUNCIL"),
            ("IE061", "DUBLIN CITY COUNCIL", "Dublin City Council"),
        ),
        ("IE", {"features": []}, None),
        (
            "GB",
            conseil(LAD25CD="E09000033", LAD25NM="Westminster"),
            ("E09000033", "E09000033", "Westminster"),
        ),
        ("GB", {"features": []}, None),
    ],
)
def test_address_finds_its_territory(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    pays: str,
    reponse: dict[str, Any],
    attendu: tuple[str | None, str, str] | None,
) -> None:
    httpx_mock.add_response(json=reponse)
    lieu = Localisation("ici", pays, 50.0, 4.0)
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        trouve = RATTACHEMENTS[pays](lieu, connection, reglages(settings, medallion_db))

    if attendu is None:
        assert trouve is None
    else:
        assert trouve is not None
        assert (trouve.code_region, trouve.code_commune, trouve.commune) == attendu


# ArcGIS répond 200 avec une erreur dans le corps
def test_service_error_is_not_an_address_without_council(
    httpx_mock: HTTPXMock, settings: Settings, medallion_db: Path
) -> None:
    httpx_mock.add_response(json={"error": {"code": 400}})
    with (
        duckdb.connect(str(medallion_db), read_only=True) as connection,
        pytest.raises(GeocodingError, match="sans territoire"),
    ):
        RATTACHEMENTS["GB"](
            Localisation("ici", "GB", 51.5, -0.1), connection, reglages(settings, medallion_db)
        )


# L'ElCom ne publie aucun tarif au-delà de 20 000 MWh
def test_missing_band_has_no_period(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    suisse = {
        "display_name": "Suisse", "lat": "46.8", "lon": "8.2", "place_rank": 4,
        "category": "boundary", "type": "administrative", "addresstype": "country",
        "boundingbox": ["45.8", "47.8", "5.9", "10.5"], "address": {"country_code": "ch"},
    }  # fmt: skip
    httpx_mock.add_response(json=[suisse])
    monkeypatch.setattr(cli, "get_settings", lambda: reglages(settings, medallion_db))

    assert cli.main(["europe", "--adresse", "Suisse", "--conso", "70000"]) == 0
    sortie = capsys.readouterr().out
    assert "non publié" in sortie and "None" not in sortie


@pytest.mark.parametrize(
    ("pays", "type_lieu", "rang", "reponse", "attendus"),
    [
        (
            "gb",
            "road",
            26,
            conseil(LAD25CD="E09000033", LAD25NM="Westminster"),
            [
                "Pays : Royaume-Uni",
                "0,2500 €/kWh",
                "DESNZ, au change moyen, 2025-T2 – 2026-T1)",
                "60,0 % des 6 000 entreprises créées en 2022",
                "encore actives en 2025, plus que la moyenne du pays",
                "ONS)",
                "70 à Westminster, 70,0 %",
                "bureaux : 600 £/m² par an, +200 % face à la moyenne d'Angleterre",
                "au niveau de 04/2021",
                "Proche (33 / 11 kV, à 1,1 km) : 2,0 MVA, poste ou réseau amont saturé (SSEN,",
                "Voisin (11 kV, à 2,2 km) : 12,0 MVA (Northern Powergrid, 2026-12)",
                "Supported by Northern Powergrid Open Data",
            ],
        ),
        (
            "ch",
            "city",
            14,
            ZURICH,
            [
                "0,3000 €/kWh",
                "au change moyen, 2027)",
                "65,0 % des entreprises créées en 2021",
                "encore actives en 2024 (Suisse : 63,0 % ; OFS)",
                "50 dans le canton (Zurich), 50,0 %",
                "Habitants de ce territoire",
                "loyer des logements (zone Zürich) : 20,0 CHF/m² par mois, +25 %",
            ],
        ),
        (
            "gb",
            "road",
            26,
            conseil(LAD25CD="N09000003", LAD25NM="Belfast"),
            ["34 à Belfast, 34,0 %", "(Irlande du Nord : 32,0 % ; NISRA, recensement, 2021)"],
        ),
        (
            "ie",
            "road",
            26,
            conseil(ENG_NAME_VALUE="DUBLIN CITY COUNCIL"),
            [
                "45 à Dublin City Council",
                "bureaux : 150 €/m² par an, médiane de 1 200 surfaces, au niveau de 04/2011",
                "pas le loyer demandé aujourd'hui",
            ],
        ),
        (
            "ie",
            "road",
            26,
            conseil(ENG_NAME_VALUE="CORK CITY COUNCIL"),
            ["Loyer des locaux : non disponible pour Cork City Council (Tailte Éireann)"],
        ),
        (
            "de",
            "city",
            12,
            osm("Unterföhring", **{"de:amtlicher_gemeindeschluessel": "09184147"}),
            [
                "30 dans l'arrondissement (Kreis) de la commune, 30,0 %",
                "Survie à 3 ans : non",
                "terrain prêt à bâtir (zone München, Landkreis) : 1 000 €/m², +400 %",
                "2025, 40 ventes)",
                "pas le prix d'un bureau",
            ],
        ),
        (
            "pt",
            "city",
            14,
            osm("Lisboa", **{"ref:ine": "1106"}),
            [
                "Diplômés du supérieur : à Lisboa, 40,0 %",
                "postes de Lisboa (1 en tout)",
                "Alameda (60/10 kV) : 3,5 MVA (E-REDES, 2025)",
                "Prix des locaux : non disponible, aucune source",
            ],
        ),
        (
            "be",
            "city",
            14,
            osm("", {"city": "Gent"}),
            [
                "la Belgique est absente d'Eurostat ; à défaut, radiations de la TVA en 2025 :"
                " 8,0 % des 700 assujettis (Région flamande ; Belgique : 9,0 % ; Statbel)",
                "Diplômés du supérieur : non disponibles",
                "ni maison vendue, prix médian à Gent (Statbel)",
            ],
        ),
        (
            "at",
            "city",
            14,
            osm("Eisenstadt", **{"ref:at:gkz": "10101"}),
            ["terrain à bâtir (Eisenstadt) : 300 €/m², +50 % face à la commune médiane"],
        ),
        (
            "lu",
            "city",
            14,
            osm("Luxembourg", **{"ref:lau2": "0304"}),
            ["ne départage aucune adresse"],
        ),
    ],
)
def test_neighbour_end_to_end(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pays: str,
    type_lieu: str,
    rang: int,
    reponse: dict[str, Any],
    attendus: list[str],
) -> None:
    lieu = {
        "display_name": "une adresse",
        "lat": "50.0",
        "lon": "4.0",
        "place_rank": rang,
        "category": "boundary" if type_lieu == "city" else "highway",
        "type": "administrative" if type_lieu == "city" else "residential",
        "boundingbox": ["49.9", "50.1", "3.9", "4.1"],
        "addresstype": type_lieu,
        "address": {"country_code": pays},
    }
    httpx_mock.add_response(json=[lieu])
    httpx_mock.add_response(json=reponse)
    monkeypatch.setattr(cli, "get_settings", lambda: reglages(settings, medallion_db))

    assert cli.main(["europe", "--adresse", "une adresse", "--conso", "350"]) == 0
    sortie = capsys.readouterr().out
    for attendu in attendus:
        assert attendu in sortie, sortie


# Une commune rangée dans la mauvaise région prendrait les taux d'une autre
def test_region_belge_d_apres_le_code_de_la_commune() -> None:
    codes = {"21004": "BE1", "25072": "BE3", "62063": "BE3", "23088": "BE2", "71016": "BE2"}
    assert {code: _region_belge(code) for code in codes} == codes


def test_piece_jointe_trouvee_depuis_sa_page(httpx_mock: HTTPXMock, settings: Settings) -> None:
    acces = extract_voisins._Acces(settings)
    pieces = [{"url": None}, {"url": "https://gov.test/table_341.xlsx"}]
    httpx_mock.add_response(json={"details": {"attachments": pieces}})
    httpx_mock.add_response(url="https://gov.test/table_341.xlsx", content=b"x")
    assert acces.piece_jointe("https://gov.test/page", r"table_341\.xlsx$") == b"x"

    httpx_mock.add_response(json={})
    with pytest.raises(extract_voisins.VoisinError, match="absent"):
        acces.piece_jointe("https://gov.test/vide", "x")
