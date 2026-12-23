from __future__ import annotations

import csv
import io
import logging
from typing import Any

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


# L'API ne sait pas dire « industrie ou entrepôt » : une requête par surface, et un permis qui
# crée les deux n'est gardé qu'une fois
def telecharger_permis(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    permis: dict[tuple[str, str], dict[str, Any]] = {}
    for surface in _SURFACES:
        contenu = _telecharger(
            settings,
            client,
            settings.sitadel_locaux_url,
            {
                "withColumnName": "true",
                "withColumnDescription": "false",
                "withColumnUnit": "false",
                "columns": ",".join(_COLONNES_PERMIS),
                surface: "gt:0",
            },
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
