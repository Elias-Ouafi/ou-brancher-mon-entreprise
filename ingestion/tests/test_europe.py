from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pytest
from pytest_httpx import HTTPXMock

from ingestion import cli
from ingestion.config import Settings
from ingestion.europe import (
    Localisation,
    PaysNonCouvertError,
    SurvieRegion,
    lire_pays,
    lire_survie_region,
    localiser,
)
from ingestion.extract_ember import EmberError, lire_csv, telecharger_intensites
from ingestion.extract_eurostat import EurostatClient, aplatir_json_stat
from ingestion.geocode import AdresseIntrouvableError, GeocodingError
from ingestion.regions_ue import RATTACHEMENTS, Rattachement

NOMINATIM_URL = "https://nominatim.test/search"
INVERSE_URL = "https://nominatim.test/reverse"
IGN_URL = "https://ign.test/items"
PDOK_URL = "https://pdok.test/collections"
EMBER_URL = "https://ember.test/yearly.csv"
ENTETE_EMBER = (
    "Area,ISO 3 code,Year,Area type,Electricity source,Generation (TWh),"
    "Emissions intensity (gCO2e/kWh),EU member"
)


def reponse_nominatim(pays: str, type_lieu: str = "road", rang: int = 26) -> list[dict[str, Any]]:
    return [
        {
            "display_name": "Via Roma, Milan, Lombardie, Italie",
            "lat": "45.4642",
            "lon": "9.1900",
            "place_rank": rang,
            "category": "boundary" if rang <= 16 else "place",
            "type": "administrative",
            "boundingbox": ["45.0", "46.0", "9.0", "10.0"],
            "addresstype": type_lieu,
            "address": {"country_code": pays},
        }
    ]


def commune_italienne(nom: str, istat: str | None, cadastral: str) -> dict[str, Any]:
    codes = {"ref:ISTAT": istat, "ref:catasto": cadastral} if istat else {}
    return {"name": nom, "extratags": codes or None}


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


# Le centre d'une province ou d'une île tombe dans un village quelconque : aucun chiffre local, et
# aucune question au service des communes
@pytest.mark.parametrize(("type_lieu", "rang"), [("county", 12), ("state", 8), ("island", 17)])
def test_too_wide_a_place_gets_no_local_figure(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    type_lieu: str,
    rang: int,
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("it", type_lieu, rang))

    sortie = sortie_europe(settings, monkeypatch, capsys, medallion_db)

    assert "Pays : Italie (IT)" in sortie
    assert "préciser une commune ou une rue" in sortie
    assert "Diplômés du supérieur" not in sortie


def test_natural_area_is_too_wide(httpx_mock: HTTPXMock, settings: Settings) -> None:
    vallee = reponse_nominatim("it", "valley", 22)
    vallee[0]["category"] = "natural"
    parc = reponse_nominatim("nl", "protected_area", 25)
    parc[0] |= {"category": "boundary", "type": "protected_area"}
    for reponse in (vallee, parc):
        httpx_mock.add_response(json=reponse)
        assert not localiser("un lieu", settings=settings).precise


# La Grand-Place de Bruxelles est un site classé : un périmètre de 150 mètres
def test_listed_square_is_not_too_wide(httpx_mock: HTTPXMock, settings: Settings) -> None:
    place = reponse_nominatim("be", "protected_area", 25)
    place[0] |= {
        "category": "boundary",
        "type": "protected_area",
        "boundingbox": ["50.8460", "50.8474", "4.3512", "4.3537"],
    }
    httpx_mock.add_response(json=place)
    assert localiser("Grand-Place, Bruxelles", settings=settings).precise


# La ville d'un même nom ailleurs dans le monde ne remplace pas la province
def test_city_comes_before_the_province_of_the_same_name(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    province = reponse_nominatim("it", "county", 12)
    ailleurs = reponse_nominatim("it", "town", 16)
    ailleurs[0] |= {"lat": "8.04", "display_name": "Ailleurs", "namedetails": {"name": "Trento"}}
    ville = reponse_nominatim("it", "city", 16)
    ville[0] |= {
        "lat": "45.50",
        "display_name": "Ville",
        "namedetails": {"name": "Trient", "name:it": "Trénto"},
    }
    voisine = reponse_nominatim("it", "village", 16)
    voisine[0] |= {"display_name": "Voisine", "namedetails": {"name": "Civezzano Trento"}}
    httpx_mock.add_response(json=province + ailleurs + voisine + ville)
    httpx_mock.add_response(json=province + ailleurs)

    lieu = localiser("Trento, Italia", settings=settings)
    assert (lieu.libelle, lieu.precise) == ("Ville", True)
    assert not localiser("Trento", settings=settings).precise


# Rome et Madrid ont le rang 15 ; au rang 14, seul un lieu néerlandais est une commune
@pytest.mark.parametrize(
    ("pays", "rang", "precise"), [("nl", 14, True), ("it", 14, False), ("it", 15, True)]
)
def test_rank_of_a_municipality(
    httpx_mock: HTTPXMock, settings: Settings, pays: str, rang: int, precise: bool
) -> None:
    httpx_mock.add_response(json=reponse_nominatim(pays, "municipality", rang))

    assert localiser("Zaanstad", settings=settings).precise is precise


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
    with pytest.raises(PaysNonCouvertError, match="US"):
        lire_pays("US", database=medallion_db)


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
    httpx_mock.add_response(json=commune_italienne("Milano", "015146", "F205"))
    reglages = settings.model_copy(
        update={
            "nominatim_url": NOMINATIM_URL,
            "nominatim_inverse_url": INVERSE_URL,
            "nominatim_pause_seconds": 0.0,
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
    assert "40 à Milano, 40,0 % des habitants de 9 ans et plus (Italie : 20,0 %" in sortie
    assert "commerces : de 2 000 à 3 000 €/m²" in sortie
    assert "loyer non disponible" in sortie
    assert "Commune retenue pour les chiffres locaux : Milano" in sortie
    # L'état rare et cher ne compte pas, ni le loyer au m² net
    assert "bureaux : de 1 500 à 5 000 €/m² à l'achat selon la zone (2 zones)" in sortie
    assert (
        "médiane 3 000 €/m², +50 % face à la zone italienne médiane ; loyer de 10,0 à 12,0"
        in sortie
    )


def test_europe_command_refuses_a_country_outside_the_union(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("us"))
    reglages = settings.model_copy(
        update={"nominatim_url": NOMINATIM_URL, "duckdb_path": medallion_db}
    )
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)

    assert cli.main(["europe", "--adresse", "Boston"]) == 1


def test_survival_cube_keeps_the_regions_of_the_covered_countries(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    regions = ["ES511", "ESZZZ", "PL911"]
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


def rattacher(lieu: Localisation, settings: Settings, database: Path) -> Rattachement | None:
    reglages = settings.model_copy(
        update={
            "ign_es_url": IGN_URL,
            "pdok_cbs_url": PDOK_URL,
            "nominatim_inverse_url": INVERSE_URL,
            "nominatim_pause_seconds": 0.0,
        }
    )
    with duckdb.connect(str(database), read_only=True) as connection:
        return RATTACHEMENTS[lieu.code_pays](lieu, connection, reglages)


# La province contient aussi le point, sans code de région ; la commune voisine ne le contient pas
def test_spanish_address_comes_from_the_municipality(
    httpx_mock: HTTPXMock, settings: Settings, medallion_db: Path
) -> None:
    palma = {"codnut3": "ES532", "nationalcode": "34040707040", "nameunit": "Palma"}
    entites = [
        territoire(2.65, 39.57, codnut3=None, nationalcode="34040700000", nameunit="Illes Balears"),
        territoire(3.65, 39.57, codnut3="ES533", nationalcode="34040707032", nameunit="Maó"),
        territoire(2.65, 39.57, **palma),
    ]
    entites[2]["geometry"] = {
        "type": "Polygon",
        "coordinates": entites[2]["geometry"]["coordinates"][0],
    }
    httpx_mock.add_response(json={"features": entites})
    httpx_mock.add_response(json={"features": []})
    lieu = Localisation("Palma", "ES", 39.57, 2.65)

    assert rattacher(lieu, settings, medallion_db) == Rattachement("ES532", "07040", "Palma")
    assert rattacher(lieu, settings, medallion_db) is None
    requete = httpx_mock.get_requests()[0]
    assert requete.url.params["bbox"] == "2.649900,39.569900,2.650100,39.570100"


def decoupages_neerlandais(httpx_mock: HTTPXMock, corop: str = "CR23") -> None:
    # Le point simulé par Nominatim, 45,4642 et 9,19, sert aussi ici
    communes = [
        territoire(9.19, 45.4642, statcode="GM0457", statnaam="Weesp", jaarcode=2016),
        territoire(9.19, 45.4642, statcode="GM0363", statnaam="Amsterdam", jaarcode=2024),
        territoire(9.19, 45.4642, statcode="GM9999", statnaam="Fusion", jaarcode=2026),
    ]
    regions = [
        territoire(9.19, 45.4642, statcode="CR24", jaarcode=2016),
        territoire(9.19, 45.4642, statcode=corop, jaarcode=2026),
    ]
    httpx_mock.add_response(json={"features": communes})
    httpx_mock.add_response(json={"features": regions})


# La commune suit le découpage des diplômés (2024), la région le plus récent
def test_dutch_address_follows_the_right_boundaries(
    httpx_mock: HTTPXMock, settings: Settings, medallion_db: Path
) -> None:
    decoupages_neerlandais(httpx_mock)
    lieu = Localisation("Amsterdam", "NL", 45.4642, 9.19)

    attendu = Rattachement("NL32B", "GM0363", "Amsterdam")
    assert rattacher(lieu, settings, medallion_db) == attendu
    chemins = [r.url.path for r in httpx_mock.get_requests()]
    assert chemins == [
        "/collections/gemeente_gegeneraliseerd/items",
        "/collections/coropgebied_gegeneraliseerd/items",
    ]


# Muravera : province de Cagliari depuis 2026, mais région du Sud Sardegna pour Eurostat
@pytest.mark.parametrize(
    ("istat", "attendu"),
    [
        ("111042", Rattachement("ITG2H", "111042", "Muravera", "F808")),
        ("999001", Rattachement(None, "999001", "Muravera", "F808")),
        (None, None),
    ],
)
def test_italian_address_reads_the_codes_of_its_municipality(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    istat: str | None,
    attendu: Rattachement | None,
) -> None:
    httpx_mock.add_response(json=commune_italienne("Muravera", istat, "F808"))

    assert rattacher(Localisation("Costa Rei", "IT", 39.25, 9.57), settings, medallion_db) == (
        attendu
    )


@pytest.mark.parametrize("reponse", [{"erreur": "inattendue"}, {"features": [{"autre": 1}]}])
def test_malformed_municipality_answer_is_reported(
    httpx_mock: HTTPXMock, settings: Settings, medallion_db: Path, reponse: Any
) -> None:
    httpx_mock.add_response(json=reponse)

    with pytest.raises(GeocodingError, match="commune de l'adresse"):
        rattacher(Localisation("Palma", "ES", 39.57, 2.65), settings, medallion_db)


def sortie_europe(
    reglages: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database: Path,
) -> str:
    reglages = reglages.model_copy(
        update={
            "nominatim_url": NOMINATIM_URL,
            "nominatim_inverse_url": INVERSE_URL,
            "nominatim_pause_seconds": 0.0,
            "pdok_cbs_url": PDOK_URL,
            "duckdb_path": database,
        }
    )
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)
    assert cli.main(["europe", "--adresse", "une adresse"]) == 0
    return capsys.readouterr().out


@pytest.mark.parametrize(
    ("corop", "attendu"),
    [("CR01", "Survie à 3 ans : non disponible dans cette région"), ("CR23", "taux recalculé")],
)
def test_dutch_address_end_to_end(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    corop: str,
    attendu: str,
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("nl"))
    decoupages_neerlandais(httpx_mock, corop)

    sortie = sortie_europe(settings, monkeypatch, capsys, medallion_db)

    assert "Pays : Pays-Bas (NL)" in sortie
    assert attendu in sortie
    assert "50 à Amsterdam, 50,0 %" in sortie
    assert "ni valeur fiscale moyenne d'un logement à Amsterdam (CBS)" in sortie
    assert "Puissance disponible : non disponible" in sortie


def test_italian_municipality_without_figures(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("it"))
    httpx_mock.add_response(json=commune_italienne("Muravera", "111042", "F808"))

    sortie = sortie_europe(settings, monkeypatch, capsys, medallion_db)

    assert "Diplômés du supérieur : non disponibles pour Muravera" in sortie
    assert "Prix des locaux : non disponible pour Muravera (OMI)" in sortie


@pytest.mark.parametrize(
    ("statut", "attendu"),
    [(500, "le service qui donne la commune ne répond pas"), (200, "commune non reconnue")],
)
def test_europe_command_survives_a_missing_municipality(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    statut: int,
    attendu: str,
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("it"))
    httpx_mock.add_response(status_code=statut, json=commune_italienne("Mare", None, ""))

    sortie = sortie_europe(settings, monkeypatch, capsys, medallion_db)

    assert "Pays : Italie (IT)" in sortie
    assert attendu in sortie


def test_other_country_asks_for_no_region(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    httpx_mock.add_response(json=reponse_nominatim("pl"))
    reglages = settings.model_copy(
        update={"nominatim_url": NOMINATIM_URL, "duckdb_path": medallion_db}
    )
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)

    assert cli.main(["europe", "--adresse", "Varsovie"]) == 0
    assert "Survie" not in capsys.readouterr().out
    assert len(httpx_mock.get_requests()) == 1
