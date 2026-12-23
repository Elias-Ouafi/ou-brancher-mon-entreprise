from __future__ import annotations

import csv
import io
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError

logger = logging.getLogger(__name__)

JEU_ENTREPRISES = "consommation-annuelle-entreprise-par-adresse"
# Champs demandés à l'API, dans cet ordre : l'en-tête CSV donne des libellés, pas ces noms
CHAMPS = (
    "annee",
    "code_commune",
    "tri_des_adresses",
    "code_iris",
    "adresse",
    "nombre_de_sites",
    "consommation_annuelle_totale_de_ladresse_mwh",
    "code_grand_secteur",
    "code_secteur_naf2",
)
# Plus grande page servie par data-fair
TAILLE_PAGE = 10_000

JEU_CONTINUITE = "indicateur-continuite-dalimentation"
# Une colonne par année publiée (« aaa2024 ») : une de plus à chaque publication
_COLONNE_ANNEE = re.compile(r"^aaa(\d{4})$")


class EnedisError(ExtractionError):
    pass


def _client(settings: Settings) -> httpx.Client:
    return httpx.Client(
        base_url=settings.enedis_base_url,
        timeout=max(settings.http_timeout_seconds, 120),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )


# data-fair donne l'adresse de la page suivante dans l'en-tête Link
def _toutes_les_pages(
    http: httpx.Client,
    url: str | None,
    params: dict[str, Any] | None,
    lire: Callable[[bytes], list[dict[str, Any]]],
    settings: Settings,
) -> tuple[list[dict[str, Any]], int]:
    lignes: list[dict[str, Any]] = []
    pages = 0
    while url:
        reponse = _retrying(settings)(
            lambda url=url, params=params: _verifier(http.get(url, params=params))
        )
        page = lire(reponse.content)
        lignes += page
        pages += 1
        suivante = reponse.links.get("next", {}).get("url")
        url, params = (suivante, None) if page and suivante else (None, None)
    return lignes, pages


def derniere_annee(http: httpx.Client, settings: Settings) -> str:
    reponse = _retrying(settings)(
        lambda: _verifier(http.get(f"{JEU_ENTREPRISES}/values_agg", params={"field": "annee"}))
    )
    annees = [agg["value"] for agg in reponse.json().get("aggs", [])]
    if not annees:
        raise EnedisError("consommation des entreprises Enedis : aucune année publiée")
    return max(annees)


# Une page CSV, lue par position puisque l'ordre des colonnes suit `select`
def lire_page(contenu: bytes) -> list[dict[str, Any]]:
    lecteur = csv.reader(io.StringIO(contenu.decode("utf-8-sig")))
    entete = next(lecteur, None)
    if entete is None:
        return []
    if len(entete) != len(CHAMPS):
        raise EnedisError(f"consommation des entreprises Enedis : {len(entete)} colonnes reçues")
    return [dict(zip(CHAMPS, (v or None for v in ligne), strict=True)) for ligne in lecteur]


def telecharger_conso_entreprises(
    *,
    annee: str | None = None,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    http = client or _client(settings)
    try:
        annee = annee or derniere_annee(http, settings)
        url = f"{JEU_ENTREPRISES}/lines"
        params = {
            "format": "csv",
            "size": TAILLE_PAGE,
            "qs": f"annee:{annee}",
            "sort": "_i",
            "select": ",".join(CHAMPS),
        }
        lignes, pages = _toutes_les_pages(http, url, params, lire_page, settings)
    finally:
        if client is None:
            http.close()
    logger.info("enedis entreprises annee=%s lignes=%d pages=%d", annee, len(lignes), pages)
    return lignes


# Colonnes des années publiées, lues dans le schéma du jeu plutôt que figées dans le code
def colonnes_annees(schema: list[dict[str, Any]]) -> list[str]:
    colonnes = sorted(c["key"] for c in schema if _COLONNE_ANNEE.match(str(c.get("key"))))
    if not colonnes:
        raise EnedisError("continuite d'alimentation Enedis : aucune colonne d'annee")
    return colonnes


# Part des clients mal alimentés par département, une ligne par année (cellules vides écartées)
def lire_continuite(contenu: bytes, colonnes: list[str]) -> list[dict[str, Any]]:
    lecteur = csv.reader(io.StringIO(contenu.decode("utf-8-sig")))
    entete = next(lecteur, None)
    if entete is None or len(entete) != len(colonnes) + 1:
        raise EnedisError("continuite d'alimentation Enedis : en-tete inattendu")
    lignes = []
    for departement, *valeurs in lecteur:
        for colonne, valeur in zip(colonnes, valeurs, strict=True):
            if valeur.strip():
                lignes.append(
                    {
                        "code_departement": departement.strip(),
                        "annee": _COLONNE_ANNEE.match(colonne).group(1),  # type: ignore[union-attr]
                        "part_mal_alimentes_pct": float(valeur),
                    }
                )
    return lignes


def telecharger_continuite(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    http = client or _client(settings)
    try:
        schema = _retrying(settings)(lambda: _verifier(http.get(JEU_CONTINUITE))).json()["schema"]
        colonnes = colonnes_annees(schema)
        params = {
            "format": "csv",
            "size": 1_000,
            "sort": "_i",
            "select": ",".join(["ndeg_departement", *colonnes]),
        }
        reponse = _retrying(settings)(
            lambda: _verifier(http.get(f"{JEU_CONTINUITE}/lines", params=params))
        )
    finally:
        if client is None:
            http.close()
    lignes = lire_continuite(reponse.content, colonnes)
    logger.info("enedis continuite lignes=%d annees=%d", len(lignes), len(colonnes))
    return lignes


JEU_PROFILS = "conso-sup36-region"
CHAMPS_PROFILS = (
    "horodate",
    "code_region",
    "profil",
    "secteur_activite",
    "nb_points_soutirage",
    "courbe_moyenne_ndeg1_ndeg2_wh",
    "indice_representativite_courbe_ndeg1_ndeg2",
)
# Total des points de plus de 250 kVA (ceux d'un projet de 1 MW et plus), industrie et tertiaire
FILTRE_PROFILS = (
    'plage_de_puissance_souscrite:"P7: Total > 250 kVA"'
    ' AND secteur_activite:("S2: Industrie" OR "S3: Tertiaire")'
)
MOIS_PROFILS = 12


def _nombre(valeur: str | None) -> float | None:
    return float(valeur) if valeur else None


# « S2: Industrie » -> S2 ; « ENT1 (+ ENT2) » -> ENT1
def lire_page_profils(contenu: bytes) -> list[dict[str, Any]]:
    lecteur = csv.reader(io.StringIO(contenu.decode("utf-8-sig")))
    entete = next(lecteur, None)
    if entete is None:
        return []
    if len(entete) != len(CHAMPS_PROFILS):
        raise EnedisError(f"profils de charge Enedis : {len(entete)} colonnes reçues")
    lignes = []
    for horodate, region, profil, secteur, points, courbe, indice in lecteur:
        if not horodate:
            continue
        lignes.append(
            {
                "date_heure": datetime.fromisoformat(horodate).astimezone(UTC).isoformat(),
                "code_region": region,
                "profil": profil.split(" ")[0],
                "secteur": secteur.split(":")[0],
                "nb_points_soutirage": _nombre(points),
                "courbe_moyenne_wh": _nombre(courbe),
                "indice_representativite": indice or None,
            }
        )
    return lignes


def telecharger_profils_charge(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    http = client or _client(settings)
    try:
        derniere = _retrying(settings)(
            lambda: _verifier(
                http.get(
                    f"{JEU_PROFILS}/lines",
                    params={"size": 1, "sort": "-horodate", "select": "horodate"},
                )
            )
        ).json()["results"]
        if not derniere:
            raise EnedisError("profils de charge Enedis : aucune courbe publiée")
        fin = datetime.fromisoformat(derniere[0]["horodate"]).date()
        debut = fin - timedelta(days=round(MOIS_PROFILS * 30.4375))
        url = f"{JEU_PROFILS}/lines"
        params = {
            "format": "csv",
            "size": TAILLE_PAGE,
            "qs": f"{FILTRE_PROFILS} AND horodate:[{debut} TO {fin}]",
            "sort": "_i",
            "select": ",".join(CHAMPS_PROFILS),
        }
        lignes, pages = _toutes_les_pages(http, url, params, lire_page_profils, settings)
    finally:
        if client is None:
            http.close()
    logger.info(
        "enedis profils de charge du %s au %s lignes=%d pages=%d", debut, fin, len(lignes), pages
    )
    return lignes


JEU_SECTEURS = "consommation-electrique-par-secteur-dactivite-commune"
CHAMPS_SECTEURS = (
    "annee",
    "code_commune",
    "code_grand_secteur",
    "code_secteur_naf2",
    "nb_sites",
    "conso_totale_mwh",
)
# Entreprises seulement : le petit professionnel change de définition en 2018. Les lignes à zéro
# remplissent les combinaisons vides jusqu'en 2017 et n'existent plus ensuite
FILTRE_SECTEURS = (
    "code_categorie_consommation:ENT AND code_grand_secteur:(INDUSTRIE OR TERTIAIRE)"
    " AND conso_totale_mwh:>0"
)
# Le détail NAF ne commence qu'en 2018
NAF_ABSENT = "00"


def lire_page_secteurs(contenu: bytes) -> list[dict[str, Any]]:
    lecteur = csv.reader(io.StringIO(contenu.decode("utf-8-sig")))
    entete = next(lecteur, None)
    if entete is None:
        return []
    if len(entete) != len(CHAMPS_SECTEURS):
        raise EnedisError(f"consommation par secteur Enedis : {len(entete)} colonnes reçues")
    return [
        dict(zip(CHAMPS_SECTEURS, ligne, strict=True))
        | {"code_secteur_naf2": ligne[3] or NAF_ABSENT}
        for ligne in lecteur
    ]


def telecharger_conso_secteurs(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    http = client or _client(settings)
    params = {
        "format": "csv",
        "size": TAILLE_PAGE,
        "qs": FILTRE_SECTEURS,
        "sort": "_i",
        "select": ",".join(CHAMPS_SECTEURS),
    }
    try:
        lignes, pages = _toutes_les_pages(
            http, f"{JEU_SECTEURS}/lines", params, lire_page_secteurs, settings
        )
    finally:
        if client is None:
            http.close()
    if not lignes:
        raise EnedisError("consommation par secteur Enedis : aucune ligne publiée")
    logger.info("enedis secteurs lignes=%d pages=%d", len(lignes), pages)
    return lignes
