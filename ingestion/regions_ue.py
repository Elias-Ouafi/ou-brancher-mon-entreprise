from __future__ import annotations

from collections.abc import Callable
from typing import Any

import duckdb
import httpx

from ingestion.config import Settings
from ingestion.extract_odre import USER_AGENT
from ingestion.extract_sismique import contient
from ingestion.geocode import GeocodingError, normalise

# Demi-côté, en degrés, de la fenêtre demandée autour du point : le service néerlandais refuse un
# rectangle sans surface
MARGE_DEGRES = 0.0001


# Les contours européens (GISCO) interdisent l'usage commercial : chaque pays a son service national
def _entites(url: str, latitude: float, longitude: float, settings: Settings) -> list[Any]:
    fenetre = (
        longitude - MARGE_DEGRES,
        latitude - MARGE_DEGRES,
        longitude + MARGE_DEGRES,
        latitude + MARGE_DEGRES,
    )
    try:
        with httpx.Client(
            timeout=settings.http_timeout_seconds, headers={"User-Agent": USER_AGENT}
        ) as http:
            response = http.get(
                url,
                params={"f": "json", "limit": 100, "bbox": ",".join(f"{v:.6f}" for v in fenetre)},
            )
            response.raise_for_status()
        # Près d'une limite, la fenêtre touche plusieurs territoires : un seul contient le point
        return [
            entite["properties"]
            for entite in response.json()["features"]
            if contient(_polygones(entite["geometry"]), longitude, latitude)
        ]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise GeocodingError(f"région de l'adresse non obtenue : {error}") from error


def _polygones(geometrie: dict[str, Any]) -> list[Any]:
    coordonnees = geometrie["coordinates"]
    return [coordonnees] if geometrie["type"] == "Polygon" else coordonnees


# Seule la commune porte le code de la région, île par île aux Baléares et aux Canaries
def _espagne(lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings) -> str | None:
    entites = _entites(settings.ign_es_url, lieu.latitude, lieu.longitude, settings)
    return next((e["codnut3"] for e in entites if e.get("codnut3")), None)


# Le service rend le découpage de chaque année : le dernier fait foi
def _pays_bas(lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings) -> str | None:
    entites = _entites(settings.pdok_corop_url, lieu.latitude, lieu.longitude, settings)
    if not entites:
        return None
    corop = max(entites, key=lambda e: e["jaarcode"])["statcode"]
    row = connection.execute(
        "select code_2024 from gold.regions_pays_bas where code_corop = $corop", {"corop": corop}
    ).fetchone()
    return row and row[0]


# Une région est une province, sauf en Sardaigne : ses provinces ont été redécoupées depuis, et
# trois d'entre elles demandent la commune
def _italie(lieu: Any, connection: duckdb.DuckDBPyConnection, settings: Settings) -> str | None:
    lignes = connection.execute(
        "select commune, code_nuts3 from gold.regions_italie where code_iso = $code",
        {"code": lieu.code_province},
    ).fetchall()
    if len(lignes) == 1:
        return lignes[0][1]
    regions = {normalise(commune): code for commune, code in lignes}
    # Nom sarde et nom italien ensemble : « Quartu Sant'Aleni/Quartu Sant'Elena »
    noms = (normalise(nom) for noms in lieu.communes for nom in noms.split("/"))
    return next((regions[nom] for nom in noms if nom in regions), None)


REGION_PAR_PAYS: dict[str, Callable[[Any, duckdb.DuckDBPyConnection, Settings], str | None]] = {
    "ES": _espagne,
    "IT": _italie,
    "NL": _pays_bas,
}
