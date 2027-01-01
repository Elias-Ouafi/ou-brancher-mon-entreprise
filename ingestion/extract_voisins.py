from __future__ import annotations

import csv
import io
import logging
import re
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from statistics import median
from typing import Any
from xml.etree import ElementTree

import httpx
from openpyxl import load_workbook

from ingestion.config import Settings, get_settings
from ingestion.datasets import (
    DIPLOMES_COMMUNE_UE,
    PRIX_HORS_UE,
    PUISSANCE_POSTES_UE,
    REPERES_UE,
    SURVIE_NATIONALE,
    VALEURS_LOCATIVES,
    DatasetSpec,
)
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError
from ingestion.regions_ue import nom_conseil

logger = logging.getLogger(__name__)

Lignes = list[dict[str, Any]]


class VoisinError(ExtractionError):
    pass


def _diplomes(
    pays: str, code: str, annee: str, population: str, diplomes: float, habitants: float
) -> dict[str, Any]:
    return {
        "pays": pays,
        "code_commune": code,
        "annee": annee,
        "population_reference": population,
        "nb_diplomes": diplomes,
        "nb_habitants": habitants,
    }


def _feuille(contenu: bytes, nom: str) -> Iterator[tuple[Any, ...]]:
    classeur = load_workbook(io.BytesIO(contenu), read_only=True, data_only=True)
    if nom not in classeur.sheetnames:
        raise VoisinError(f"feuille {nom!r} absente du classeur")
    return classeur[nom].iter_rows(values_only=True)


# CSO, recensement de 2022. Du « higher certificate » au doctorat ; l'« advanced certificate » est
# un niveau d'apprentissage, sous le supérieur
SUPERIEUR_IRLANDE = {"HC", "OD", "HD", "PD", "D"}


def lire_diplomes_irlande(contenu: bytes) -> Lignes:
    niveaux: dict[str, dict[str, float]] = defaultdict(dict)
    annee = ""
    for ligne in csv.DictReader(io.StringIO(contenu.decode("utf-8-sig"))):
        if ligne["Sex"] == "Both Sexes":
            nom = ligne["Administrative Counties 2019"]
            code = "IE" if nom == "Ireland" else nom_conseil(nom)
            annee = ligne["Census Year"]
            niveaux[code][ligne["C03753V04502"]] = float(ligne["VALUE"])
    return [
        _diplomes(
            "IE", code, annee, "habitants de 15 ans et plus",
            sum(n[niveau] for niveau in SUPERIEUR_IRLANDE), n["T"],
        )
        for code, n in niveaux.items()
    ]  # fmt: skip


# INE, recensement de 2021 : une part seulement, rangée pour 100 habitants
def lire_diplomes_portugal(reponse: Any) -> Lignes:
    try:
        ((annee, valeurs),) = reponse[0]["Dados"].items()
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise VoisinError(f"diplômés PT : réponse inattendue {error!r}") from error
    return [
        _diplomes(
            "PT",
            v["geocod"],
            annee,
            "habitants, aux âges retenus par l'INE",
            float(v["valor"]),
            100,
        )
        for v in valeurs
        # Quatre chiffres : la commune ; six : la paroisse
        if v["dim_3"] == "T" and (v["geocod"] == "PT" or len(v["geocod"]) == 4)
    ]


VIENNE = "90001"


# Statistik Austria publie des parts : les effectifs en sont déduits. Vienne y est découpée en
# arrondissements, alors que la région et OpenStreetMap ne connaissent que la ville
def lire_diplomes_autriche(contenu: bytes) -> Lignes:
    def nombre(texte: str) -> float:
        return float(texte.replace(",", "."))

    lignes = list(csv.DictReader(io.StringIO(contenu.decode("utf-8-sig")), delimiter=";"))
    annee = max((ligne["JAHR"] for ligne in lignes), default="")
    totaux: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for ligne in lignes:
        if ligne["JAHR"] != annee:
            continue
        adultes = nombre(ligne["BEV_ABSOLUT"]) * (1 - nombre(ligne["BEV_UNTER15"]) / 100)
        diplomes = adultes * nombre(ligne["EDU_15_TER"]) / 100
        for code in (VIENNE if ligne["GCD"].startswith("9") else ligne["GCD"], "AT"):
            totaux[code][0] += diplomes
            totaux[code][1] += adultes
    return [
        _diplomes("AT", code, annee, "habitants de 15 ans et plus", diplomes, adultes)
        for code, (diplomes, adultes) in totaux.items()
    ]


FEUILLE_ZENSUS = "CSV-Hoechster_berufl_Abschluss"
NIVEAU_ZENSUS = "BERUFABS_AUSF_STP"


# Zensus 2022. « / » cache une valeur trop incertaine : les diplômés du supérieur (bachelor,
# master, Diplom, doctorat) se lisent alors par différence, ou pas du tout. Le détail ne couvre que
# les communes de 10 000 habitants et plus : les arrondissements servent aux autres
def lire_diplomes_allemagne(contenu: bytes) -> Lignes:
    lignes = _feuille(contenu, FEUILLE_ZENSUS)
    entete = next(lignes)
    resultat = []
    for valeurs in lignes:
        ligne = dict(zip(entete, valeurs, strict=True))

        def niveau(suffixe: str, ligne: dict[str, Any] = ligne) -> float | None:
            brut = str(ligne[f"{NIVEAU_ZENSUS}{suffixe}"])
            return float(brut) if brut.replace(".", "", 1).isdigit() else None

        cle = str(ligne["_RS"])
        match ligne["Regionalebene"]:
            case "Bund":
                code = "DE"
            case "Stadtkreis/kreisfreie Stadt/Landkreis":
                code = cle
            # La clé régionale intercale le groupement de communes : la clé officielle le saute
            case "Gemeinde":
                code = cle[:5] + cle[9:]
            case _:
                continue
        superieurs = [niveau(s) for s in ("__14", "__15", "__16", "__17")]
        autres = [niveau(s) for s in ("__11", "__12", "__13")]
        diplomes = None
        if None not in superieurs:
            diplomes = sum(superieurs)
        elif None not in autres and (ensemble := niveau("__1")) is not None:
            diplomes = ensemble - sum(autres)
        if diplomes is not None and (population := niveau("")):
            resultat.append(
                _diplomes("DE", code, "2022", "habitants de 15 ans et plus", diplomes, population)
            )
    return resultat


FEUILLE_STATBEL = re.compile(r"CENSUS_T01_(\d{4})_")


# Statbel, du cycle court au doctorat ; trois lignes par lieu, le code sur la première seulement
def lire_diplomes_belgique(contenu: bytes) -> Lignes:
    classeur = load_workbook(io.BytesIO(contenu), read_only=True)
    feuilles = [nom for nom in classeur.sheetnames if FEUILLE_STATBEL.match(nom)]
    if not feuilles:
        raise VoisinError("diplômés BE : aucune feuille de recensement")
    nom = max(feuilles)
    annee = FEUILLE_STATBEL.match(nom)[1]
    resultat, code = [], ""
    for ligne in classeur[nom].iter_rows(values_only=True):
        if re.fullmatch(r"\d{5}", str(ligne[0])):
            code = ligne[0]
        if code and ligne[2] == "Totaal":
            *_, moins_de_15_ans, total = ligne
            resultat.append(
                _diplomes(
                    "BE", "BE" if code == "01000" else code, annee, "habitants de 15 ans et plus",
                    sum(ligne[8:12]), total - moins_de_15_ans,
                )
            )  # fmt: skip
    return resultat


# Codes de 2025 de Barnsley et de Sheffield, que l'enquête sur l'emploi donne encore à l'ancien code
CODES_RECENTS_ONS = {"E08000016": "E08000038", "E08000019": "E08000039"}
PAYS_ONS = "K02000001"


def _code_ons(code: str) -> str:
    code = code.strip()
    return "UK" if code == PAYS_ONS else CODES_RECENTS_ONS.get(code, code)


# Enquête sur l'emploi (ONS, Nomis) : niveau 4 et plus, sur échantillon. Les derniers trimestres
# paraissent vides avant d'être remplis : la dernière période où le pays est chiffré
def lire_diplomes_royaume_uni(contenu: bytes) -> Lignes:
    valeurs: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
    rang: dict[str, int] = {}
    for ligne in csv.DictReader(io.StringIO(contenu.decode("utf-8-sig"))):
        if ligne["OBS_VALUE"]:
            periode = ligne["DATE_NAME"]
            rang[periode] = int(ligne["DATE_CODE"].replace("-", ""))
            cle = (periode, _code_ons(ligne["GEOGRAPHY_CODE"]))
            valeurs[cle][ligne["MEASURES_NAME"]] = float(ligne["OBS_VALUE"])
    chiffrees = [periode for periode, code in valeurs if code == "UK"]
    if not chiffrees:
        raise VoisinError("diplômés UK : aucun total du pays")
    derniere = max(chiffrees, key=rang.__getitem__)
    return [
        _diplomes(
            "UK", code, derniere[-4:], "habitants de 16 à 64 ans", v["Numerator"], v["Denominator"]
        )
        for (periode, code), v in valeurs.items()
        if periode == derniere and {"Numerator", "Denominator"} <= v.keys()
    ]


IRLANDE_DU_NORD = "N92000002"


# NISRA, recensement de 2021 : l'enquête britannique ne couvre pas l'Irlande du Nord, et les âges
# diffèrent. La région se compare donc à elle-même
def lire_diplomes_irlande_du_nord(contenu: bytes) -> Lignes:
    totaux: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for ligne in csv.DictReader(io.StringIO(contenu.decode("utf-8-sig"))):
        if ligne["Census Year"] == "2021":
            habitants = float(ligne["VALUE"])
            superieur = ligne["Highest level of qualification"].startswith("Level 4")
            for code in (ligne["LGD2014"], IRLANDE_DU_NORD):
                totaux[code][0] += habitants * superieur
                totaux[code][1] += habitants
    return [
        _diplomes("UK", code, "2021", "habitants de 16 ans et plus", diplomes, habitants)
        for code, (diplomes, habitants) in totaux.items()
    ]


# Sigle du canton : son nom dans le tableau des diplômés, puis dans celui de la survie (OFS)
CANTONS = {
    "ZH": ("Zürich", "Zurich"), "BE": ("Bern", "Berne"), "LU": ("Luzern", "Lucerne"),
    "UR": ("Uri", "Uri"), "SZ": ("Schwyz", "Schwytz"), "OW": ("Obwalden", "Obwald"),
    "NW": ("Nidwalden", "Nidwald"), "GL": ("Glarus", "Glaris"), "ZG": ("Zug", "Zoug"),
    "FR": ("Fribourg", "Fribourg"), "SO": ("Solothurn", "Soleure"),
    "BS": ("Basel-Stadt", "Bâle-Ville"), "BL": ("Basel-Landschaft", "Bâle-Campagne"),
    "SH": ("Schaffhausen", "Schaffhouse"), "AR": ("Appenzell Ausserrhoden", "Appenzell Rh.-Ext."),
    "AI": ("Appenzell Innerrhoden", "Appenzell Rh.-Int."), "SG": ("St. Gallen", "Saint-Gall"),
    "GR": ("Graubünden", "Grisons"), "AG": ("Aargau", "Argovie"), "TG": ("Thurgau", "Thurgovie"),
    "TI": ("Ticino", "Tessin"), "VD": ("Vaud", "Vaud"), "VS": ("Valais", "Valais"),
    "NE": ("Neuchâtel", "Neuchâtel"), "GE": ("Genève", "Genève"), "JU": ("Jura", "Jura"),
}  # fmt: skip


def lire_diplomes_suisse(contenu: bytes) -> Lignes:
    codes = {nom: sigle for sigle, (nom, _) in CANTONS.items()}
    resultat, annee = [], ""
    for _, premier, canton, total, *reste in _feuille(contenu, "Canton"):
        if not annee and (trouve := re.search(r"en (\d{4})$", str(premier))):
            annee = trouve[1]
        code = "CH" if premier == "Total" else codes.get(str(canton).split(" / ")[0])
        if code and isinstance(total, int | float):
            # Chaque effectif est suivi de sa marge : formation professionnelle supérieure, puis
            # hautes écoles
            resultat.append(
                _diplomes(
                    "CH", code, annee, "habitants de 25 ans et plus", reste[7] + reste[9], total
                )
            )
    return resultat


def _survie(
    pays: str, region: str, libelle: str, creation: int, **mesures: float | None
) -> dict[str, Any]:
    return {
        "pays": pays,
        "region": region,
        "annee_creation": str(creation),
        "annee_constat": str(creation + 3),
        "libelle_region": libelle,
        "nb_creations": mesures.get("creations"),
        "part_active": mesures["part"],
    }


DISTRICT_ONS = re.compile(r"E0[6-9]|W06|S12|N09")


# Districts fondus en 2023, que la démographie des entreprises publie encore un par un
DISTRICTS_FONDUS = {
    "Cumberland": ("E06000063", ("E07000026", "E07000028", "E07000029")),
    "Westmorland and Furness": ("E06000064", ("E07000027", "E07000030", "E07000031")),
    "North Yorkshire": ("E06000065", tuple(f"E07000{n}" for n in range(163, 170))),
    "Somerset": ("E06000066", ("E07000187", "E07000188", "E07000189", "E07000246")),
}


# ONS, démographie des entreprises : une feuille par génération, la dernière à porter trois ans
def lire_survie_royaume_uni(contenu: bytes) -> Lignes:
    classeur = load_workbook(io.BytesIO(contenu), read_only=True)
    for nom in sorted((n for n in classeur.sheetnames if n.startswith("Table 5.1")), reverse=True):
        lignes = list(classeur[nom].iter_rows(values_only=True))
        titres = (re.fullmatch(r"(\d{4}) Births", str(c)) for ligne in lignes for c in ligne)
        generation = next(filter(None, titres), None)
        retenues = [
            ligne
            for ligne in lignes
            if (code := str(ligne[0]).strip()) == PAYS_ONS or DISTRICT_ONS.match(code)
        ]
        if generation and any(
            str(ligne[0]).strip() == PAYS_ONS and isinstance(ligne[7], int | float)
            for ligne in retenues
        ):
            effectifs = {
                _code_ons(ligne[0]): (ligne[1].strip(), ligne[2], ligne[7])
                for ligne in retenues
                if isinstance(ligne[7], int | float) and ligne[2]
            }
            for nom_district, (code, anciens) in DISTRICTS_FONDUS.items():
                if all(ancien in effectifs for ancien in anciens):
                    _, creations, actives = zip(*map(effectifs.pop, anciens), strict=True)
                    effectifs[code] = (nom_district, sum(creations), sum(actives))
            return [
                _survie(
                    "UK", code, libelle, int(generation[1]),
                    creations=creations, part=actives / creations,
                )
                for code, (libelle, creations, actives) in effectifs.items()
            ]  # fmt: skip
    raise VoisinError("survie UK : aucune génération suivie trois ans")


# OFS : des taux sans effectifs, une feuille par génération
def lire_survie_suisse(contenu: bytes) -> Lignes:
    codes = {nom: sigle for sigle, (_, nom) in CANTONS.items()} | {"Total": "CH"}
    classeur = load_workbook(io.BytesIO(contenu), read_only=True)
    for nom in sorted(classeur.sheetnames, reverse=True):
        lignes = [
            (codes[libelle], libelle, ligne[3])
            for ligne in classeur[nom].iter_rows(values_only=True)
            # « Berne1) » : appel de note
            if (libelle := re.sub(r"\d\)$", "", str(ligne[0]))) in codes
            and isinstance(ligne[3], int | float)
        ]
        if lignes:
            return [
                _survie("CH", code, libelle, int(nom[-4:]), part=taux / 100)
                for code, libelle, taux in lignes
            ]
    raise VoisinError("survie CH : aucune génération suivie trois ans")


def _prix(pays: str, periode: str, tranche: str, prix: float, taux: float) -> dict[str, Any]:
    return {
        "pays": pays,
        "periode": periode,
        "tranche": tranche,
        "prix_monnaie_kwh": prix,
        "monnaie_par_eur": taux,
    }


PREMIERE_ANNEE_PRIX = 2025
FEUILLE_PRIX_BRITANNIQUES = "3.4.2 (incl CCL)"
# Mêmes bornes de consommation que les tranches d'Eurostat
BANDES_BRITANNIQUES = {
    "Very Small": "MWH_LT20",
    "Small": "MWH20-499",
    "Small/Medium": "MWH500-1999",
    "Medium": "MWH2000-19999",
    "Large": "MWH20000-69999",
    "Very Large": "MWH70000-149999",
    "Extra Large": "MWH_GE150000",
}


# Taxe climatique comprise, hors TVA : le périmètre « hors TVA et taxes récupérables » d'Eurostat
def lire_prix_royaume_uni(contenu: bytes, taux: dict[str, float]) -> Lignes:
    colonnes: dict[int, str] = {}
    resultat = []
    for ligne in _feuille(contenu, FEUILLE_PRIX_BRITANNIQUES):
        if ligne[0] == "Year":
            for rang, titre in enumerate(ligne):
                trouve = re.match(r"Electricity: (.+?) \(Pence", str(titre))
                if trouve and trouve[1] in BANDES_BRITANNIQUES:
                    colonnes[rang] = BANDES_BRITANNIQUES[trouve[1]]
        elif isinstance(ligne[0], int) and ligne[0] >= PREMIERE_ANNEE_PRIX:
            periode = f"{ligne[0]}-T{str(ligne[1])[0]}"
            if periode in taux:
                resultat += [
                    _prix("UK", periode, tranche, ligne[rang] / 100, taux[periode])
                    for rang, tranche in colonnes.items()
                    if isinstance(ligne[rang], int | float)
                ]
    return resultat


# Profil de l'ElCom le plus proche de chaque tranche : 8, 150, 1 500 et 7 500 MWh par an. Au-delà,
# aucun tarif publié
PROFILS_ELCOM = {
    "C1": "MWH_LT20",
    "C3": "MWH20-499",
    "C6": "MWH500-1999",
    "C7": "MWH2000-19999",
}


# Tarif de chaque gestionnaire dans chaque commune : la médiane fait le prix du pays
def lire_prix_suisse(reponse: Any, taux: dict[str, float]) -> Lignes:
    prix: dict[tuple[str, str], list[float]] = defaultdict(list)
    for b in reponse["results"]["bindings"]:
        profil = b["profil"]["value"].rsplit("/", 1)[-1]
        prix[b["annee"]["value"], profil].append(float(b["total"]["value"]))
    if not prix:
        raise VoisinError("prix CH : aucun tarif")
    # Le tarif vaut un an : change moyen des quatre derniers trimestres connus
    change = [taux[t] for t in sorted(taux)[-4:]]
    return [
        _prix("CH", annee, PROFILS_ELCOM[profil], median(valeurs) / 100, sum(change) / len(change))
        for (annee, profil), valeurs in prix.items()
    ]


def _loyer(
    pays: str, zone: str, type_local: str, date_valeur: str, valeur: float, nombre: int | None
) -> dict[str, Any]:
    return {
        "pays": pays,
        "code_zone": zone,
        "type_local": type_local,
        "date_valeur": date_valeur,
        "nb_locaux": nombre,
        "valeur_m2_an": valeur,
    }


TABLES_VOA = {"FS2_2": "commerces", "FS3_2": "bureaux", "FS4_2": "locaux industriels"}
# Liste fiscale de 2023, seule publiée par commune : loyers estimés à cette date
DATE_LISTE_VOA = "2021-04-01"
ANGLETERRE_ET_GALLES = "K04000001"


def lire_loyers_royaume_uni(contenu: bytes) -> Lignes:
    resultat = []
    with zipfile.ZipFile(io.BytesIO(contenu)) as archive:
        for table, type_local in TABLES_VOA.items():
            nom = next((n for n in archive.namelist() if n.endswith(f"table_{table}.csv")), None)
            if nom is None:
                raise VoisinError(f"loyers UK : table {table} absente")
            for ligne in csv.DictReader(io.StringIO(archive.read(nom).decode("utf-8-sig"))):
                code = ligne["ons_area_codes"]
                valeur = ligne[max(c for c in ligne if c and c.isdigit())].replace(",", "")
                if valeur.isdigit() and (code == ANGLETERRE_ET_GALLES or DISTRICT_ONS.match(code)):
                    zone = "UK" if code == ANGLETERRE_ET_GALLES else _code_ons(code)
                    resultat.append(
                        _loyer("UK", zone, type_local, DATE_LISTE_VOA, float(valeur), None)
                    )
    return resultat


# Catégorie demandée à Tailte Éireann : le type affiché et l'usage principal d'un étage
CATEGORIES_IRLANDE = {
    "OFFICE": ("bureaux", "OFFICE"),
    "RETAIL (SHOPS)": ("commerces", "SHOP"),
    "INDUSTRIAL USES": ("locaux industriels", "WAREHOUSE"),
}


# Médiane des surfaces de l'usage principal : réserves, parkings et cours la tireraient vers le bas.
# Une seule date d'évaluation par conseil, la dernière
def resumer_loyers_irlande(
    locaux: list[dict[str, Any]], conseil: str, type_local: str, usage: str
) -> Lignes:
    par_date: dict[str, list[float]] = defaultdict(list)
    for local in locaux:
        date = "-".join(reversed((local["ValuationDate"] or "").split("/")))
        par_date[date] += [
            etage["NavPerM2"]
            for etage in local["ValuationReport"] or []
            if str(etage["FloorUse"]).startswith(usage) and (etage["NavPerM2"] or 0) > 0
        ]
    effectifs = Counter({date: len(v) for date, v in par_date.items() if date and v})
    if not effectifs:
        return []
    date = max(effectifs)
    return [_loyer("IE", conseil, type_local, date, median(par_date[date]), effectifs[date])]


def _repere(
    pays: str,
    critere: str,
    code: str,
    zone: str,
    periode: str,
    valeur: float,
    observations: float | None = None,
) -> dict[str, Any]:
    return {
        "pays": pays,
        "critere": critere,
        "code_zone": code,
        "zone": zone,
        "periode": periode,
        "valeur": valeur,
        "nb_observations": observations,
    }  # fmt: skip


def _nombre_europeen(texte: str) -> float | None:
    brut = texte.strip().replace(".", "").replace(",", ".")
    return float(brut) if brut.replace(".", "", 1).isdigit() else None


# Ministère espagnol du logement : terrain urbain par province, « n.s. » quand trop peu de ventes.
# Un an en arrière au plus
def lire_terrains_espagne(contenu: bytes) -> Lignes:
    valeurs: dict[str, dict[str, tuple[str, float]]] = defaultdict(dict)
    for ligne in csv.DictReader(io.StringIO(contenu.decode("utf-8-sig")), delimiter=";"):
        prix = _nombre_europeen(ligne["PRECIO_MEDIO_SUELO_EUR_M2"])
        if (
            ligne["TRAMO_POBLACION"] == "General"
            and ligne["NIVEL_TERRITORIAL"] in {"NACIONAL", "PROVINCIA"}
            and prix is not None
        ):
            code = "ES" if ligne["NIVEL_TERRITORIAL"] == "NACIONAL" else ligne["COD_PROV"]
            periode = f"{ligne['ANIO']}-T{ligne['TRIMESTRE']}"
            valeurs[code][periode] = (ligne["NOM_PROV"], prix)
    derniere = max(valeurs["ES"])
    limite = f"{int(derniere[:4]) - 1}{derniere[4:]}"
    return [
        _repere("ES", "terrain", code, par_periode[periode][0], periode, par_periode[periode][1])
        for code, par_periode in valeurs.items()
        if (periode := max(par_periode)) > limite
    ]


ODS = "{urn:oasis:names:tc:opendocument:xmlns:%s:1.0}"
CODE_AUTRICHE = re.compile(r"\d{3}|\d{5}")


# Statistik Austria : terrain à bâtir par commune, sinon par district (trois chiffres). Vienne n'y
# est que par arrondissement : la médiane de ceux qui sont publiés
def lire_terrains_autriche(contenu: bytes, annee: str) -> Lignes:
    with zipfile.ZipFile(io.BytesIO(contenu)) as archive:
        racine = ElementTree.fromstring(archive.read("content.xml"))
    prix: dict[str, tuple[str, float]] = {}
    for rangee in racine.iter(f"{ODS % 'table'}table-row"):
        cellules = list(rangee.iter(f"{ODS % 'table'}table-cell"))
        textes = ["".join(c.itertext()).strip() for c in cellules]
        code = next((i for i, t in enumerate(textes) if CODE_AUTRICHE.fullmatch(t)), None)
        valeur = next(
            (v for c in cellules if (v := c.get(f"{ODS % 'office'}value")) is not None), None
        )
        if code is not None and valeur is not None:
            prix[textes[code]] = (textes[code + 1], float(valeur))
    vienne = [valeur for code, (_, valeur) in prix.items() if code.startswith("9")]
    lignes = [
        _repere("AT", "terrain", code, zone, annee, valeur)
        for code, (zone, valeur) in prix.items()
        if not code.startswith("9")
    ]
    if vienne:
        lignes.append(
            _repere(
                "AT", "terrain", VIENNE, "Vienne, médiane des arrondissements", annee,
                median(vienne),
            )
        )  # fmt: skip
    return lignes


VILLES_ETATS = {"02": "02000", "11": "11000"}


# Statistiques régionales allemandes : terrain prêt à bâtir, par arrondissement
def lire_terrains_allemagne(contenu: bytes) -> Lignes:
    lignes = [
        ligne
        for ligne in csv.reader(io.StringIO(contenu.decode("cp1252")), delimiter=";")
        if len(ligne) == 7 and re.fullmatch(r"\d{4}", ligne[0])
    ]
    ventes = {
        ligne[1]: _nombre_europeen(ligne[6])
        for ligne in lignes
        if ligne[3].startswith("Veräußerungsfälle")
    }
    resultat = []
    for annee, cle, nom, mesure, _, _, baureif in lignes:
        code = "DE" if cle == "DG" else VILLES_ETATS.get(cle, cle)
        prix = _nombre_europeen(baureif)
        if (
            mesure.startswith("Durchschnittlicher Kaufwert")
            and prix is not None
            and (code == "DE" or re.fullmatch(r"\d{5}", code))
        ):
            resultat.append(
                _repere("DE", "terrain", code, nom.strip(), annee, prix, ventes.get(cle))
            )
    return resultat


# Statbel : maisons vendues par commune. Un trimestre à peu de ventes n'a pas de prix : le dernier
# qui en a un, sur un an
def lire_logements_belgique(contenu: bytes) -> Lignes:
    dernier: dict[str, tuple[str, str, float, float]] = {}
    periodes = set()
    for ligne in _feuille(contenu, "Par commune"):
        code, zone, annee, trimestre, _, ventes, prix = ligne[:7]
        if re.fullmatch(r"\d{5}", str(code)):
            periode = f"{annee}-T{str(trimestre)[1]}"
            periodes.add(periode)
            if isinstance(prix, int | float):
                dernier[code] = max(dernier.get(code, ("",)), (periode, zone.title(), prix, ventes))
    recentes = sorted(periodes)[-4:]
    return [
        _repere("BE", "logement", code, zone, periode, prix, ventes)
        for code, (periode, zone, prix, ventes) in dernier.items()
        if periode in recentes
    ]


REGIONS_BELGES = {
    "Région de Bruxelles-Capitale": "BE1",
    "Région flamande": "BE2",
    "Région wallonne": "BE3",
    None: "BE",
}


# Statbel ne suit pas les générations par région en accès libre : les radiations de la TVA d'une
# année, rapportées aux assujettis actifs
def lire_arrets_belgique(radiations: Any, actifs: Any) -> Lignes:
    def totaux(reponse: Any, mesure: str) -> dict[tuple[str, str], float]:
        return {
            (fait["Année"], REGIONS_BELGES[fait["Région"]]): fait[mesure]
            for fait in reponse["facts"]
            if fait["Section"] is None and fait["Région"] in REGIONS_BELGES
        }

    arrets = totaux(radiations, "Nombre de radiations")
    bases = totaux(actifs, "Nombre d\u2019assujettis")
    noms = {code: nom or "Belgique" for nom, code in REGIONS_BELGES.items()}
    return [
        _repere("BE", "arrets", code, noms[code], annee, arrets[annee, code] / base, base)
        for (annee, code), base in bases.items()
        if (annee, code) in arrets
    ]


# CBS : valeur fiscale moyenne d'un logement, en milliers d'euros
def lire_logements_pays_bas(reponse: Any) -> Lignes:
    valeurs = [v for v in reponse["value"] if v["GemiddeldeWOZWaardeVanWoningen_1"] is not None]
    derniere = max((v["Perioden"] for v in valeurs), default="")
    return [
        _repere(
            "NL", "logement", "NL" if code == "NL01" else code, "", derniere[:4],
            v["GemiddeldeWOZWaardeVanWoningen_1"] * 1_000,
        )
        for v in valeurs
        if v["Perioden"] == derniere and re.match(r"NL01|GM", code := v["RegioS"].strip())
    ]  # fmt: skip


# Noms du tableau des loyers, quand ils diffèrent de celui des diplômés
CANTONS_LOYERS = {
    "Schweiz": "CH", "Freiburg": "FR", "Appenzell A.Rh.": "AR", "Appenzell I.Rh.": "AI",
    "St.Gallen": "SG", "Tessin": "TI", "Waadt": "VD", "Wallis": "VS", "Neuenburg": "NE",
    "Genf": "GE",
}  # fmt: skip


# OFS : loyer net des logements par m² et par mois, une feuille par année
def lire_logements_suisse(contenu: bytes) -> Lignes:
    codes = {nom: sigle for sigle, (nom, _) in CANTONS.items()} | CANTONS_LOYERS
    classeur = load_workbook(io.BytesIO(contenu), read_only=True)
    annee = max(classeur.sheetnames)
    return [
        _repere("CH", "logement", codes[ligne[0]], ligne[0], annee, ligne[1])
        for ligne in classeur[annee].iter_rows(values_only=True)
        if ligne[0] in codes and isinstance(ligne[1], int | float)
    ]


def _poste(
    pays: str,
    gestionnaire: str,
    identifiant: str,
    nom: str,
    periode: str,
    puissance: float,
    **autres: Any,
) -> dict[str, Any]:
    return {
        "pays": pays,
        "gestionnaire": gestionnaire,
        "poste_id": identifiant,
        "poste": nom,
        "periode": periode,
        "puissance_mva": puissance,
        "tension": autres.get("tension"),
        "code_commune": autres.get("code_commune"),
        "contrainte": autres.get("contrainte"),
        "latitude": autres.get("latitude"),
        "longitude": autres.get("longitude"),
    }  # fmt: skip


# E-REDES : chaque poste a une ligne d'hiver et une d'été, la plus faible des deux engage l'année
def lire_postes_portugal(reponse: Any) -> Lignes:
    postes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    derniere = max((p["ano"] for p in reponse), default="")
    for p in reponse:
        if p["ano"] == derniere and p["disponibilidade"] is not None:
            postes[p["codigo_da_instalacao"]].append(p)
    return [
        _poste(
            "PT", "E-REDES", code, saisons[0]["nome"].title(), derniere,
            max(0.0, min(s["disponibilidade"] for s in saisons)),
            tension=saisons[0]["tensao"], code_commune=code[:4],
        )
        for code, saisons in postes.items()
    ]  # fmt: skip


CONTRAINTES = {"Red": "forte", "Amber": "partielle", "Green": "aucune"}


def lire_postes_northern_powergrid(reponse: Any, periode: str) -> Lignes:
    return [
        _poste(
            "UK", "Northern Powergrid", p["psp_name"], p["psp_name"], periode,
            max(0.0, p["demhr"]),
            tension=f"{p['pvoltage']:g}",
            contrainte=CONTRAINTES.get(p["worst_case_constraint_dem_colour"]),
            latitude=p["substation_location"]["lat"],
            longitude=p["substation_location"]["lon"],
        )
        for p in reponse
        if p["typetable"] == "Primary" and p["demhr"] is not None and p["substation_location"]
    ]  # fmt: skip


def lire_postes_ssen(contenu: bytes, periode: str) -> Lignes:
    resultat = []
    for p in csv.DictReader(io.StringIO(contenu.decode("utf-8-sig"))):
        try:
            puissance = float(p["Estimated Demand Headroom (MVA)"])
            latitude, longitude = (float(p[f"Location {c}"]) for c in ("Latitude", "Longitude"))
        except ValueError:
            continue
        if p["Substation Type"] == "Primary":
            resultat.append(
                _poste(
                    "UK", "SSEN", p["AssetID"], p["Substation"].removesuffix(" Primary"), periode,
                    max(0.0, puissance),
                    tension=p["Voltage (kV)"],
                    contrainte=CONTRAINTES.get(p["Substation Demand RAG Status"]),
                    latitude=latitude, longitude=longitude,
                )
            )  # fmt: skip
    return resultat


class _Acces:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def lire(self, url: str, **options: Any) -> httpx.Response:
        with httpx.Client(
            timeout=self.settings.http_timeout_seconds * 5,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        ) as http:
            return _retrying(self.settings)(lambda: _verifier(http.get(url, **options)))

    # Le nom d'un fichier de gov.uk change à chaque parution : sa page, elle, est stable
    def piece_jointe(self, page: str, motif: str) -> bytes:
        pieces = self.lire(page).json().get("details", {}).get("attachments", [])
        for piece in pieces:
            if re.search(motif, piece.get("url") or ""):
                return self.lire(piece["url"]).content
        raise VoisinError(f"{page} : fichier {motif} absent")

    # Monnaie nationale pour un euro, moyenne de chaque trimestre
    def taux_de_change(self, monnaie: str) -> dict[str, float]:
        cube = self.lire(
            f"{self.settings.eurostat_base_url}/statistics/1.0/data/ert_bil_eur_q",
            params={
                "format": "JSON",
                "currency": monnaie,
                "statinfo": "AVG",
                "sinceTimePeriod": f"{PREMIERE_ANNEE_PRIX}-Q1",
            },
        ).json()
        trimestres = cube["dimension"]["time"]["category"]["index"]
        return {
            trimestre.replace("Q", "T"): cube["value"][str(rang)]
            for trimestre, rang in trimestres.items()
            if str(rang) in cube["value"]
        }


REQUETE_ELCOM = """
PREFIX d: <https://energy.ld.admin.ch/elcom/electricityprice/dimension/>
PREFIX e: <https://energy.ld.admin.ch/elcom/electricityprice/>
SELECT ?annee ?profil ?total WHERE {
  GRAPH <https://lindas.admin.ch/elcom/electricityprice> {
    { SELECT (MAX(?a) AS ?annee) WHERE {
        ?o d:category <https://energy.ld.admin.ch/elcom/electricityprice/category/C3> ; d:period ?a
    } }
    VALUES ?profil { PROFILS }
    ?obs d:category ?profil ; d:period ?annee ; d:total ?total ;
         d:product <https://energy.ld.admin.ch/elcom/electricityprice/product/standard> .
  }
}
""".replace(
    "PROFILS",
    " ".join(
        f"<https://energy.ld.admin.ch/elcom/electricityprice/category/{profil}>"
        for profil in PROFILS_ELCOM
    ),
)


def _prix_suisse(acces: _Acces) -> Lignes:
    reponse = acces.lire(
        acces.settings.lindas_url,
        params={"query": REQUETE_ELCOM},
        headers={"Accept": "application/sparql-results+json"},
    )
    return lire_prix_suisse(reponse.json(), acces.taux_de_change("CHF"))


# Le nom du fichier porte le mois : le dernier tableau déposé
def _postes_ssen(acces: _Acces) -> Lignes:
    fichiers = [
        r
        for r in acces.lire(acces.settings.ssen_url).json()["result"]["resources"]
        if r["format"] == "CSV" and r["name"].startswith("Headroom Dashboard Data")
    ]
    if not fichiers:
        raise VoisinError("postes SSEN : aucun tableau")
    dernier = max(fichiers, key=lambda r: r["created"])
    return lire_postes_ssen(acces.lire(dernier["url"]).content, dernier["created"][:7])


def _postes_northern_powergrid(acces: _Acces) -> Lignes:
    url = acces.settings.northern_powergrid_url
    modifie = acces.lire(url).json()["metas"]["default"]["modified"]
    postes = acces.lire(f"{url}/exports/json").json()
    return lire_postes_northern_powergrid(postes, modifie[:7])


def _arrets_belgique(acces: _Acces) -> Lignes:
    vues = ("01d3938a-7704-4d16-a1b7-6815522ca270", "c4416dbb-faa9-4aac-b953-8b8b649ec437")
    return lire_arrets_belgique(
        *(acces.lire(f"{acces.settings.bestat_url}/{vue}/result/JSON").json() for vue in vues)
    )


def _terrains_autriche(acces: _Acces) -> Lignes:
    url = acces.settings.statistik_at_terrains_url
    return lire_terrains_autriche(acces.lire(url).content, re.search(r"(\d{4})\.ods$", url)[1])


# Un conseil que Tailte Éireann abrège
CONSEILS_TAILTE = {"DUN LAOGHAIRE RATHDOWN COUNTY COUNCIL": "DUN LAOGHAIRE RATHDOWN CO CO"}


def _loyers_irlande(acces: _Acces) -> Lignes:
    conseils = [
        ligne["code_commune"]
        for ligne in lire_diplomes_irlande(acces.lire(acces.settings.cso_diplomes_url).content)
        # Cork n'a pas été réévaluée : l'API n'en donne ni usage ni surface
        if ligne["code_commune"] not in {"IE", "CORK CITY COUNCIL", "CORK COUNTY COUNCIL"}
    ]
    resultat = []
    for conseil in conseils:
        for categorie, (type_local, usage) in CATEGORIES_IRLANDE.items():
            locaux = acces.lire(
                acces.settings.tailte_url,
                params={
                    "Fields": "*",
                    "LocalAuthority": CONSEILS_TAILTE.get(conseil, conseil),
                    "CategorySelected": categorie,
                    "Format": "json",
                    "Download": "false",
                },
            ).json()
            resultat += resumer_loyers_irlande(locaux, conseil, type_local, usage)
    return resultat


# Une source par pays et par critère : chacune est une étape du `refresh`, la panne de l'une ne
# prive pas des autres. Le nombre de lignes attendues trahit un fichier tronqué
SOURCES: dict[str, tuple[DatasetSpec, int, Callable[[_Acces], Lignes]]] = {
    "diplomes-irlande": (
        DIPLOMES_COMMUNE_UE, 32,
        lambda a: lire_diplomes_irlande(a.lire(a.settings.cso_diplomes_url).content),
    ),
    "diplomes-portugal": (
        DIPLOMES_COMMUNE_UE, 309,
        lambda a: lire_diplomes_portugal(a.lire(a.settings.ine_pt_diplomes_url).json()),
    ),
    "diplomes-autriche": (
        DIPLOMES_COMMUNE_UE, 2_000,
        lambda a: lire_diplomes_autriche(a.lire(a.settings.statistik_at_url).content),
    ),
    "diplomes-allemagne": (
        DIPLOMES_COMMUNE_UE, 1_200,
        lambda a: lire_diplomes_allemagne(a.lire(a.settings.zensus_url).content),
    ),
    "diplomes-belgique": (
        DIPLOMES_COMMUNE_UE, 560,
        lambda a: lire_diplomes_belgique(a.lire(a.settings.statbel_diplomes_url).content),
    ),
    "diplomes-royaume-uni": (
        DIPLOMES_COMMUNE_UE, 300,
        lambda a: lire_diplomes_royaume_uni(a.lire(a.settings.nomis_diplomes_url).content),
    ),
    "diplomes-suisse": (
        DIPLOMES_COMMUNE_UE, 27,
        lambda a: lire_diplomes_suisse(a.lire(a.settings.ofs_diplomes_url).content),
    ),
    "survie-royaume-uni": (
        SURVIE_NATIONALE, 350,
        lambda a: lire_survie_royaume_uni(a.lire(a.settings.ons_survie_url).content),
    ),
    "survie-suisse": (
        SURVIE_NATIONALE, 27,
        lambda a: lire_survie_suisse(a.lire(a.settings.ofs_survie_url).content),
    ),
    "prix-royaume-uni": (
        PRIX_HORS_UE, 28,
        lambda a: lire_prix_royaume_uni(
            a.piece_jointe(a.settings.desnz_prix_url, r"table_341\.xlsx$"), a.taux_de_change("GBP")
        ),
    ),
    "prix-suisse": (PRIX_HORS_UE, 4, _prix_suisse),
    "loyers-royaume-uni": (
        VALEURS_LOCATIVES, 900,
        lambda a: lire_loyers_royaume_uni(
            a.piece_jointe(a.settings.voa_loyers_url, r"Business_Floorspace_Tables_\d+\.zip$")
        ),
    ),
    "loyers-irlande": (VALEURS_LOCATIVES, 60, _loyers_irlande),
    "diplomes-irlande-du-nord": (
        DIPLOMES_COMMUNE_UE, 12,
        lambda a: lire_diplomes_irlande_du_nord(a.lire(a.settings.nisra_diplomes_url).content),
    ),
    "postes-portugal": (
        PUISSANCE_POSTES_UE, 350,
        lambda a: lire_postes_portugal(a.lire(a.settings.e_redes_url).json()),
    ),
    "postes-northern-powergrid": (PUISSANCE_POSTES_UE, 450, _postes_northern_powergrid),
    "postes-ssen": (PUISSANCE_POSTES_UE, 700, _postes_ssen),
    "terrains-espagne": (
        REPERES_UE, 45,
        lambda a: lire_terrains_espagne(a.lire(a.settings.mivau_terrains_url).content),
    ),
    "terrains-autriche": (REPERES_UE, 1_000, _terrains_autriche),
    "terrains-allemagne": (
        REPERES_UE, 350,
        lambda a: lire_terrains_allemagne(a.lire(a.settings.regionalstatistik_url).content),
    ),
    "logements-belgique": (
        REPERES_UE, 450,
        lambda a: lire_logements_belgique(a.lire(a.settings.statbel_logements_url).content),
    ),
    "logements-pays-bas": (
        REPERES_UE, 330,
        lambda a: lire_logements_pays_bas(a.lire(a.settings.cbs_logements_url).json()),
    ),
    "logements-suisse": (
        REPERES_UE, 27,
        lambda a: lire_logements_suisse(a.lire(a.settings.ofs_logements_url).content),
    ),
    "arrets-belgique": (REPERES_UE, 4, _arrets_belgique),
}  # fmt: skip


def telecharger_voisin(nom: str, *, settings: Settings | None = None) -> Lignes:
    _, attendu, lire = SOURCES[nom]
    try:
        lignes = lire(_Acces(settings or get_settings()))
    except (KeyError, IndexError, TypeError, ValueError, zipfile.BadZipFile) as error:
        raise VoisinError(f"{nom} : réponse inattendue {error!r}") from error
    if len(lignes) < attendu:
        raise VoisinError(f"{nom} incomplet : {len(lignes)} lignes")
    logger.info("%s lignes=%d", nom, len(lignes))
    return lignes
