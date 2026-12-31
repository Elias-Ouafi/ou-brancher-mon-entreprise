from __future__ import annotations

import time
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


@dataclass(frozen=True, slots=True)
class Rattachement:
    code_region: str | None
    code_commune: str
    commune: str
    # Italie seulement : la clé des prix des locaux
    code_cadastral: str | None = None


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


# OpenStreetMap porte les codes de la commune. Les trois premiers chiffres du code Istat disent la
# province d'avant 2026, celle des régions d'Eurostat
def _italie(
    lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings
) -> Rattachement | None:
    # Règle de Nominatim : une requête par seconde, et `localiser` vient d'en faire une
    time.sleep(settings.nominatim_pause_seconds)
    reponse = _lire(
        settings.nominatim_inverse_url,
        {
            "lat": lieu.latitude,
            "lon": lieu.longitude,
            "format": "jsonv2",
            "zoom": 10,
            "extratags": 1,
            "accept-language": "it",
        },
        settings,
    )
    codes = reponse.get("extratags") or {}
    if (istat := codes.get("ref:ISTAT")) is None:
        return None
    region = connection.execute(
        "select code_nuts3 from gold.regions_italie where code_province = $province",
        {"province": istat[:3]},
    ).fetchone()
    return Rattachement(region and region[0], istat, reponse["name"], codes.get("ref:catasto"))


RATTACHEMENTS: dict[
    str, Callable[[Any, duckdb.DuckDBPyConnection, Settings], Rattachement | None]
] = {"ES": _espagne, "IT": _italie, "NL": _pays_bas}
