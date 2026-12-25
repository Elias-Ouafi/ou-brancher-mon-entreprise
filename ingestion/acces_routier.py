from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

import httpx

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError, RetryableStatusError

logger = logging.getLogger(__name__)

COUCHE_TRONCONS = "BDTOPO_V3:troncon_de_route"
RAYON_AUTOROUTE_KM = 10
KM_PAR_DEGRE = 111.32
TAILLE_MAX = 5000
# L'entrée la plus rapide n'est pas toujours celle du tronçon le plus proche : on en vise plusieurs
NB_TRONCONS_VISES = 3
ECART_TRONCONS_KM = 0.7


class AccesRoutierError(ExtractionError):
    pass


@dataclass(frozen=True, slots=True)
class Acces:
    # `autoroute` (trajet jusqu'à l'entrée sur l'autoroute), `port`, `aeroport` ou `rail`
    type_acces: str
    nom: str
    # Pour l'autoroute, celle du tronçon le plus proche, qui n'est pas toujours le lieu d'entrée
    distance_vol_km: float
    # Itinéraire voiture ; `None` si le calcul n'a pas abouti
    distance_route_km: float | None
    duree_min: float | None
    # Où le trajet s'engage sur l'autoroute, pour la carte ; les pôles ont déjà leur position
    latitude: float | None = None
    longitude: float | None = None


@dataclass(frozen=True, slots=True)
class Troncon:
    nom: str
    distance_km: float
    # Sommet au milieu du tronçon : ses extrémités touchent les bretelles
    milieu: tuple[float, float]


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return (
        2
        * 6371
        * math.asin(
            math.sqrt(
                math.sin(math.radians(lat2 - lat1) / 2) ** 2
                + math.cos(math.radians(lat1))
                * math.cos(math.radians(lat2))
                * math.sin(math.radians(lon2 - lon1) / 2) ** 2
            )
        )
    )


def lire_troncons(payload: dict[str, Any], *, latitude: float, longitude: float) -> list[Troncon]:
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise AccesRoutierError("reponse WFS de la BD TOPO inattendue")
    troncons = []
    for feature in payload.get("features") or []:
        geometrie = feature.get("geometry") or {}
        if geometrie.get("type") == "MultiLineString":
            lignes = geometrie["coordinates"]
        elif geometrie.get("type") == "LineString":
            lignes = [geometrie["coordinates"]]
        else:
            continue
        nom = (feature.get("properties") or {}).get("cpx_numero") or "autoroute"
        for ligne in lignes:
            if not ligne:
                continue
            distance = min(_distance_km(latitude, longitude, y, x) for x, y, *_ in ligne)
            x, y, *_ = ligne[len(ligne) // 2]
            troncons.append(Troncon(nom, distance, (y, x)))
    return sorted(troncons, key=lambda t: t.distance_km)


def _espaces(troncons: list[Troncon]) -> list[Troncon]:
    retenus: list[Troncon] = []
    for t in troncons:
        if all(_distance_km(*t.milieu, *r.milieu) >= ECART_TRONCONS_KM for r in retenus):
            retenus.append(t)
        if len(retenus) == NB_TRONCONS_VISES:
            break
    return retenus


def chercher_troncons(
    http: httpx.Client, reglages: Settings, *, latitude: float, longitude: float
) -> list[Troncon]:
    demi_lat = RAYON_AUTOROUTE_KM / KM_PAR_DEGRE
    demi_lon = demi_lat / math.cos(math.radians(latitude))
    boite = (
        f"{longitude - demi_lon},{latitude - demi_lat},{longitude + demi_lon},{latitude + demi_lat}"
    )
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": COUCHE_TRONCONS,
        "outputFormat": "application/json",
        "count": TAILLE_MAX,
        "propertyName": "cpx_numero,geometrie",
        "cql_filter": (
            "nature='Type autoroutier' AND cpx_classement_administratif LIKE 'Autoroute%'"
            f" AND BBOX(geometrie,{boite},'EPSG:4326')"
        ),
    }
    try:
        reponse = _retrying(reglages)(
            lambda: _verifier(http.get(reglages.geoplateforme_wfs_url, params=params))
        )
        troncons = lire_troncons(reponse.json(), latitude=latitude, longitude=longitude)
    except (httpx.HTTPError, RetryableStatusError, ValueError) as error:
        raise AccesRoutierError(f"WFS BD TOPO : {type(error).__name__} {error}") from error
    return [t for t in troncons if t.distance_km <= RAYON_AUTOROUTE_KM]


# En voiture : pas de profil poids lourd à la Géoplateforme
def _calculer(
    http: httpx.Client,
    reglages: Settings,
    origine: tuple[float, float],
    destination: tuple[float, float],
    **options: str,
) -> dict[str, Any] | None:
    params = {
        "resource": reglages.itineraire_ressource,
        "start": f"{origine[1]},{origine[0]}",
        "end": f"{destination[1]},{destination[0]}",
        "profile": "car",
        "optimization": "fastest",
        "getSteps": "false",
        "distanceUnit": "kilometer",
        "timeUnit": "minute",
        **options,
    }
    try:
        reponse = _retrying(reglages)(
            lambda: _verifier(http.get(reglages.itineraire_url, params=params))
        )
        return reponse.json()
    except (httpx.HTTPError, RetryableStatusError, ValueError) as error:
        logger.warning("itineraire non calcule : %s", error)
        return None


# (kilomètres, minutes), ou `None` si le calcul n'aboutit pas
def itineraire(
    http: httpx.Client,
    reglages: Settings,
    origine: tuple[float, float],
    destination: tuple[float, float],
) -> tuple[float, float] | None:
    corps = _calculer(http, reglages, origine, destination)
    try:
        return None if corps is None else (float(corps["distance"]), float(corps["duration"]))
    except (KeyError, TypeError, ValueError) as error:
        logger.warning("itineraire illisible : %s", error)
        return None


# La BD TOPO ne recense pas tous les échangeurs : on lit, dans le trajet vers un point de
# l'autoroute, où il s'engage sur le premier tronçon autoroutier.
# (nom, kilomètres, minutes, position en (lat, lon) ou `None` si le tracé manque)
def lire_entree(
    corps: dict[str, Any],
) -> tuple[str, float, float, tuple[float, float] | None] | None:
    km = minutes = 0.0
    try:
        for portion in corps["portions"]:
            for etape in portion["steps"]:
                route = etape["attributes"]
                classement = route.get("cpx_classement_administratif") or ""
                if route.get("nature") == "Type autoroutier" and classement.startswith("Autoroute"):
                    trace = (etape.get("geometry") or {}).get("coordinates")
                    position = (trace[0][1], trace[0][0]) if trace else None
                    return route.get("cpx_numero") or "autoroute", km, minutes, position
                km += float(etape["distance"])
                minutes += float(etape["duration"])
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        logger.warning("etapes de l'itineraire illisibles : %s", error)
    return None


def acces_autoroute(
    http: httpx.Client, reglages: Settings, *, latitude: float, longitude: float
) -> Acces | None:
    troncons = chercher_troncons(http, reglages, latitude=latitude, longitude=longitude)
    if not troncons:
        return None
    entrees = []
    for troncon in _espaces(troncons):
        corps = _calculer(
            http,
            reglages,
            (latitude, longitude),
            troncon.milieu,
            getSteps="true",
            waysAttributes="nature|cpx_numero|cpx_classement_administratif",
        )
        if corps is not None and (entree := lire_entree(corps)) is not None:
            entrees.append(entree)
    proche = troncons[0]
    if not entrees:
        return Acces("autoroute", proche.nom, proche.distance_km, None, None)
    nom, km, minutes, position = min(entrees, key=lambda e: e[2])
    return Acces("autoroute", nom, proche.distance_km, km, minutes, *(position or (None, None)))


def lire_acces(
    *,
    latitude: float,
    longitude: float,
    poles: list[tuple[str, str, float, float]],
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> list[Acces]:
    reglages = settings or get_settings()
    proprietaire = client is None
    http = client or httpx.Client(
        timeout=reglages.http_timeout_seconds,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )
    acces = []
    try:
        if autoroute := acces_autoroute(http, reglages, latitude=latitude, longitude=longitude):
            acces.append(autoroute)
        for type_acces, nom, lat, lon in poles:
            trajet = itineraire(http, reglages, (latitude, longitude), (lat, lon))
            acces.append(
                Acces(
                    type_acces=type_acces,
                    nom=nom,
                    distance_vol_km=_distance_km(latitude, longitude, lat, lon),
                    distance_route_km=None if trajet is None else trajet[0],
                    duree_min=None if trajet is None else trajet[1],
                    latitude=lat,
                    longitude=lon,
                )
            )
    finally:
        if proprietaire:
            http.close()
    return acces
