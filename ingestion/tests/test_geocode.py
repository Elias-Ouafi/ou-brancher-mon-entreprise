from __future__ import annotations

from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from ingestion.config import Settings
from ingestion.geocode import (
    AdresseAmbigueError,
    AdresseIntrouvableError,
    BanClient,
    adresse_normalisee,
    geocode,
)

BAN_URL = "https://ban.test/geocodage"


@pytest.fixture
def ban_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"ban_base_url": BAN_URL})


def feature(**props: Any) -> dict[str, Any]:
    defaults = {
        "label": "12 Rue de la Paix 69003 Lyon",
        "score": 0.96,
        "type": "housenumber",
        "citycode": "69383",
        "city": "Lyon",
        "name": "12 Rue de la Paix",
        "postcode": "69003",
        "context": "69, Rhône, Auvergne-Rhône-Alpes",
    }
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [4.8456, 45.7578]},
                "properties": defaults | props,
            }
        ],
    }


# La BAN écrit « 13 bis », Enedis « 13 B » : les deux doivent donner la même clé
@pytest.mark.parametrize(
    ("ban", "enedis"),
    [
        ("13 bis Rue Jouffroy d'Abbans", "13 B RUE JOUFFROY D ABBANS"),
        ("4 ter Avenue Émile Zola", "4 T Avenue Emile Zola"),
        ("9 Rue Ampère", "9 RUE AMPERE"),
    ],
)
def test_ban_and_enedis_addresses_share_one_key(ban: str, enedis: str) -> None:
    assert adresse_normalisee(ban) == adresse_normalisee(enedis)
    # « Bistrot » commence comme un indice de répétition
    assert adresse_normalisee("12 Bistrot du Port") == "12bistrotduport"


def test_address_resolves_to_its_territory(httpx_mock: HTTPXMock, ban_settings: Settings) -> None:
    httpx_mock.add_response(json=feature())

    territoire = geocode("12 rue de la Paix, Lyon", settings=ban_settings)

    assert territoire.code_insee_commune == "69383"
    assert territoire.commune == "Lyon"
    assert territoire.code_postal == "69003"
    assert territoire.code_departement == "69"
    assert territoire.departement == "Rhône"
    assert territoire.region == "Auvergne-Rhône-Alpes"
    # La clé de jointure avec les jeux ODRÉ, absente de la réponse BAN
    assert territoire.code_insee_region == "84"
    assert (territoire.latitude, territoire.longitude) == (45.7578, 4.8456)
    assert territoire.est_precis
    assert territoire.voie == "12 Rue de la Paix"
    assert httpx_mock.get_requests()[0].url.params["q"] == "12 rue de la Paix, Lyon"


# Outre-mer, département et région portent le même nom ; 2A n'est pas un nombre ; une région
# inconnue reste sans code, plutôt qu'un code inventé
@pytest.mark.parametrize(
    ("context", "departement", "region"),
    [
        ("974, La Réunion", "974", "04"),
        ("2A, Corse-du-Sud, Corse", "2A", "94"),
        ("99, Ailleurs, Région Inconnue", "99", None),
    ],
)
def test_department_and_region_codes(
    httpx_mock: HTTPXMock,
    ban_settings: Settings,
    context: str,
    departement: str,
    region: str | None,
) -> None:
    httpx_mock.add_response(json=feature(context=context))

    territoire = geocode("une adresse", settings=ban_settings)

    assert territoire.code_departement == departement
    assert territoire.code_insee_region == region


def candidats(*features: dict[str, Any]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": [f["features"][0] for f in features]}


# « 1 place de la mairie, Fort-de-France » : la BAN propose Dracy-le-Fort à 0,59
@pytest.mark.parametrize(
    ("adresse", "reponse", "motif"),
    [
        ("zzzz", candidats(), "aucun resultat"),
        ("1 place de la mairie, Fort-de-France", feature(score=0.59), "trop approximatif"),
        ("3 allée des tilleuls 75001", feature(postcode="33000"), "code postal 75001"),
    ],
)
def test_doubtful_address_is_refused(
    httpx_mock: HTTPXMock,
    ban_settings: Settings,
    adresse: str,
    reponse: dict[str, Any],
    motif: str,
) -> None:
    httpx_mock.add_response(json=reponse)

    with pytest.raises(AdresseIntrouvableError, match=motif):
        geocode(adresse, settings=ban_settings)


def test_same_street_in_several_communes_is_ambiguous(
    httpx_mock: HTTPXMock, ban_settings: Settings
) -> None:
    httpx_mock.add_response(
        json=candidats(
            feature(score=0.98, citycode="33063", postcode="33000", label="3 A. 33000 Bordeaux"),
            feature(score=0.975, citycode="02691", postcode="02100", label="3 A. 02100 Quentin"),
            feature(score=0.90, citycode="59512", postcode="59100", label="3 A. 59100 Roubaix"),
        )
    )

    with pytest.raises(AdresseAmbigueError) as erreur:
        geocode("3 allée des tilleuls", settings=ban_settings)

    assert erreur.value.candidats == ["3 A. 33000 Bordeaux", "3 A. 02100 Quentin"]


@pytest.mark.parametrize(
    ("adresse", "reponse", "commune", "precis"),
    [
        # Une rue qui traverse plusieurs arrondissements reste dans une seule commune
        (
            "10 rue Garibaldi, Lyon",
            candidats(
                feature(score=0.762, type="street", citycode="69383"),
                feature(score=0.761, type="street", citycode="69387"),
            ),
            "69383",
            True,
        ),
        (
            "Lyon",
            candidats(
                feature(score=0.964, type="municipality", citycode="69123"),
                feature(score=0.856, type="street", citycode="56002"),
            ),
            "69123",
            False,
        ),
        # Le code postal demandé passe avant le meilleur score
        (
            "3 allée des tilleuls 91380",
            candidats(
                feature(score=0.97, citycode="33063", postcode="33000"),
                feature(score=0.80, citycode="91161", postcode="91380"),
            ),
            "91161",
            True,
        ),
    ],
)
def test_unambiguous_address_is_kept(
    httpx_mock: HTTPXMock,
    ban_settings: Settings,
    adresse: str,
    reponse: dict[str, Any],
    commune: str,
    precis: bool,
) -> None:
    httpx_mock.add_response(json=reponse)

    territoire = geocode(adresse, settings=ban_settings)

    assert (territoire.code_insee_commune, territoire.est_precis) == (commune, precis)


def test_transient_status_is_retried(httpx_mock: HTTPXMock, ban_settings: Settings) -> None:
    httpx_mock.add_response(status_code=503)
    httpx_mock.add_response(json=feature())

    with BanClient(ban_settings) as client:
        territoire = client.geocode("12 rue de la Paix, Lyon")

        assert territoire.code_insee_commune == "69383"
        assert client.calls == 2
