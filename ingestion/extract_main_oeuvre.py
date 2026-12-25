from __future__ import annotations

import csv
import io
import json
import logging
import zipfile
from collections import defaultdict
from typing import Any

import httpx
import openpyxl

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT
from ingestion.main_oeuvre import MainOeuvreError

logger = logging.getLogger(__name__)

# Diplôme le plus élevé des 15 ans ou plus non scolarisés (retraités compris) : CAP-BEP, bac
# (général, technologique ou professionnel, brevet professionnel), supérieur, et le total
DIPLOMES = {
    "300_RP": "nb_cap_bep",
    "350T351_RP": "nb_bac",
    "500T702_RP": "nb_superieur",
    "_T": "nb_15_ans_plus",
}
_COLONNES_DIPLOMES = {"GEO", "GEO_OBJECT", "AGE", "SEX", "EDUC", "TIME_PERIOD", "OBS_VALUE"}
_COLONNES_BMO = {"annee", "Code métier BMO", "Nom métier BMO", "Dept", "met", "xmet"}
_COLONNES_ETUDIANTS = {"com_code", "rentree", "categorie_etablissement", "etudiants"}
# Lycées : BTS et classes préparatoires ; toute autre catégorie est une école
FAMILLES_ETUDIANTS = {
    "Universités": "universites",
    "Autre établissements d'enseignement universitaire": "universites",
    "Écoles normales supérieures": "universites",
    "Lycées": "lycees",
}
# Transport routier de fret, entreposage, manutention, organisation du fret, messagerie
# (l'industrie est la section C, divisions 10 à 33)
APE_LOGISTIQUE = ("4941", "5210", "5224", "5229", "5320")
_PREFIXE_SALARIES = "effectifs_salaries_"
# Secret statistique de l'enquête BMO
SECRET = "*"


def _client(settings: Settings) -> httpx.Client:
    return httpx.Client(
        timeout=max(settings.http_timeout_seconds, 120),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )


def _telecharger(url: str, settings: Settings, client: httpx.Client | None) -> bytes:
    http = client or _client(settings)
    try:
        return _retrying(settings)(lambda: _verifier(http.get(url))).content
    finally:
        if client is None:
            http.close()


# Le fichier mêle toutes les mailles (commune, arrondissement, zone d'emploi…), les deux sexes
# et trois millésimes : on garde les communes entières, tous sexes
def _lire_recensements(contenu: bytes) -> dict[str, dict[str, dict[str, float]]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(contenu))
    except zipfile.BadZipFile as error:
        raise MainOeuvreError("diplomes Insee : archive illisible") from error
    nom = next((n for n in archive.namelist() if n.endswith("_data.csv")), None)
    if nom is None:
        raise MainOeuvreError("diplomes Insee : fichier de donnees absent de l'archive")
    par_annee: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    with archive, archive.open(nom) as brut:
        lecteur = csv.DictReader(io.TextIOWrapper(brut, encoding="utf-8-sig"), delimiter=";")
        if manquantes := _COLONNES_DIPLOMES - set(lecteur.fieldnames or ()):
            raise MainOeuvreError(f"diplomes Insee : colonnes absentes {sorted(manquantes)}")
        for ligne in lecteur:
            colonne = DIPLOMES.get(ligne["EDUC"])
            if colonne is None or (ligne["GEO_OBJECT"], ligne["SEX"]) != ("COM", "_T"):
                continue
            # Valeur vide : comptée dans une autre catégorie (statut K), donc zéro ici
            valeur = float(ligne["OBS_VALUE"] or 0)
            par_annee[ligne["TIME_PERIOD"]][ligne["GEO"]][colonne] = valeur
    if not par_annee:
        raise MainOeuvreError("diplomes Insee : aucune commune lue")
    return par_annee


# Dernier millésime seulement
def lire_diplomes(contenu: bytes) -> list[dict[str, Any]]:
    par_annee = _lire_recensements(contenu)
    millesime = max(par_annee)
    return [
        {"code_commune": commune, "millesime": millesime, **{c: 0.0 for c in DIPLOMES.values()}}
        | valeurs
        for commune, valeurs in par_annee[millesime].items()
    ]


# Tous les millésimes : le modèle d'implantation ne doit voir que ceux d'avant la fenêtre prédite
def lire_population(contenu: bytes) -> list[dict[str, Any]]:
    return [
        {
            "code_commune": commune,
            "millesime": millesime,
            "nb_15_ans_plus": valeurs["nb_15_ans_plus"],
        }
        for millesime, communes in _lire_recensements(contenu).items()
        for commune, valeurs in communes.items()
        if "nb_15_ans_plus" in valeurs
    ]


# Paris, Lyon et Marseille sont publiés par arrondissement, les centres de communes ne le sont pas
def _commune_entiere(code: str) -> str:
    if code.startswith("751"):
        return "75056"
    if code.startswith("6938"):
        return "69123"
    return "13055" if code.startswith("132") else code


# Dernière rentrée seulement ; les codes 99 sont des campus à l'étranger
def lire_etudiants(contenu: bytes) -> list[dict[str, Any]]:
    lecteur = csv.DictReader(io.StringIO(contenu.decode("utf-8-sig")), delimiter=";")
    if manquantes := _COLONNES_ETUDIANTS - set(lecteur.fieldnames or ()):
        raise MainOeuvreError(f"etudiants : colonnes absentes {sorted(manquantes)}")
    lignes = [li for li in lecteur if li["com_code"] and not li["com_code"].startswith("99")]
    if not lignes:
        raise MainOeuvreError("etudiants : aucune commune lue")
    rentree = max(li["rentree"] for li in lignes)
    cumuls: dict[str, dict[str, Any]] = {}
    for ligne in lignes:
        if ligne["rentree"] != rentree:
            continue
        commune = _commune_entiere(ligne["com_code"])
        cumul = cumuls.setdefault(
            commune,
            {"code_commune": commune, "rentree": rentree}
            | {"universites": 0.0, "ecoles": 0.0, "lycees": 0.0},
        )
        famille = FAMILLES_ETUDIANTS.get(ligne["categorie_etablissement"], "ecoles")
        cumul[famille] += float(ligne["etudiants"] or 0)
    return list(cumuls.values())


def lire_salaries(contenu: bytes) -> list[dict[str, Any]]:
    lecteur = csv.DictReader(io.StringIO(contenu.decode("utf-8-sig")), delimiter=";")
    annees = [c for c in lecteur.fieldnames or () if c.startswith(_PREFIXE_SALARIES)]
    if not annees or not {"code_commune", "code_ape"} <= set(lecteur.fieldnames or ()):
        raise MainOeuvreError("salaries Urssaf : colonnes absentes")
    cumuls: dict[tuple[str, str], dict[str, float]] = {}
    for ligne in lecteur:
        ape = ligne["code_ape"]
        if ape.startswith(APE_LOGISTIQUE):
            secteur = "salaries_logistique"
        elif "10" <= ape[:2] <= "33":
            secteur = "salaries_industrie"
        else:
            continue
        commune = _commune_entiere(ligne["code_commune"])
        for colonne in annees:
            if effectif := float(ligne[colonne] or 0):
                cumul = cumuls.setdefault(
                    (commune, colonne.removeprefix(_PREFIXE_SALARIES)),
                    {"salaries_industrie": 0.0, "salaries_logistique": 0.0},
                )
                cumul[secteur] += effectif
    # Un changement de nomenclature d'activités viderait un secteur sans autre signe
    for secteur in ("salaries_industrie", "salaries_logistique"):
        if not any(cumul[secteur] for cumul in cumuls.values()):
            raise MainOeuvreError(f"salaries Urssaf : aucun effectif pour {secteur}")
    return [
        {"code_commune": commune, "annee": annee} | cumul
        for (commune, annee), cumul in cumuls.items()
    ]


def _effectif(valeur: Any) -> float | None:
    return None if valeur in (None, "", SECRET) else float(valeur)


# Projets de recrutement par bassin d'emploi de France Travail, ramenés au département : aucune
# table officielle ne passe du bassin à la commune ou à la zone d'emploi de l'Insee
def lire_recrutements(contenu: bytes) -> list[dict[str, Any]]:
    try:
        classeur = openpyxl.load_workbook(io.BytesIO(contenu), read_only=True)
    except (zipfile.BadZipFile, OSError, KeyError) as error:
        raise MainOeuvreError("BMO : classeur illisible") from error
    feuille = next((f for f in classeur.worksheets if f.title.lower().startswith("bmo")), None)
    if feuille is None:
        raise MainOeuvreError("BMO : feuille de donnees absente")
    lignes = feuille.iter_rows(values_only=True)
    entete = [str(c) for c in next(lignes, ())]
    if manquantes := _COLONNES_BMO - set(entete):
        raise MainOeuvreError(f"BMO : colonnes absentes {sorted(manquantes)}")
    rang = {nom: entete.index(nom) for nom in _COLONNES_BMO}
    cumuls: dict[tuple[str, str], dict[str, Any]] = {}
    for ligne in lignes:
        departement = str(ligne[rang["Dept"]] or "").zfill(2)
        metier = str(ligne[rang["Code métier BMO"]] or "")
        if departement == "00" or not metier:
            continue
        cumul = cumuls.setdefault(
            (departement, metier),
            {
                "code_departement": departement,
                "code_metier": metier,
                "libelle_metier": ligne[rang["Nom métier BMO"]],
                "annee": str(ligne[rang["annee"]]),
                "projets": 0.0,
                "projets_difficiles": 0.0,
                "nb_bassins": 0.0,
                "nb_bassins_secrets": 0.0,
            },
        )
        projets = _effectif(ligne[rang["met"]])
        difficiles = _effectif(ligne[rang["xmet"]])
        cumul["nb_bassins"] += 1
        if projets is None or difficiles is None:
            cumul["nb_bassins_secrets"] += 1
            continue
        cumul["projets"] += projets
        cumul["projets_difficiles"] += difficiles
    classeur.close()
    if not cumuls:
        raise MainOeuvreError("BMO : aucun projet de recrutement lu")
    return list(cumuls.values())


def telecharger_diplomes(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    lignes = lire_diplomes(_telecharger(settings.diplomes_url, settings, client))
    logger.info("diplomes Insee communes=%d", len(lignes))
    return lignes


def telecharger_population(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    lignes = lire_population(_telecharger(settings.diplomes_url, settings, client))
    logger.info("population Insee communes x millesimes=%d", len(lignes))
    return lignes


def telecharger_etudiants(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    requete = httpx.QueryParams(
        select="com_code,rentree,categorie_etablissement,sum(effectifhdccpge) as etudiants",
        group_by="com_code,rentree,categorie_etablissement",
        delimiter=";",
    )
    contenu = _telecharger(f"{settings.etudiants_url}?{requete}", settings, client)
    lignes = lire_etudiants(contenu)
    logger.info("etudiants communes=%d", len(lignes))
    return lignes


# La fiche du jeu donne les années publiées ; le filtre évite un million de lignes hors sujet
def telecharger_salaries(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    fiche = json.loads(_telecharger(settings.salaries_url, settings, client))
    annees = [c["name"] for c in fiche.get("fields", []) if c["name"].startswith(_PREFIXE_SALARIES)]
    logistique = [f'startswith(code_ape,"{ape}")' for ape in APE_LOGISTIQUE]
    requete = httpx.QueryParams(
        select=",".join(["code_commune", "code_ape", *annees]),
        where=" or ".join(['startswith(secteur_na17,"C")', *logistique]),
        delimiter=";",
    )
    contenu = _telecharger(f"{settings.salaries_url}/exports/csv?{requete}", settings, client)
    lignes = lire_salaries(contenu)
    logger.info("salaries Urssaf communes x annees=%d", len(lignes))
    return lignes


def telecharger_recrutements(
    *, settings: Settings | None = None, client: httpx.Client | None = None
) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    lignes = lire_recrutements(_telecharger(settings.bmo_url, settings, client))
    logger.info("BMO departements x metiers=%d", len(lignes))
    return lignes
