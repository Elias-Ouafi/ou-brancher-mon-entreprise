from __future__ import annotations

import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import duckdb
import httpx

from ingestion.config import Settings
from ingestion.extract_odre import USER_AGENT
from ingestion.extract_sismique import contient
from ingestion.geocode import GeocodingError

# Demi-côté, en degrés, de la fenêtre demandée autour du point : le service néerlandais refuse un
# rectangle sans surface
MARGE_DEGRES = 0.0001


# Le même conseil irlandais s'écrit « Dún Laoghaire Rathdown », « DUN LAOGHAIRE-RATHDOWN » ou
# « City & County » selon la source
def nom_conseil(nom: str) -> str:
    sans_accent = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    return " ".join(sans_accent.upper().replace("&", "AND").replace("-", " ").split())


@dataclass(frozen=True, slots=True)
class Rattachement:
    code_region: str | None
    code_commune: str
    commune: str
    # Italie seulement : la clé des prix des locaux
    code_cadastral: str | None = None
    # Territoire des diplômés quand ce n'est pas la commune : canton suisse, ou arrondissement
    # allemand pour une commune que le recensement ne détaille pas
    code_repli: str | None = None
    repli: str | None = None


def _lire(url: str, params: dict[str, Any], settings: Settings) -> Any:
    try:
        with httpx.Client(
            timeout=settings.http_timeout_seconds, headers={"User-Agent": USER_AGENT}
        ) as http:
            response = http.get(url, params=params)
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise GeocodingError(f"commune de l'adresse non obtenue : {error}") from error


# Les contours européens (GISCO) interdisent l'usage commercial : chaque pays a son service national
def _entites(url: str, latitude: float, longitude: float, settings: Settings) -> list[Any]:
    fenetre = (
        longitude - MARGE_DEGRES,
        latitude - MARGE_DEGRES,
        longitude + MARGE_DEGRES,
        latitude + MARGE_DEGRES,
    )
    params = {"f": "json", "limit": 100, "bbox": ",".join(f"{v:.6f}" for v in fenetre)}
    reponse = _lire(url, params, settings)
    try:
        # Près d'une limite, la fenêtre touche plusieurs territoires : un seul contient le point
        return [
            entite["properties"]
            for entite in reponse["features"]
            if contient(_polygones(entite["geometry"]), longitude, latitude)
        ]
    except (KeyError, TypeError) as error:
        raise GeocodingError(f"commune de l'adresse non obtenue : {error!r}") from error


def _polygones(geometrie: dict[str, Any]) -> list[Any]:
    coordonnees = geometrie["coordinates"]
    return [coordonnees] if geometrie["type"] == "Polygon" else coordonnees


# Seule la commune porte le code de la région, île par île aux Baléares et aux Canaries
def _espagne(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    for e in _entites(settings.ign_es_url, lieu.latitude, lieu.longitude, settings):
        if e.get("codnut3"):
            return Rattachement(e["codnut3"], e["nationalcode"][-5:], e["nameunit"])
    return None


# Le service rend le découpage de chaque année : la région prend le dernier, la commune celui des
# diplômés
def _pays_bas(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    def decoupages(couche: str) -> dict[int, Any]:
        url = f"{settings.pdok_cbs_url}/{couche}_gegeneraliseerd/items"
        entites = _entites(url, lieu.latitude, lieu.longitude, settings)
        return {e["jaarcode"]: e for e in entites}

    communes, regions = decoupages("gemeente"), decoupages("coropgebied")
    if not communes:
        return None
    annee = connection.execute(
        "select any_value(annee) from gold.fct_diplomes_commune_ue where pays = 'NL'"
    ).fetchone()[0]
    commune = communes.get(annee) or communes[max(communes)]
    region = connection.execute(
        "select code_2024 from gold.regions_pays_bas where code_corop = $corop",
        {"corop": regions[max(regions)]["statcode"] if regions else ""},
    ).fetchone()
    return Rattachement(region and region[0], commune["statcode"], commune["statnaam"])


# La commune selon OpenStreetMap, qui porte ses codes officiels
def _commune_osm(lieu: Any, langue: str, settings: Settings) -> dict[str, Any]:
    # Règle de Nominatim : une requête par seconde, et `localiser` vient d'en faire une
    time.sleep(settings.nominatim_pause_seconds)
    return _lire(
        settings.nominatim_inverse_url,
        {
            "lat": lieu.latitude,
            "lon": lieu.longitude,
            "format": "jsonv2",
            "zoom": 10,
            "extratags": 1,
            "accept-language": langue,
        },
        settings,
    )


# Les trois premiers chiffres du code Istat disent la province d'avant 2026, celle des régions
# d'Eurostat
def _italie(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    reponse = _commune_osm(lieu, "it", settings)
    codes = reponse.get("extratags") or {}
    if (istat := codes.get("ref:ISTAT")) is None:
        return None
    region = connection.execute(
        "select code_nuts3 from gold.regions_italie where code_province = $province",
        {"province": istat[:3]},
    ).fetchone()
    return Rattachement(region and region[0], istat, reponse["name"], codes.get("ref:catasto"))


def _region_ue(
    connection: duckdb.DuckDBPyConnection, pays: str, code: str
) -> tuple[str | None, str | None]:
    return connection.execute(
        "select any_value(code_nuts3), any_value(commune) from gold.regions_communes_ue"
        " where pays = $pays and code_commune = $code",
        {"pays": pays, "code": code},
    ).fetchone()


def _allemagne(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    reponse = _commune_osm(lieu, "de", settings)
    code = (reponse.get("extratags") or {}).get("de:amtlicher_gemeindeschluessel")
    if code is None:
        return None
    region, _ = _region_ue(connection, "DE", code[:5])
    return Rattachement(
        region, code, reponse["name"],
        code_repli=code[:5], repli="l'arrondissement (Kreis) de la commune",
    )  # fmt: skip


def _autriche(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    reponse = _commune_osm(lieu, "de", settings)
    code = (reponse.get("extratags") or {}).get("ref:at:gkz")
    if code is None:
        return None
    return Rattachement(_region_ue(connection, "AT", code)[0], code, reponse["name"])


# Le code est celui de la paroisse : ses quatre premiers chiffres disent la commune
def _portugal(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    reponse = _commune_osm(lieu, "pt", settings)
    code = (reponse.get("extratags") or {}).get("ref:ine") or ""
    region, commune = _region_ue(connection, "PT", code[:4])
    return Rattachement(region, code[:4], commune) if commune else None


# Premiers chiffres du code NIS, le Brabant étant partagé entre trois régions
def _region_belge(code: str) -> str:
    if code.startswith("21"):
        return "BE1"
    return "BE3" if code.startswith(("25", "5", "6", "8", "9")) else "BE2"


# Le code NIS manque à bien des communes d'OpenStreetMap : le nom néerlandais le retrouve
def _belgique(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    adresse = _commune_osm(lieu, "nl", settings).get("address") or {}
    noms = [adresse[c] for c in ("city", "town", "municipality", "village") if c in adresse]
    row = connection.execute(
        "select code_commune, commune from gold.communes_belgique"
        " where list_contains($noms, commune) order by list_position($noms, commune) limit 1",
        {"noms": noms},
    ).fetchone()
    return Rattachement(_region_belge(row[0]), *row) if row else None


def _luxembourg(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    reponse = _commune_osm(lieu, "fr", settings)
    code = (reponse.get("extratags") or {}).get("ref:lau2")
    return Rattachement("LU000", code, reponse["name"]) if code else None


def _suisse(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    reponse = _commune_osm(lieu, "fr", settings)
    adresse = reponse.get("address") or {}
    commune = (reponse.get("extratags") or {}).get("swisstopo:BFS_NUMMER")
    canton = str(adresse.get("ISO3166-2-lvl4", "")).removeprefix("CH-")
    if commune is None or not canton:
        return None
    return Rattachement(
        canton, commune, reponse["name"],
        code_repli=canton, repli=f"le canton ({adresse.get('state', canton)})",
    )  # fmt: skip


def _conseil(url: str, champs: str, lieu: Any, settings: Settings) -> dict[str, Any] | None:
    reponse = _lire(
        url,
        {
            "geometry": f"{lieu.longitude:.6f},{lieu.latitude:.6f}",
            "geometryType": "esriGeometryPoint",
            "inSR": 4326,
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": champs,
            "returnGeometry": "false",
            "f": "json",
        },
        settings,
    )
    # Une erreur du service arrive avec un statut 200
    if "features" not in reponse:
        raise GeocodingError("commune de l'adresse non obtenue : réponse sans territoire")
    return reponse["features"][0]["attributes"] if reponse["features"] else None


def _irlande(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    conseil = _conseil(settings.conseils_irlande_url, "ENG_NAME_VALUE", lieu, settings)
    if conseil is None:
        return None
    nom = conseil["ENG_NAME_VALUE"]
    code = nom_conseil(nom)
    return Rattachement(_region_ue(connection, "IE", code)[0], code, nom.title())


# Le district porte à la fois la survie, les diplômés et les valeurs locatives
def _royaume_uni(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    district = _conseil(settings.districts_ons_url, "LAD25CD,LAD25NM", lieu, settings)
    if district is None:
        return None
    return Rattachement(district["LAD25CD"], district["LAD25CD"], district["LAD25NM"])


RATTACHEMENTS: dict[
    str, Callable[[Any, duckdb.DuckDBPyConnection, Settings], Rattachement | None]
] = {
    "AT": _autriche,
    "BE": _belgique,
    "CH": _suisse,
    "DE": _allemagne,
    "ES": _espagne,
    "GB": _royaume_uni,
    "IE": _irlande,
    "IT": _italie,
    "LU": _luxembourg,
    "NL": _pays_bas,
    "PT": _portugal,
}
