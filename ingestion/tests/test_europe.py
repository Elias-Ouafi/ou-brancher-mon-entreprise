from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pytest
from pytest_httpx import HTTPXMock

from ingestion import cli
from ingestion.config import Settings
from ingestion.europe import (
    HorsUnionEuropeenneError,
    Localisation,
    SurvieRegion,
    lire_pays,
    lire_survie_region,
    localiser,
)
from ingestion.extract_ember import EmberError, lire_csv, telecharger_intensites
from ingestion.extract_eurostat import EurostatClient, aplatir_json_stat
from ingestion.geocode import AdresseIntrouvableError, GeocodingError
from ingestion.regions_ue import REGION_PAR_PAYS

NOMINATIM_URL = "https://nominatim.test/search"
IGN_URL = "https://ign.test/items"
PDOK_URL = "https://pdok.test/items"
EMBER_URL = "https://ember.test/yearly.csv"
ENTETE_EMBER = (
    "Area,ISO 3 code,Year,Area type,Electricity source,Generation (TWh),"
    "Emissions intensity (gCO2e/kWh),EU member"
)


def reponse_nominatim(pays: str) -> list[dict[str, Any]]:
    return [
        {
            "display_name": "Via Roma, Milan, Lombardie, Italie",
            "lat": "45.4642",
            "lon": "9.1900",
            "address": {"country_code": pays, "ISO3166-2-lvl6": "IT-MI", "city": "Milan"},
        }
    ]


# Un carré de 0,2 degré autour du centre donné
def territoire(longitude: float, latitude: float, **proprietes: Any) -> dict[str, Any]:
    x, y, d = longitude, latitude, 0.1
    anneau = [[x - d, y - d], [x + d, y - d], [x + d, y + d], [x - d, y + d], [x - d, y - d]]
    return {
        "properties": proprietes,
        "geometry": {"type": "MultiPolygon", "coordinates": [[anneau]]},
    }


def survie(database: Path, region: str, activite: str | None = None) -> SurvieRegion | None:
    with duckdb.connect(str(database), read_only=True) as connection:
        return lire_survie_region(connection, region, activite)


def test_country_code_of_the_cube_is_kept() -> None:
    cube = {
        "id": ["geo", "nrg_cons", "tax", "time"],
        "size": [2, 1, 1, 1],
        "dimension": {
            "geo": {"category": {"index": {"FR": 0, "IT": 1}, "label": {}}},
            "nrg_cons": {"category": {"index": {"MWH20-499": 0}, "label": {}}},
            "tax": {"category": {"index": {"X_VAT": 0}, "label": {}}},
            "time": {"category": {"index": {"2026-S1": 0}, "label": {}}},
        },
        "value": {"0": 0.20, "1": 0.26},
        "status": {},
    }

    assert [(r["pays"], r["prix_eur_kwh"]) for r in aplatir_json_stat(cube)] == [
        ("FR", 0.20),
        ("IT", 0.26),
    ]


def test_ember_keeps_eu_countries_total_generation() -> None:
    contenu = (
        f"{ENTETE_EMBER}\n"
        "France,FRA,2025,Country or economy,Total generation,540,41.2,True\n"
        "France,FRA,2025,Country or economy,Nuclear,360,5,True\n"
        "Norway,NOR,2025,Country or economy,Total generation,150,30,False\n"
        "EU,EU,2025,Region,Total generation,2700,210,\n"
        "Malta,MLT,2025,Country or economy,Total generation,2,,True\n"
    ).encode("utf-8-sig")

    assert lire_csv(contenu) == [
        {
            "iso3": "FRA",
            "annee": "2025",
            "pays_ember": "France",
            "production_twh": 540.0,
            "intensite_g_co2e_kwh": 41.2,
        }
    ]


def test_unexpected_ember_file_is_rejected() -> None:
    with pytest.raises(EmberError, match="colonnes absentes"):
        lire_csv(b"Area,Year\nFrance,2025\n")


def test_ember_file_is_downloaded(httpx_mock: HTTPXMock, settings: Settings) -> None:
    httpx_mock.add_response(
        url=EMBER_URL,
        content=f"{ENTETE_EMBER}\nItaly,ITA,2025,Country or economy,Total generation,"
        "260,284,True\n".encode(),
    )
    reglages = settings.model_copy(update={"ember_url": EMBER_URL})

    assert [ligne["iso3"] for ligne in telecharger_intensites(settings=reglages)] == ["ITA"]


def test_address_abroad_gives_its_country(httpx_mock: HTTPXMock, settings: Settings) -> None:
    httpx_mock.add_response(json=reponse_nominatim("it"))
    reglages = settings.model_copy(update={"nominatim_url": NOMINATIM_URL})

    localisation = localiser("Via Roma 1, Milano", settings=reglages)

    assert localisation.code_pays == "IT"
    assert localisation.latitude == pytest.approx(45.4642)
    requete = httpx_mock.get_requests()[0]
    assert requete.url.params["accept-language"] == "fr"


# La province s'appelle comme sa capitale : elle ne doit pas passer pour la commune du hameau
def test_hamlet_keeps_its_municipality_not_its_province(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    hameau = {
        "display_name": "Pula, Costa Rei, Muravera, Cagliari, Sardaigne, Italie",
        "lat": "39.25",
        "lon": "9.57",
        "address": {"country_code": "it", "village": "Costa Rei", "county": "Cagliari"},
    }
    httpx_mock.add_response(json=[hameau])
    reglages = settings.model_copy(update={"nominatim_url": NOMINATIM_URL})

    assert localiser("Costa Rei", settings=reglages).communes == (
        "Costa Rei",
        "Muravera",
        "Costa Rei",
        "Pula",
    )


def test_unknown_address_abroad_is_reported(httpx_mock: HTTPXMock, settings: Settings) -> None:
    httpx_mock.add_response(json=[])
    reglages = settings.model_copy(update={"nominatim_url": NOMINATIM_URL})

    with pytest.raises(AdresseIntrouvableError):
        localiser("nulle part", settings=reglages)


def test_country_is_compared_with_france_in_the_same_band(medallion_db: Path) -> None:
    italie, france = lire_pays("IT", conso_mwh=350, database=medallion_db)

    assert italie.pays == "Italie" and italie.code_tranche == "IB"
    assert italie.prix_reference_eur_kwh == pytest.approx(0.26)
    assert (italie.premier_semestre_reference, italie.dernier_semestre) == ("2025-S2", "2026-S1")
    assert italie.intensite_g_co2e_kwh == 300 and italie.est_decarbone is False
    assert france is not None
    assert france.prix_reference_eur_kwh == pytest.approx(0.20)
    assert (france.intensite_g_co2e_kwh, france.annee_carbone) == (40, 2025)


def test_country_without_figures_stays_listed(medallion_db: Path) -> None:
    allemagne, _ = lire_pays("DE", conso_mwh=350, database=medallion_db)

    assert allemagne.prix_reference_eur_kwh is None
    assert allemagne.est_decarbone is None


def test_country_outside_the_union_is_refused(medallion_db: Path) -> None:
    with pytest.raises(HorsUnionEuropeenneError, match="GB"):
        lire_pays("GB", database=medallion_db)


def test_missing_warehouse_asks_for_a_refresh(tmp_path: Path) -> None:
    from ingestion.diagnostic import DonneesAbsentesError

    with pytest.raises(DonneesAbsentesError, match="introuvable"):
        lire_pays("IT", database=tmp_path / "absent.duckdb")


def test_europe_command_end_to_end(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("it"))
    reglages = settings.model_copy(
        update={
            "nominatim_url": NOMINATIM_URL,
            "duckdb_path": medallion_db,
        }
    )
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)

    code = cli.main(
        ["europe", "--adresse", "Via Roma 1, Milano", "--conso", "350", "--activite", "logistique"]
    )

    sortie = capsys.readouterr().out
    assert code == 0
    assert "Pays : Italie (IT)" in sortie
    assert "0,2600 €/kWh HTVA pour la tranche IB" in sortie
    assert "(+30 % par rapport à la France)" in sortie
    assert "Électricité décarbonée : non, 300 gCO₂e/kWh" in sortie
    assert "France : 40 selon Ember" in sortie
    assert "60,0 % des 1 050 entreprises créées en 2021 dans la région Milano" in sortie
    assert "faute d'assez de créations dans les transports et l'entreposage" in sortie
    assert "recalculé" not in sortie


def test_europe_command_refuses_a_country_outside_the_union(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("gb"))
    reglages = settings.model_copy(
        update={"nominatim_url": NOMINATIM_URL, "duckdb_path": medallion_db}
    )
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)

    assert cli.main(["europe", "--adresse", "London"]) == 1


def test_survival_cube_keeps_the_regions_of_the_covered_countries(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    regions = ["ES511", "ESZZZ", "DE300"]
    cube = {
        "id": ["indic_sbs", "nace_r2", "geo", "time"],
        "size": [1, 1, 3, 1],
        "dimension": {
            "indic_sbs": {"category": {"index": {"ENT_BRTH_NR": 0}, "label": {}}},
            "nace_r2": {"category": {"index": {"H": 0}, "label": {"H": "Transports"}}},
            "geo": {
                "category": {
                    "index": {code: rang for rang, code in enumerate(regions)},
                    "label": {"ES511": "Barcelona"},
                }
            },
            "time": {"category": {"index": {"2021": 0}, "label": {}}},
        },
        "value": {"0": 1200, "1": 3, "2": 900},
        "status": {"0": "b"},
    }
    vide = {**cube, "value": {}}
    httpx_mock.add_response(json=vide)
    httpx_mock.add_response(json=cube)
    reglages = settings.model_copy(update={"eurostat_base_url": "https://eurostat.test/api"})

    with EurostatClient(reglages) as client:
        lignes = client.fetch_survie_regions()

    assert lignes == [
        {
            "region": "ES511",
            "annee": "2021",
            "activite_nace": "H",
            "indicateur": "ENT_BRTH_NR",
            "libelle_region": "Barcelona",
            "libelle_activite": "Transports",
            "statut": "b",
            "nb_entreprises": 1200,
        }
    ]
    mailles = [r.url.params["geoLevel"] for r in httpx_mock.get_requests()]
    assert mailles == ["country", "nuts3"]


def test_region_keeps_its_survival_when_its_code_changes(medallion_db: Path) -> None:
    amsterdam = survie(medallion_db, "NL32B")

    assert amsterdam is not None
    assert (amsterdam.nb_creations, amsterdam.part_active) == (1_000, pytest.approx(0.7))
    assert amsterdam.libelle_region == "Groot-Amsterdam"
    assert amsterdam.recodee is True
    assert amsterdam.position_pays == "en dessous"


# Milan garde 60 % de ses entreprises contre 70 % en Italie, mais n'en crée que d'une activité
# où l'Italie en garde 60 % : l'écart ne vient pas du lieu
def test_region_is_compared_at_equal_activities(medallion_db: Path) -> None:
    milan = survie(medallion_db, "ITC4C")

    assert milan is not None
    assert (milan.annee_creation, milan.annee_constat) == (2021, 2024)
    assert milan.part_active == pytest.approx(0.6)
    assert milan.part_active_pays == pytest.approx((1_000 * 0.6 + 50 * 0.8) / 1_050)
    assert milan.position_pays == "comparable"


def test_survival_uses_the_sector_when_it_has_enough_openings(medallion_db: Path) -> None:
    industrie = survie(medallion_db, "ITC4C", "industrie")
    logistique = survie(medallion_db, "ITC4C", "logistique")

    assert industrie is not None and industrie.activite == "industrie"
    assert logistique is not None and logistique.activite == "ensemble"
    assert survie(medallion_db, "ITC4D") is None


def region(lieu: Localisation, settings: Settings, database: Path) -> str | None:
    reglages = settings.model_copy(update={"ign_es_url": IGN_URL, "pdok_corop_url": PDOK_URL})
    with duckdb.connect(str(database), read_only=True) as connection:
        return REGION_PAR_PAYS[lieu.code_pays](lieu, connection, reglages)


# La province contient aussi le point, sans code de région ; la commune voisine ne le contient pas
def test_spanish_region_comes_from_the_municipality(
    httpx_mock: HTTPXMock, settings: Settings, medallion_db: Path
) -> None:
    entites = [
        territoire(2.65, 39.57, nationallevelname="Provincia", codnut3=None),
        territoire(3.65, 39.57, nationallevelname="Municipio", codnut3="ES533"),
        territoire(2.65, 39.57, nationallevelname="Municipio", codnut3="ES532"),
    ]
    entites[2]["geometry"] = {
        "type": "Polygon",
        "coordinates": entites[2]["geometry"]["coordinates"][0],
    }
    httpx_mock.add_response(json={"features": entites})

    assert region(Localisation("Palma", "ES", 39.57, 2.65), settings, medallion_db) == "ES532"
    requete = httpx_mock.get_requests()[0]
    assert requete.url.params["bbox"] == "2.649900,39.569900,2.650100,39.570100"


def test_dutch_region_follows_the_latest_boundaries(
    httpx_mock: HTTPXMock, settings: Settings, medallion_db: Path
) -> None:
    amsterdam = Localisation("Amsterdam", "NL", 52.37, 4.9)
    entites = [
        territoire(4.9, 52.37, statcode="CR24", jaarcode=2016),
        territoire(4.9, 52.37, statcode="CR23", jaarcode=2026),
    ]
    httpx_mock.add_response(json={"features": entites})
    httpx_mock.add_response(json={"features": []})

    assert region(amsterdam, settings, medallion_db) == "NL32B"
    assert region(amsterdam, settings, medallion_db) is None


@pytest.mark.parametrize(
    ("province", "communes", "attendu"),
    [
        ("IT-MI", ("Milan",), "ITC4C"),
        ("IT-23", ("Aoste",), "ITC20"),
        ("IT-OT", ("Olbia",), "ITG2D"),
        ("IT-SU", ("Carbonia",), "ITG2H"),
        # Nouvelle province de Cagliari : l'ancienne ville métropolitaine, ou l'ancien Sud
        ("IT-CA", ("Quartu Sant'Aleni/Quartu Sant'Elena",), "ITG2F"),
        ("IT-CA", ("Costa Rei", "Muravera"), "ITG2H"),
        ("IT-CA", (), None),
        (None, ("Milan",), None),
    ],
)
def test_italian_region_comes_from_the_province(
    settings: Settings,
    medallion_db: Path,
    province: str | None,
    communes: tuple[str, ...],
    attendu: str | None,
) -> None:
    lieu = Localisation("Italie", "IT", 45.0, 9.0, province, communes)

    assert region(lieu, settings, medallion_db) == attendu


@pytest.mark.parametrize("reponse", [{"erreur": "inattendue"}, {"features": [{"autre": 1}]}])
def test_malformed_region_answer_is_reported(
    httpx_mock: HTTPXMock, settings: Settings, medallion_db: Path, reponse: Any
) -> None:
    httpx_mock.add_response(json=reponse)

    with pytest.raises(GeocodingError, match="région de l'adresse"):
        region(Localisation("Palma", "ES", 39.57, 2.65), settings, medallion_db)


@pytest.mark.parametrize(
    ("statut", "corop", "attendu"),
    [
        (500, "CR23", "le service qui donne la région ne répond pas"),
        (200, "CR99", "région de l'adresse non reconnue"),
        (200, "CR01", "non disponible dans cette région"),
        (200, "CR23", "taux recalculé"),
    ],
)
def test_europe_command_says_what_the_survival_lacks(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    statut: int,
    corop: str,
    attendu: str,
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("nl"))
    entite = territoire(9.19, 45.4642, statcode=corop, jaarcode=2026)
    httpx_mock.add_response(status_code=statut, json={"features": [entite]})
    reglages = settings.model_copy(
        update={
            "nominatim_url": NOMINATIM_URL,
            "pdok_corop_url": PDOK_URL,
            "duckdb_path": medallion_db,
        }
    )
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)

    assert cli.main(["europe", "--adresse", "Amsterdam"]) == 0
    sortie = capsys.readouterr().out
    assert "Pays : Pays-Bas (NL)" in sortie
    assert attendu in sortie


def test_other_country_asks_for_no_region(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("de"))
    reglages = settings.model_copy(
        update={"nominatim_url": NOMINATIM_URL, "duckdb_path": medallion_db}
    )
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)

    assert cli.main(["europe", "--adresse", "Berlin"]) == 0
    assert "Survie" not in capsys.readouterr().out
    assert len(httpx_mock.get_requests()) == 1
