from __future__ import annotations

import csv
import io
import json
import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError

logger = logging.getLogger(__name__)

# Ni nom, ni SIREN, ni adresse du demandeur : la source les publie, le projet n'en a pas besoin
_COLONNES_PERMIS = {
    "TYPE_DAU": "type_autorisation",
    "NUM_DAU": "numero",
    "ETAT_DAU": "etat",
    "COMM": "code_commune",
    "DATE_REELLE_AUTORISATION": "date_autorisation",
    "DATE_REELLE_DOC": "date_ouverture_chantier",
    "DATE_REELLE_DAACT": "date_achevement",
    "SURF_IND_CREEE": "surface_industrie_m2",
    "SURF_ENT_CREEE": "surface_entrepot_m2",
}
_SURFACES = ("SURF_IND_CREEE", "SURF_ENT_CREEE")

_COLONNES_SURFACES = {"ANNEE", "COMM", "SDP_AUT", "SDP_COM"}
_DESTINATIONS = "Autres activites - industrie,Autres activites - entrepot"
_FORMAT_CSV = {
    "withColumnName": "true",
    "withColumnDescription": "false",
    "withColumnUnit": "false",
}

_COLONNES_MOUVEMENTS = {
    "MOD": "type_mouvement",
    "DATE_EFF": "date_effet",
    "TYPECOM_AV": "type_avant",
    "COM_AV": "code_avant",
    "TYPECOM_AP": "type_apres",
    "COM_AP": "code_apres",
}
# Fusions (31 à 34) et changements de code (41, 50) : le rétablissement d'une commune (21) ferait
# pointer la commune fusionnée vers celle qui l'a quittée
_MOUVEMENTS_RETENUS = {"31", "32", "33", "34", "41", "50"}


class SitadelError(ExtractionError):
    pass


def _nombre(valeur: str) -> float:
    return float(valeur.replace(",", ".")) if valeur.strip() else 0.0


def _lignes(contenu: bytes, colonnes: set[str], separateur: str, source: str) -> csv.DictReader:
    lecteur = csv.DictReader(io.StringIO(contenu.decode("utf-8-sig")), delimiter=separateur)
    if manquantes := colonnes - set(lecteur.fieldnames or ()):
        raise SitadelError(f"{source} : colonnes absentes {sorted(manquantes)}")
    return lecteur


def _telecharger(
    settings: Settings,
    client: httpx.Client | None,
    url: str,
    params: dict[str, str] | None = None,
) -> bytes:
    http = client or httpx.Client(
        timeout=max(settings.http_timeout_seconds, 120),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )
    try:
        return _retrying(settings)(lambda: _verifier(http.get(url, params=params))).content
    finally:
        if client is None:
            http.close()


# Quelques jours par mois, le SDES annonce un millésime sans le servir encore (erreur 400) : la
# fiche du fichier nomme alors le précédent, toujours public
def _telecharger_sitadel(
    settings: Settings, client: httpx.Client | None, url: str, params: dict[str, str]
) -> bytes:
    params = _FORMAT_CSV | params
    try:
        return _telecharger(settings, client, url, params)
    except httpx.HTTPStatusError as error:
        if error.response.status_code != 400:
            raise
        fiche = json.loads(_telecharger(settings, client, url.removesuffix("/csv")))
        lien = urlsplit(fiche.get("next_millesime_href") or "")
        precedent = parse_qs(lien.query).get("datafileMillesime")
        if precedent is None:
            raise
        logger.warning("Sitadel : millesime courant non publie, repli sur %s", precedent[0])
        return _telecharger(settings, client, url, params | {"millesime": precedent[0]})


# L'API ne sait pas dire « industrie ou entrepôt » : une requête par surface, et un permis qui
# crée les deux n'est gardé qu'une fois
def telecharger_permis(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    permis: dict[tuple[str, str], dict[str, Any]] = {}
    for surface in _SURFACES:
        contenu = _telecharger_sitadel(
            settings,
            client,
            settings.sitadel_locaux_url,
            {"columns": ",".join(_COLONNES_PERMIS), surface: "gt:0"},
        )
        for ligne in _lignes(contenu, set(_COLONNES_PERMIS), ";", "Sitadel"):
            permis[(ligne["TYPE_DAU"], ligne["NUM_DAU"])] = {
                nom: _nombre(ligne[colonne]) if colonne in _SURFACES else ligne[colonne] or None
                for colonne, nom in _COLONNES_PERMIS.items()
            }
    if not permis:
        raise SitadelError("Sitadel : aucun permis d'activité lu")
    logger.info("permis d'industrie et d'entrepot=%d", len(permis))
    return list(permis.values())


# « SDP_AUT » ne compte que les projets autorisés mais pas commencés, à la date du permis ;
# « SDP_COM » les chantiers, à la date d'ouverture. Seule leur somme approche les permis délivrés
def telecharger_surfaces(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    contenu = _telecharger_sitadel(
        settings,
        client,
        settings.sitadel_surfaces_url,
        {
            "columns": "ANNEE,COMM,DESTINATION,SDP_AUT,SDP_COM",
            "DESTINATION": f"in:{_DESTINATIONS}",
        },
    )
    surfaces: dict[tuple[str, str], list[float]] = {}
    for ligne in _lignes(contenu, _COLONNES_SURFACES, ";", "surfaces Sitadel"):
        # Une surface manquante est un chantier pas encore déclaré, dans l'année la plus récente
        non_commencee, commencee = _nombre(ligne["SDP_AUT"] or ""), _nombre(ligne["SDP_COM"] or "")
        if non_commencee or commencee:
            cumul = surfaces.setdefault((ligne["COMM"], ligne["ANNEE"]), [0.0, 0.0])
            cumul[0] += non_commencee
            cumul[1] += commencee
    if not surfaces:
        raise SitadelError("surfaces Sitadel : aucune commune lue")
    logger.info("surfaces d'activite communes x annees=%d", len(surfaces))
    return [
        {
            "code_commune": commune,
            "annee": annee,
            "surface_non_commencee_m2": non_commencee,
            "surface_commencee_m2": commencee,
        }
        for (commune, annee), (non_commencee, commencee) in surfaces.items()
    ]


# Sitadel garde le code de la commune au jour du permis : les mouvements de l'Insee mènent
# au code en vigueur
def telecharger_mouvements(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    contenu = _telecharger(settings, client, settings.mouvements_communes_url)
    mouvements = [
        {nom: ligne[colonne] for colonne, nom in _COLONNES_MOUVEMENTS.items()}
        for ligne in _lignes(contenu, set(_COLONNES_MOUVEMENTS), ",", "mouvements de communes")
        if ligne["MOD"] in _MOUVEMENTS_RETENUS
        and ligne["TYPECOM_AP"] == "COM"
        and ligne["COM_AV"] != ligne["COM_AP"]
    ]
    if not mouvements:
        raise SitadelError("mouvements de communes : aucune fusion lue")
    logger.info("mouvements de communes=%d", len(mouvements))
    return mouvements
