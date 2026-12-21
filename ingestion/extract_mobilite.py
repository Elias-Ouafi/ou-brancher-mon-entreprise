from __future__ import annotations

import csv
import io
import logging
import math
from typing import Any

import httpx

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError

logger = logging.getLogger(__name__)

# Recharge rapide : à partir de 150 kW, la borne sert le trafic de passage
PUISSANCE_RAPIDE_KW = 150
# Au-delà d'un mégawatt, la puissance saisie est en watts ou fausse
PUISSANCE_PDC_MAX_KW = 1000


class MobiliteError(ExtractionError):
    pass


def _nombre(valeur: str | None) -> float | None:
    try:
        return float((valeur or "").replace(",", "."))
    except ValueError:
        return None


# Une ligne par emplacement : la source a une ligne par point de charge, avec des identifiants de
# station et de point répétés ou « Non concerné »
def lire_bornes(contenu: bytes) -> list[dict[str, Any]]:
    lecteur = csv.DictReader(io.StringIO(contenu.decode("utf-8-sig")))
    attendues = {"consolidated_latitude", "consolidated_longitude", "puissance_nominale"}
    if not attendues <= set(lecteur.fieldnames or []):
        raise MobiliteError("base IRVE : colonnes attendues absentes")
    emplacements: dict[str, dict[str, Any]] = {}
    for ligne in lecteur:
        latitude = _nombre(ligne["consolidated_latitude"])
        longitude = _nombre(ligne["consolidated_longitude"])
        if latitude is None or longitude is None:
            continue
        identifiant = f"{latitude:.5f},{longitude:.5f}"
        site = emplacements.setdefault(
            identifiant,
            {
                "site_id": identifiant,
                "code_insee_commune": ligne.get("code_insee_commune") or None,
                "latitude": latitude,
                "longitude": longitude,
                "nb_pdc": 0,
                "nb_pdc_rapides": 0,
                "puissance_kw": 0.0,
            },
        )
        site["nb_pdc"] += 1
        puissance = _nombre(ligne["puissance_nominale"])
        if puissance is not None and 0 < puissance <= PUISSANCE_PDC_MAX_KW:
            site["puissance_kw"] += puissance
            site["nb_pdc_rapides"] += puissance >= PUISSANCE_RAPIDE_KW
    if not emplacements:
        raise MobiliteError("base IRVE : aucun point de charge géolocalisé")
    return list(emplacements.values())


# Lambert-93 (IGN, algorithme ALG0004 sur l'ellipsoïde GRS80) vers longitude et latitude
def _wgs84(x: float, y: float) -> tuple[float, float]:
    n, c, xs, ys, e = 0.7256077650532670, 11754255.426, 700000.0, 12655612.050, 0.081819191042816
    rayon = math.hypot(x - xs, y - ys)
    longitude = 3.0 + math.degrees(math.atan((x - xs) / (ys - y)) / n)
    iso = -math.log(rayon / c) / n
    latitude = 2 * math.atan(math.exp(iso)) - math.pi / 2
    for _ in range(8):
        s = e * math.sin(latitude)
        latitude = 2 * math.atan(((1 + s) / (1 - s)) ** (e / 2) * math.exp(iso)) - math.pi / 2
    return longitude, math.degrees(latitude)


# `seulement` ne garde que les sections d'un type de concession (« N » : non concédées)
def lire_trafic(contenu: bytes, *, seulement: str | None = None) -> list[dict[str, Any]]:
    lecteur = csv.DictReader(io.StringIO(contenu.decode("latin-1")), delimiter=";")
    attendues = {"route", "xD", "yD", "xF", "yF", "TMJA", "anneeMesureTrafic", "concessionPrD"}
    if not attendues <= set(lecteur.fieldnames or []):
        raise MobiliteError("trafic national : colonnes attendues absentes")
    sections = {}
    for ligne in lecteur:
        if seulement and ligne["concessionPrD"] != seulement:
            continue
        xd, yd, xf, yf = (_nombre(ligne[c]) for c in ("xD", "yD", "xF", "yF"))
        tmja, annee = _nombre(ligne["TMJA"]), _nombre(ligne["anneeMesureTrafic"])
        if None in (xd, yd, xf, yf, annee) or not tmja:
            continue
        lon_d, lat_d = _wgs84(xd, yd)
        lon_f, lat_f = _wgs84(xf, yf)
        identifiant = f"{ligne['route']}:{xd:.0f},{yd:.0f}:{xf:.0f},{yf:.0f}"
        sections[identifiant] = {
            "troncon_id": identifiant,
            "route": ligne["route"],
            "annee": annee,
            "tmja": tmja,
            "part_poids_lourds_pct": _nombre(ligne.get("ratio_PL")),
            "latitude_debut": lat_d,
            "longitude_debut": lon_d,
            "latitude_fin": lat_f,
            "longitude_fin": lon_f,
        }
    return list(sections.values())


def _telecharger(urls: list[str], settings: Settings, client: httpx.Client | None) -> list[bytes]:
    http = client or httpx.Client(
        timeout=settings.http_timeout_seconds,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )
    try:
        return [
            _retrying(settings)(lambda url=url: _verifier(http.get(url))).content for url in urls
        ]
    finally:
        if client is None:
            http.close()


def telecharger_bornes(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    [contenu] = _telecharger([settings.bornes_url], settings, client)
    bornes = lire_bornes(contenu)
    logger.info("IRVE emplacements=%d", len(bornes))
    return bornes


# Le dernier millésime ne couvre que les autoroutes concédées ; le réseau non concédé vient du
# dernier millésime complet, et chaque section garde son année
def telecharger_trafic(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    recent, complet = _telecharger(
        [settings.trafic_concede_url, settings.trafic_national_url], settings, client
    )
    # Une autoroute peut être concédée sur une partie seulement : le tri se fait par section
    sections = lire_trafic(recent, seulement="C") + lire_trafic(complet, seulement="N")
    if not sections:
        raise MobiliteError("trafic national : aucune section lue")
    logger.info("trafic sections=%d", len(sections))
    return sections
