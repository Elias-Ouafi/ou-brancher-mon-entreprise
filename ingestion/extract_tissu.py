from __future__ import annotations

import csv
import io
import logging
import warnings
import zipfile
from collections import defaultdict
from typing import Any

import httpx
import openpyxl

from ingestion.config import Settings, get_settings
from ingestion.extract_main_oeuvre import _telecharger
from ingestion.extract_odre import ExtractionError

logger = logging.getLogger(__name__)

MESURES = {"UNIT_LOC": "nb_etablissements", "EMPL3112": "nb_salaries"}
# « F » : France avec Mayotte ; le fichier donne aussi la France métropolitaine
MAILLES = {"COM": "commune", "ZE2020": "zone_emploi", "FRANCE": "france"}
CODE_FRANCE = "F"
TOTAL = "_T"
_COLONNES = (
    "GEO",
    "GEO_OBJECT",
    "ACTIVITY",
    "NUMBER_EMPL",
    "FLORES_MEASURE",
    "TIME_PERIOD",
    "OBS_VALUE",
)


class TissuError(ExtractionError):
    pass


def _archive(contenu: bytes, nom: str) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(contenu))
    except zipfile.BadZipFile as error:
        raise TissuError(f"{nom} : archive illisible") from error


# 14 millions de lignes, toutes mailles et tranches d'effectifs mêlées : on garde la commune, la
# zone d'emploi et la France, toutes tailles confondues. Une absence vaut zéro établissement
def lire_tissu(contenu: bytes) -> list[dict[str, Any]]:
    archive = _archive(contenu, "Flores")
    nom = next((n for n in archive.namelist() if n.endswith("_data.csv")), None)
    if nom is None:
        raise TissuError("Flores : fichier de donnees absent de l'archive")
    valeurs: dict[tuple[str, str, str, str], dict[str, float]] = defaultdict(dict)
    regroupees: set[tuple[str, str]] = set()
    with archive, archive.open(nom) as brut:
        lecteur = csv.reader(io.TextIOWrapper(brut, encoding="utf-8-sig"), delimiter=";")
        entete = next(lecteur, [])
        if manquantes := set(_COLONNES) - set(entete):
            raise TissuError(f"Flores : colonnes absentes {sorted(manquantes)}")
        geo, objet, secteur, taille, mesure, annee, valeur = map(entete.index, _COLONNES)
        for ligne in lecteur:
            maille = MAILLES.get(ligne[objet])
            if maille is None or ligne[taille] != TOTAL:
                continue
            if maille == "france" and ligne[geo] != CODE_FRANCE:
                continue
            colonne = MESURES.get(ligne[mesure])
            if colonne is None:
                continue
            if not ligne[valeur]:
                regroupees.add((maille, ligne[geo]))
            elif float(ligne[valeur]):
                cle = (ligne[annee], maille, ligne[geo], ligne[secteur])
                valeurs[cle][colonne] = float(ligne[valeur])
    if not valeurs:
        raise TissuError("Flores : aucune zone lue")
    millesime = max(annee for annee, *_ in valeurs)
    return [
        {
            "maille": maille,
            "code_zone": zone,
            "code_secteur": secteur,
            "millesime": annee,
            **{colonne: mesures.get(colonne, 0.0) for colonne in MESURES.values()},
        }
        for (annee, maille, zone, secteur), mesures in valeurs.items()
        if annee == millesime
        # Secret statistique : un secteur vide est compté dans un autre. Seul le total reste juste
        and (secteur == TOTAL or (maille, zone) not in regroupees)
    ]


# Le classeur de l'Insee a des couleurs de style invalides, qu'openpyxl refuse
def _sans_styles(classeur: bytes) -> io.BytesIO:
    sortie = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(classeur)) as source,
        zipfile.ZipFile(sortie, "w") as cible,
    ):
        for nom in source.namelist():
            vide = (
                b'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>'
            )
            cible.writestr(nom, vide if nom == "xl/styles.xml" else source.read(nom))
    return sortie


def lire_zones_emploi(contenu: bytes) -> list[dict[str, Any]]:
    with _archive(contenu, "zones d'emploi") as archive:
        nom = next((n for n in archive.namelist() if n.endswith(".xlsx")), None)
        if nom is None:
            raise TissuError("zones d'emploi : classeur absent de l'archive")
        brut = archive.read(nom)
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Workbook contains no")
            classeur = openpyxl.load_workbook(_sans_styles(brut), read_only=True)
        feuille = classeur["Composition_communale"]
    except (zipfile.BadZipFile, OSError, KeyError, ValueError) as error:
        raise TissuError("zones d'emploi : classeur illisible") from error
    # Dimension annoncée fausse (« A1 ») : sans cela, une seule cellule est lue
    feuille.reset_dimensions()
    lignes = feuille.iter_rows(values_only=True)
    entete = next((ligne for ligne in lignes if ligne and ligne[0] == "CODGEO"), None)
    if entete is None or not {"ZE2020", "LIBZE2020"} <= set(entete):
        raise TissuError("zones d'emploi : colonnes absentes")
    code, libelle = entete.index("ZE2020"), entete.index("LIBZE2020")
    communes = [
        {
            "code_commune": str(ligne[0]),
            "code_zone_emploi": str(ligne[code]),
            "libelle_zone_emploi": ligne[libelle],
        }
        for ligne in lignes
        if ligne and ligne[0]
    ]
    classeur.close()
    if not communes:
        raise TissuError("zones d'emploi : aucune commune lue")
    return communes


def telecharger_tissu(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    lignes = lire_tissu(_telecharger(settings.flores_url, settings, client))
    logger.info("Flores zones x secteurs=%d", len(lignes))
    return lignes


def telecharger_zones_emploi(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    lignes = lire_zones_emploi(_telecharger(settings.zones_emploi_url, settings, client))
    logger.info("zones d'emploi communes=%d", len(lignes))
    return lignes
