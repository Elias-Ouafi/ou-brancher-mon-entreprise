from __future__ import annotations

import csv
import io
import logging
import time
import zipfile
from typing import Any

import httpx

from ingestion import manifeste
from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError

logger = logging.getLogger(__name__)

# Locaux professionnels seulement : la source cote aussi logements et garages
TYPES_LOCAUX = {"5", "6", "7", "8", "9", "10", "17", "18"}
QUOTATIONS, TERRITOIRE_NATIONAL = 1, 1
DISPONIBLE = 2
ATTENTES_MAX = 60
COMMUNES_ATTENDUES = 7_000


class OmiError(ExtractionError):
    pass


# Selon l'appel, la réponse est nue ou rangée sous `result`
def _resultat(reponse: httpx.Response) -> Any:
    contenu = reponse.json()
    return contenu["result"] if isinstance(contenu, dict) else contenu


def _nombre(texte: str) -> float | None:
    return float(texte.replace(",", ".")) if texte.strip() else None


def lire_quotations(contenu: bytes, semestre: str) -> list[dict[str, Any]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(contenu))
    except zipfile.BadZipFile as error:
        raise OmiError("quotations OMI : archive illisible") from error
    nom = next((n for n in archive.namelist() if n.endswith("_VALORI.csv")), None)
    if nom is None:
        raise OmiError("quotations OMI : fichier des valeurs absent")
    texte = io.StringIO(archive.read(nom).decode("latin-1"))
    # Une ligne de titre précède l'en-tête
    next(texte, None)
    return [
        {
            "code_cadastral": ligne["Comune_amm"],
            "section": ligne["Sez"].strip(),
            "zone": ligne["Zona"],
            "code_type": ligne["Cod_Tip"],
            "etat": ligne["Stato"],
            "semestre": semestre,
            "commune": ligne["Comune_descrizione"],
            "libelle_type": ligne["Descr_Tipologia"],
            "etat_dominant": ligne["Stato_prev"].strip(),
            "surface_loyer": ligne["Sup_NL_loc"].strip(),
            "vente_min_eur_m2": _nombre(ligne["Compr_min"]),
            "vente_max_eur_m2": _nombre(ligne["Compr_max"]),
            "loyer_min_eur_m2_mois": _nombre(ligne["Loc_min"]),
            "loyer_max_eur_m2_mois": _nombre(ligne["Loc_max"]),
        }
        for ligne in csv.DictReader(texte, delimiter=";")
        if ligne["Cod_Tip"] in TYPES_LOCAUX
    ]


# Le site prépare le fichier à la demande, en trois minutes environ : une demande rend un jeton,
# qui sert à suivre la préparation puis à télécharger, une seule fois. Les contours des zones, à
# l'échelle du pays, font échouer le serveur : ils ne sont pas demandés
def telecharger_quotations(*, settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    base = settings.omi_url
    with httpx.Client(
        timeout=settings.http_timeout_seconds * 5, headers={"User-Agent": USER_AGENT}
    ) as http:

        def lire(chemin: str, **params: Any) -> httpx.Response:
            return _retrying(settings)(
                lambda: _verifier(http.get(f"{base}/{chemin}", params=params))
            )

        try:
            periodes = lire("periodi", tipoFornitura=QUOTATIONS, areaTipo=TERRITOIRE_NATIONAL)
            periode = max(_resultat(periodes), key=lambda p: p["key"])
            demande = {
                "tipoFornitura": QUOTATIONS,
                "periodo": str(periode["key"]),
                "areaTipo": TERRITOIRE_NATIONAL,
                "labelArea": "TERRITORIO NAZIONALE",
                "perimetriZona": False,
                "sistema": "ADE",
            }
            jeton = _resultat(
                _verifier(http.post(f"{base}/richieste", json={"request": demande, "token": ""}))
            )
            for _ in range(ATTENTES_MAX):
                time.sleep(settings.omi_pause_seconds)
                suivi = _resultat(lire("richieste", codiceFiscale=jeton))
                if suivi and suivi[0]["statoDettRich"] == DISPONIBLE:
                    break
            else:
                raise OmiError("quotations OMI : fichier toujours en préparation")
            # Demande et suivis portent le jeton : seul le fichier entre au manifeste
            manifeste.prendre()
            contenu = _verifier(http.get(f"{base}/rf/{suivi[0]['progrRich']}")).content
        except (KeyError, TypeError, ValueError) as error:
            raise OmiError(f"quotations OMI : réponse inattendue {error!r}") from error
    annee, rang = str(periode["key"])[:4], str(periode["key"])[4:]
    lignes = lire_quotations(contenu, f"{annee}-S{rang}")
    if (communes := len({ligne["code_cadastral"] for ligne in lignes})) < COMMUNES_ATTENDUES:
        raise OmiError(f"quotations OMI incomplètes : {communes} communes")
    logger.info("quotations omi lignes=%d communes=%d", len(lignes), communes)
    return lignes
