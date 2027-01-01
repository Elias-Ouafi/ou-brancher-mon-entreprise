from __future__ import annotations

import base64
import gzip
import json
import logging
import math
import re
from dataclasses import asdict
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from statistics import fmean
from typing import Any

import duckdb
import httpx

from ingestion.config import Settings, get_settings
from ingestion.diagnostic import (
    DISTANCE_ZONE_UTILE_KM,
    PREUVES,
    Diagnostic,
    DiagnosticIndisponibleError,
    DonneesAbsentesError,
    cout_raccordement_court,
    facteurs,
    ligne_chargements,
    ligne_cout_raccordement,
    ligne_proposes,
    lire_chargements,
    phrase_verdict,
    prochaine_demarche,
    reponse,
    verdict,
)
from ingestion.diagnostic.chargements import SOURCES_CHARGEES
from ingestion.diagnostic.lignes_site import INTRO_COMPARABLES
from ingestion.eau import LIBELLES_NIVEAU, NIVEAUX
from ingestion.europe import PRODUCTEURS_DIPLOMES, REPERES_LOCAUX
from ingestion.extract_geo import (
    CONTOURS_JEU,
    PAYS_JEU,
    RELIEF_JEU,
    TERRES_JEU,
    completer_altitudes,
    dernier_geojson,
    lire_altitudes,
    telecharger_geojson,
)
from ingestion.extract_odre import RetryableStatusError
from ingestion.geocode import Territoire
from ingestion.hexagones import (
    PAYS_ETUDIES,
    RAYON_SCENE,
    Grille,
    Monde,
    arrondir,
    construire_grilles,
    construire_monde,
    lire_contours,
    lire_pays,
    lire_terres,
    points_terrestres,
)
from ingestion.manifeste import lire_manifeste
from reporting import charte, contrat_carte

logger = logging.getLogger(__name__)

GABARIT = Path(__file__).with_name("carte.html")
# Styles et script de la page, assemblés dans `carte.html`. Les modules forment un seul script, dans
# cet ordre : une constante se lit après sa déclaration, une fonction peut appeler un module suivant
PAGE = Path(__file__).with_name("page_carte")
MODULES_PAGE = (
    "etat",  # données reçues, formats, cases et leurs voisines
    "scene",  # rendu, lumières, ombres, matières du sol et de la mer
    "relief",  # terre, mer, pays voisins, monde, frontières
    "adresses",  # adresses épinglées, sites et zones RTE
    "tuiles",  # maquettes de Blender, niveaux de détail, brume, mouvements des pièces
    "objets",  # ce que chaque case porte : pôles, entreprise, arbres, zone à 45 min
    "vues",  # « Décider » et « Territoire », légendes, villes, curseur horaire
    "choix",  # décision d'une adresse, cases éclairées, confettis
    "fiche",  # fiches de l'adresse, du département et du pays
    "camera",  # vols, survol, clic et clavier
    "formulaire",  # accueil, analyse, PDF, comparaison et image
    "sons",  # son d'une case et musique d'ambiance
    "tuile_fiche",  # tuile 3D de la fiche
    "boucle",  # animation image par image et ouverture de la page
    "perf",  # mesures de fluidité, avec ?perf=1
)
VENDOR = Path(__file__).with_name("vendor")
# Exporté de Blender par infra/modeliser_carte.py
MODELES = Path(__file__).with_name("modeles") / "carte.glb"
SONS = Path(__file__).with_name("sons")
# Identifiant lu par `page_carte/amorce.js`, fichier dont le nom fige la version
MODULES = {
    "three-core": "three-r186.core.js",
    "three-module": "three-r186.module.js",
    "three-orbit": "OrbitControls-r186.js",
}
MARQUEUR_STYLES = "/*__STYLES__*/\n"
MARQUEUR_MODULES = "/*__MODULES__*/\n"
MARQUEUR_AMORCE = "/*__AMORCE__*/\n"
MARQUEUR_DONNEES = "/*__DONNEES__*/null"
MARQUEUR_SCRIPTS = "<!--__SCRIPTS__-->"
# Vides dans la carte locale : la démo en ligne (`vitrine.py`) y place ce qui lui est propre
# Le partage passe avant les styles : un lecteur d'aperçu ne lit que le début d'une page
MARQUEURS_VITRINE = (
    "<!--__PARTAGE__-->",
    "<!--__TETE__-->",
    "<!--__CORPS__-->",
    "<!--__BARRE__-->",
)
MARQUEUR_CHARTE = "/*__CHARTE__*/"
# Gardé dans la page générée : l'adresse se remplace sans reconstruire la carte
MARQUEUR_ADRESSE = "/*__ADRESSE__*/"
# Seules villes nommées sur la carte avec celles des adresses : les 18 chefs-lieux de région (code
# officiel géographique de l'INSEE), au centre de la commune (geo.api.gouv.fr)
CHEFS_LIEUX = (
    ("Paris", "75", 2.35, 48.86),
    ("Orléans", "45", 1.91, 47.87),
    ("Dijon", "21", 5.03, 47.33),
    ("Rouen", "76", 1.09, 49.44),
    ("Lille", "59", 3.05, 50.63),
    ("Strasbourg", "67", 7.76, 48.57),
    ("Nantes", "44", -1.56, 47.24),
    ("Rennes", "35", -1.69, 48.12),
    ("Bordeaux", "33", -0.58, 44.86),
    ("Toulouse", "31", 1.43, 43.60),
    ("Lyon", "69", 4.84, 45.76),
    ("Marseille", "13", 5.38, 43.28),
    ("Ajaccio", "2A", 8.71, 41.92),
    ("Basse-Terre", "971", -61.73, 16.00),
    ("Fort-de-France", "972", -61.07, 14.65),
    ("Cayenne", "973", -52.33, 4.95),
    ("Saint-Denis", "974", 55.44, -20.94),
    ("Mamoudzou", "976", 45.20, -12.79),
)
Seconde = tuple[Territoire, dict[str, Any] | None]
_LIGNE_ADRESSE = re.compile(r"^(DATA\.adresse = /\*__ADRESSE__\*/)(.*);$", re.MULTILINE)

# RTE ne compte que ses clients : sur un réseau insulaire, ses zéros veulent dire « non disponible »
_DEPARTEMENTS_SQL = """
select
    d.code_departement as c, d.departement as n, d.code_insee_region as r, d.region as rn,
    d.est_zni as z, d.annee_pression as an,
    case when not d.est_zni then round(d.conso_industrielle_departement_gwh, 0) end as gwh,
    d.rang_pression_departement as rk, d.nb_departements_classes as nc,
    case when not d.est_zni then d.nb_sites_departement end as s,
    round(d.taux_couverture_region, 2) as tc,
    d.nb_postes_rte as p, d.nb_postes_htb3 as p3, d.nb_postes_en_projet as pp,
    d.nb_contraintes_departement as k, c.intensite_acv_g_co2e_kwh as co2
from gold.fct_diagnostic_territoire d
left join (
    select distinct code_insee_region, intensite_acv_g_co2e_kwh from gold.fct_carbone_territoire
) c using (code_insee_region)
order by d.code_departement
"""
_SITES_SQL = """
select id_site as id, commune as n, code_departement as c, maturite_site as m,
    latitude as la, longitude as lo
from gold.sites_cles_en_main order by id_site
"""
_ZONES_SQL = """
select zone as n, priorite as pr, annee_capacite as a, latitude as la, longitude as lo
from gold.zones_raccordement_rte order by priorite, zone
"""
# Domaines de tension du persona (au-delà de 1 MW) : un anneau chacun autour de l'adresse
_SEUILS_SQL = """
select domaine_tension as d, puissance_min_mw as mn, puissance_max_mw as mx
from gold.seuils_raccordement
where puissance_max_mw is null or puissance_max_mw > 1
order by ordre
"""
_PRODUCTION_SQL = """
select commune as n, code_departement as c, filiere as f, puissance_mw as mw,
    energie_gwh as gwh, nb_installations as ni, latitude as la, longitude as lo
from gold.fct_sites_production order by puissance_mw desc
"""
_FRET_SQL = """
select mode as m, nom as n, code_departement as c, annee as a, volume_t as v,
    conteneurs_evp as evp, vols_cargo as vc, longueur_voies_m as ml, manutention as eng,
    latitude as la, longitude as lo
from gold.fct_poles_fret order by mode, volume_t desc nulls last, longueur_voies_m desc
"""
_FORMATION_SQL = """
select commune as n, code_departement as c, rentree as a, etudiants as e,
    universites as u, ecoles as ec, lycees as ly, latitude as la, longitude as lo
from gold.fct_poles_formation order by etudiants desc, commune
"""
# Survie toutes activités : par secteur, une vingtaine de zones seulement ont assez d'ouvertures
_SURVIE_SQL = """
select code_zone_emploi as code, libelle_zone_emploi as n, part_active as p,
    part_active_france as pf, position_france as pos, nb_ouvertures as o,
    premiere_annee as a0, derniere_annee as a1
from gold.fct_survie_zone_emploi where activite = 'ensemble' order by code_zone_emploi
"""
_COMMUNES_SQL = """
select communes.longitude as lo, communes.latitude as la, communes.code_departement as c,
    zones.code_zone_emploi as z
from silver.dim_commune as communes
inner join gold.zone_emploi_commune as zones using (code_insee_commune)
where communes.longitude is not null
order by code_insee_commune
"""
_ORDRES_SQL = """
select activite as a, champ as c, valeur as v, source as s
from gold.fct_ordres_grandeur_activite order by activite, champ
"""
_HORAIRE_SQL = """
select code_insee_region as r, heure_locale as h, round(intensite_estimee_g_co2e_kwh) as g
from gold.fct_carbone_horaire_zni order by code_insee_region, heure_locale
"""
_PRIX_SQL = """
select code_tranche as t, conso_min_mwh as mn, conso_max_mwh as mx,
    round(prix_reference_eur_kwh, 4) as e, dernier_semestre as s
from gold.fct_prix_entreprise_tranche order by conso_min_mwh
"""

# Une ligne par pays hors de France, au code d'Eurostat
_MONDE_SQL = {
    "pays": """
select code_eurostat as pays, any_value(iso3) as iso3, any_value(intensite_g_co2e_kwh) as co2,
    any_value(annee_carbone) as annee_carbone, min(prix_reference_eur_kwh) as prix_bas,
    max(prix_reference_eur_kwh) as prix_haut
from gold.fct_pays_ue where code_eurostat <> 'FR' group by code_eurostat
""",
    "survie": """
select code_pays as pays, count(*) as nb, max(annee_creation) as creation,
    max(annee_constat) as constat, min(part_active) as bas, max(part_active) as haut,
    min_by(libelle_region, part_active) as region_bas,
    max_by(libelle_region, part_active) as region_haut
from gold.fct_survie_region_ue where activite = 'ensemble' and part_active is not null
group by code_pays
""",
    "arrets": """
select pays, count(*) as nb, max(periode) as periode, min(valeur) as bas, max(valeur) as haut
from gold.fct_reperes_ue where critere = 'arrets' group by pays
""",
    # L'Irlande du Nord a son propre recensement, plus ancien : la référence récente est gardée
    "diplomes": """
select pays, count(*) as nb, max(annee) as annee,
    max_by(population_reference, annee) as population, max_by(part_diplomes_pays, annee) as part
from gold.fct_diplomes_commune_ue group by pays
""",
    "italie": """
select 'IT' as pays, count(*) as nb, max(semestre) as periode,
    any_value(vente_mediane_pays_eur_m2) as valeur
from gold.fct_prix_locaux_italie where type_local = 'bureaux' having count(*) > 0
""",
    "loyers": """
select pays, count(*) as nb, year(min(date_valeur)) as debut, year(max(date_valeur)) as fin
from gold.fct_valeurs_locatives where type_local = 'bureaux' group by pays
""",
    "reperes": """
select pays, count(*) as nb, max(periode) as periode, any_value(valeur_reference) as valeur,
    any_value(reference_nationale) as nationale
from gold.fct_reperes_ue where critere <> 'arrets' group by pays
""",
    "postes": """
select pays, count(*) as nb, string_agg(distinct gestionnaire, ' et ' order by gestionnaire)
    as gestionnaires
from gold.fct_puissance_postes_ue group by pays
""",
}
# Pays où l'outil cherche aussi des chiffres locaux
PAYS_CHIFFRES = frozenset({"AT", "BE", "CH", "DE", "ES", "IE", "IT", "LU", "NL", "PT", "UK"})


# Jeux du bronze et fonds dont la carte ou la fiche tire un chiffre, un nom ou un tracé
JEUX_CARTE = {
    **SOURCES_CHARGEES,
    "energies_et_puissances_regionales_liees_au_contraintes": "énergies et puissances régionales",
    "enedis_conso_secteurs_commune": "consommation Enedis par secteur",
    "edf_sei_production": "production EDF SEI (Corse, outre-mer)",
    "sites_production": "sites de production",
    "ports_fret": "ports de fret",
    "aeroports_fret": "aéroports de fret",
    "chantiers_rail_route": "chantiers rail-route",
    "etudiants_commune": "étudiants par commune",
    "zones_emploi": "zones d'emploi Insee",
    "communes_centres": "centres des communes",
    "mouvements_communes": "fusions de communes Insee",
    "ember_intensite_carbone": "carbone par pays Ember",
    "eurostat_nrg_pc_205_ue": "prix Eurostat des pays voisins",
    "prix_hors_ue": "prix Royaume-Uni et Suisse",
    "eurostat_bd_hgnace_r": "survie Eurostat des pays voisins",
    "survie_nationale": "survie Royaume-Uni et Suisse",
    "diplomes_commune_ue": "diplômés des pays voisins",
    "omi_prix_locaux": "prix des locaux Italie (OMI)",
    "valeurs_locatives": "valeurs locatives Royaume-Uni et Irlande",
    "reperes_ue": "terrains et logements des pays voisins",
    "puissance_postes_ue": "puissance des postes Royaume-Uni et Portugal",
    CONTOURS_JEU: "contours des départements",
    TERRES_JEU: "terres émergées",
    PAYS_JEU: "contours des pays",
    RELIEF_JEU: "relief IGN",
}


def _sources(connection: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    sources = []
    for jeu, nom in JEUX_CARTE.items():
        lu = lire_manifeste(connection, jeu)
        fichiers = [
            {"u": f["url"], "h": f["sha256"], "o": f["octets"], "d": f["telecharge_le"]}
            for f in lu["fichiers"]
        ]
        sources.append({"n": nom, "s": lu["statut"], "f": fichiers})
    return sources


def _lignes(connection: duckdb.DuckDBPyConnection, sql: str) -> list[dict[str, Any]]:
    relation = connection.execute(sql)
    colonnes = [colonne[0] for colonne in relation.description]
    return [dict(zip(colonnes, ligne, strict=True)) for ligne in relation.fetchall()]


def lire_donnees_gold(database: Path) -> dict[str, Any]:
    if not Path(database).exists():
        raise DonneesAbsentesError(f"warehouse introuvable : {database}")
    with duckdb.connect(str(database), read_only=True) as connection:
        gold: dict[str, Any] = {
            cle: _lignes(connection, sql)
            for cle, sql in (
                ("departements", _DEPARTEMENTS_SQL),
                ("sites", _SITES_SQL),
                ("zones", _ZONES_SQL),
                ("prix", _PRIX_SQL),
                ("seuils", _SEUILS_SQL),
            )
        }
        # Absent d'un warehouse antérieur aux pôles de production : la carte s'en passe
        try:
            gold["production"] = _lignes(connection, _PRODUCTION_SQL)
        except duckdb.CatalogException:
            gold["production"] = []
        # De même pour les pôles de fret, ajoutés après les pôles de production
        try:
            gold["fret"] = _lignes(connection, _FRET_SQL)
        except duckdb.CatalogException:
            gold["fret"] = []
        # De même pour les pôles de formation
        try:
            gold["formation"] = _lignes(connection, _FORMATION_SQL)
        except duckdb.CatalogException:
            gold["formation"] = []
        # De même pour la survie : la vue « Décider » est alors grise
        try:
            gold["survie"] = _lignes(connection, _SURVIE_SQL)
            gold["communes"] = _lignes(connection, _COMMUNES_SQL)
        except duckdb.CatalogException:
            gold["survie"] = gold["communes"] = []
        # Sans elles, le formulaire ne propose rien
        try:
            gold["ordres"] = _lignes(connection, _ORDRES_SQL)
        except duckdb.CatalogException:
            gold["ordres"] = []
        # Corse et outre-mer seulement ; absent d'un warehouse antérieur au curseur horaire
        try:
            gold["horaire"] = _lignes(connection, _HORAIRE_SQL)
        except duckdb.CatalogException:
            gold["horaire"] = []
        # Absents d'un warehouse antérieur aux pays voisins : le monde n'a alors que ses noms
        for jeu, sql in _MONDE_SQL.items():
            try:
                gold[f"monde_{jeu}"] = _lignes(connection, sql)
            except duckdb.CatalogException:
                gold[f"monde_{jeu}"] = []
        gold["sources"] = _sources(connection)
        gold["donnees"] = ligne_chargements(lire_chargements(connection))
        return gold


def _indice_grille(grilles: list[Grille], departement: str | None) -> int:
    return next((i for i, g in enumerate(grilles) if g.code and g.code == departement), 0)


# `departement` choisit la carte et borne la case ; un point qui peut sortir du département
# (`borne=False`) n'y prend que la carte
def reperer(
    grilles: list[Grille],
    lon: float,
    lat: float,
    departement: str | None = None,
    borne: bool = True,
) -> list[int] | None:
    indice = _indice_grille(grilles, departement)
    grille = grilles[indice]
    case = (borne and grille.case_terrestre(lon, lat, departement)) or grille.case_terrestre(
        lon, lat
    )
    return [indice, case.c, case.r] if case else None


# Une case fait une vingtaine de kilomètres : les communes d'une même agglomération s'y additionnent
# sous le nom de la plus grande, la première lue
def _formation_par_case(grilles: list[Grille], poles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    par_case: dict[tuple[int, ...], dict[str, Any]] = {}
    for p in poles:
        case = reperer(grilles, p["lo"], p["la"], p["c"])
        if case is None:
            continue
        pole = par_case.setdefault(
            tuple(case),
            {"n": p["n"], "a": p["a"], "nc": 0, "e": 0, "u": 0, "ec": 0, "ly": 0, "case": case},
        )
        pole["nc"] += 1
        for cle in ("e", "u", "ec", "ly"):
            pole[cle] += p[cle]
    return list(par_case.values())


# Zone d'emploi d'une case : celle de la commune de son département la plus proche de son centre.
def _zones_emploi(communes: list[dict[str, Any]]) -> dict[str, list[tuple[float, float, str]]]:
    par_departement: dict[str, list[tuple[float, float, str]]] = {}
    for c in communes:
        par_departement.setdefault(c["c"], []).append((c["lo"], c["la"], c["z"]))
    return par_departement


def _zone_proche(communes: list[tuple[float, float, str]], lon: float, lat: float) -> str | None:
    resserre = math.cos(math.radians(lat))
    proche = min(
        communes,
        key=lambda c: ((c[0] - lon) * resserre) ** 2 + (c[1] - lat) ** 2,
        default=None,
    )
    return proche[2] if proche else None


def construire_donnees(
    grilles: list[Grille],
    altitudes: dict[tuple[float, float], float | None],
    gold: dict[str, Any],
    *,
    territoire: Territoire | None = None,
    verdict_adresse: dict[str, Any] | None = None,
    autres: list[Seconde] | None = None,
    monde: Monde | None = None,
) -> dict[str, Any]:
    survie = gold.get("survie", [])
    rangs_zones = {z["code"]: k for k, z in enumerate(survie)}
    communes = _zones_emploi(gold.get("communes", []))
    rangs_pays = {code: i for i, code in enumerate(sorted(monde.pays))} if monde else {}
    voisins = {cle: rangs_pays[code] for cle, code in monde.voisins.items()} if monde else {}
    cases: list[list[Any]] = []
    for indice, grille in enumerate(grilles):
        for case in grille.cases:
            # Mer : 3 valeurs ; terre voisine : 4, dont le rang de son pays ou -1 ; case française :
            # 9, la dernière étant le rang de sa zone d'emploi, nul si la survie n'y est pas évaluée
            if not case.departement:
                cle = (indice, case.c, case.r)
                cases.append(
                    [indice, case.c, case.r, *([voisins.get(cle, -1)] if case.etranger else [])]
                )
                continue
            mesures = [altitudes.get(arrondir(*p)) for p in case.echantillons]
            mesures = [m for m in mesures if m is not None]
            cases.append(
                [
                    indice,
                    case.c,
                    case.r,
                    case.departement,
                    round(fmean(mesures)) if mesures else None,
                    round(max(mesures)) if mesures else None,
                    round(case.lat, 2),
                    round(case.lon, 2),
                    rangs_zones.get(
                        _zone_proche(communes.get(case.departement, []), case.lon, case.lat)
                    ),
                ]
            )
    return {
        "genereLe": datetime.now(UTC).date().isoformat(),
        "rayonScene": RAYON_SCENE,
        "grilles": [
            {
                "nom": g.nom,
                "code": g.code,
                "x0": round(g.scene_x0, 3),
                "z0": round(g.scene_z0, 3),
                "rayonKm": g.rayon_km,
            }
            for g in grilles
        ],
        "cases": cases,
        "survie": survie,
        "monde": _monde_en_donnees(monde, _chiffres_pays(gold)),
        "departements": gold["departements"],
        "sites": [
            {
                "id": s["id"],
                "n": s["n"],
                "c": s["c"],
                "m": s["m"],
                "case": reperer(grilles, s["lo"], s["la"], s["c"]),
            }
            for s in gold["sites"]
        ],
        "zones": [
            {"n": z["n"], "pr": z["pr"], "a": z["a"], "case": reperer(grilles, z["lo"], z["la"])}
            for z in gold["zones"]
        ],
        "production": [
            {
                "n": p["n"],
                "c": p["c"],
                "f": p["f"],
                "mw": p["mw"],
                # Une production non publiée arrive à 0 de la source (Corse, outre-mer)
                "gwh": p["gwh"] or None,
                "ni": p["ni"],
                "case": reperer(grilles, p["lo"], p["la"], p["c"]),
            }
            for p in gold.get("production", [])
        ],
        "fret": [
            {
                **{cle: p[cle] for cle in ("m", "n", "c", "a", "v", "evp", "vc", "ml", "eng")},
                "case": reperer(grilles, p["lo"], p["la"], p["c"]),
            }
            for p in gold.get("fret", [])
        ],
        "formation": _formation_par_case(grilles, gold.get("formation", [])),
        "villes": [
            {"n": nom, "case": reperer(grilles, lon, lat, departement)}
            for nom, departement, lon, lat in CHEFS_LIEUX
        ],
        "prix": gold.get("prix", []),
        "horaire": _horaire_par_region(gold.get("horaire", [])),
        "seuils": gold.get("seuils", []),
        "ordres": gold.get("ordres", []),
        "donnees": gold.get("donnees"),
        "sources": gold.get("sources", []),
        "adresse": construire_adresse(grilles, territoire, verdict_adresse, autres),
    }


# Région → 24 valeurs (g CO₂e/kWh, de 0 h à 23 h) ; une région sans les 24 heures est écartée
def _horaire_par_region(lignes: list[dict[str, Any]]) -> dict[str, list[int]]:
    par_region: dict[str, dict[int, int]] = {}
    for ligne in lignes:
        par_region.setdefault(ligne["r"], {})[ligne["h"]] = int(ligne["g"])
    return {
        region: [heures[h] for h in range(24)]
        for region, heures in par_region.items()
        if len(heures) == 24
    }


def _etendue(bas: float, haut: float) -> str:
    bas, haut = round(bas * 100), round(haut * 100)
    return f"{bas} %" if bas == haut else f"{bas} à {haut} %"


def _mesure(nom: str, valeur: str | None, detail: str) -> dict[str, str]:
    return {"k": nom, "v": valeur or "n.d.", "d": detail}


# Une survie se lit entre les régions d'un pays : unités et mesures changent d'un pays à l'autre
def _survie_pays(survie: dict[str, Any] | None, arrets: dict[str, Any] | None) -> dict[str, str]:
    if survie:
        annees = f"Établissements ouverts en {survie['creation']}, constat en {survie['constat']}"
        if survie["nb"] == 1:
            detail = f"{annees}. Une seule région : ne départage aucune adresse."
        else:
            detail = (
                f"{annees}, sur {survie['nb']} régions : de {survie['region_bas']} à"
                f" {survie['region_haut']}. Se lit dans le pays, pas d'un pays à l'autre."
            )
        return _mesure("Survie à 3 ans", _etendue(survie["bas"], survie["haut"]), detail)
    if arrets:
        return _mesure(
            "Arrêts sur un an",
            _etendue(arrets["bas"], arrets["haut"]),
            f"Survie à 3 ans non disponible ; à défaut, radiations de la TVA en {arrets['periode']}"
            f" dans {arrets['nb']} régions. Ne se compare pas à une survie.",
        )
    return _mesure("Survie à 3 ans", None, "Aucune source ouverte trouvée.")


def _diplomes_pays(code: str, diplomes: dict[str, Any] | None) -> dict[str, str]:
    if not diplomes:
        return _mesure("Diplômés du supérieur", None, "Aucune source ouverte réutilisable.")
    return _mesure(
        "Diplômés du supérieur",
        _etendue(diplomes["part"], diplomes["part"]),
        f"Part des {diplomes['population']}, {PRODUCTEURS_DIPLOMES[code]}, {diplomes['annee']}."
        f" Connue pour {_nombre(diplomes['nb'])} communes ou territoires.",
    )


def _locaux_pays(code: str, lus: dict[str, dict[str, Any]]) -> dict[str, str]:
    if italie := lus["italie"].get(code):
        return _mesure(
            "Prix des bureaux",
            f"{_nombre(italie['valeur'])} €/m²",
            f"Vente, commune médiane, {italie['periode']} (Agenzia delle Entrate)."
            f" Connu pour {_nombre(italie['nb'])} communes.",
        )
    if loyers := lus["loyers"].get(code):
        debut, fin = loyers["debut"], loyers["fin"]
        annees = f"en {fin}" if debut == fin else f"entre {debut} et {fin}"
        return _mesure(
            "Loyers fiscaux",
            f"{_nombre(loyers['nb'])} zones",
            f"Valeur locative fiscale des bureaux, estimée {annees} : un loyer administratif"
            " ancien, pas celui du marché.",
        )
    repere, chiffre = REPERES_LOCAUX.get(code), lus["reperes"].get(code)
    if not repere or not chiffre:
        return _mesure("Prix des locaux", None, "Aucune source ouverte trouvée.")
    return _mesure(
        "Terrains" if repere.critere == "terrain" else "Logements",
        f"{_nombre(chiffre['valeur'], repere.decimales)} {repere.unite}",
        f"Prix des locaux non disponible ; à défaut, {repere.nature},"
        f" {'moyenne du pays' if chiffre['nationale'] else 'commune médiane'}"
        f" ({repere.producteur}, {chiffre['periode']}). Connu pour {_nombre(chiffre['nb'])}"
        " territoires.",
    )


def _puissance_pays(postes: dict[str, Any] | None) -> dict[str, str]:
    if not postes:
        return _mesure("Puissance disponible", None, "Aucune source ouverte réutilisable.")
    return _mesure(
        "Puissance disponible",
        f"{_nombre(postes['nb'])} postes",
        f"Publiée par {postes['gestionnaires']} ; le reste du pays n'en publie pas librement."
        " Indicative : seule l'étude du gestionnaire fait foi.",
    )


# Les chiffres hors de France, par code ISO 3 : ce que `europe` affiche, résumé au pays
def _chiffres_pays(gold: dict[str, Any]) -> dict[str, dict[str, Any]]:
    lus = {
        jeu: {ligne["pays"]: ligne for ligne in gold.get(f"monde_{jeu}", [])} for jeu in _MONDE_SQL
    }
    chiffres = {}
    for code, pays in lus["pays"].items():
        locaux = []
        if code in PAYS_CHIFFRES:
            locaux = [
                _survie_pays(lus["survie"].get(code), lus["arrets"].get(code)),
                _diplomes_pays(code, lus["diplomes"].get(code)),
                _locaux_pays(code, lus),
                _puissance_pays(lus["postes"].get(code)),
            ]
        prix = [pays["prix_bas"], pays["prix_haut"]] if pays["prix_bas"] is not None else None
        chiffres[pays["iso3"]] = {
            "co2": pays["co2"],
            "an": pays["annee_carbone"],
            "prix": prix,
            "locaux": locaux,
        }
    return chiffres


# Tuile du monde : [x, z, indice du pays]. Étendue `e` : 3 grille fine, 2 chiffres locaux, 1 prix et
# carbone seulement, 0 rien
def _monde_en_donnees(
    monde: Monde | None, chiffres: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    if monde is None:
        return None
    chiffres = chiffres or {}
    codes = sorted(monde.pays)
    indices = {code: i for i, code in enumerate(codes)}

    def decrire(code: str) -> dict[str, Any]:
        if code in PAYS_ETUDIES:
            return {"n": monde.pays[code], "e": 3}
        if code not in chiffres:
            return {"n": monde.pays[code], "e": 0}
        etendue = 2 if chiffres[code]["locaux"] else 1
        return {"n": monde.pays[code], "e": etendue, **chiffres[code]}

    return {
        "rayon": monde.rayon_scene,
        "pays": [decrire(c) for c in codes],
        "cases": [[round(t.x, 1), round(t.z, 1), indices[t.pays]] for t in monde.tuiles],
    }


def _nombre(valeur: float, decimales: int = 0) -> str:
    return f"{valeur:,.{decimales}f}".replace(",", "\u202f").replace(".", ",")


# L'encart et le haut du PDF, en quelques mots : le détail reste dans le diagnostic
def resume_adresse(diagnostic: Diagnostic) -> list[dict[str, str]]:
    return [
        {"nom": c.nom, "valeur": c.valeur, "etat": c.etat, "groupe": c.groupe}
        for c in verdict(diagnostic)
    ]


# Les plus proches de chaque couche : au-delà, les cases de la carte ne se lisent plus
NB_PAR_COUCHE = 8


# Ce que le diagnostic sait autour de l'adresse, avec sa position ; `construire_adresse` la range
# par case. Une couche vide veut dire « rien trouvé » ou « source non consultée » : la carte
# ne distingue pas les deux, le diagnostic le dit
def couches_carte(d: Diagnostic) -> dict[str, list[dict[str, Any]]]:
    acces = {(a.type_acces, a.nom): a for a in d.acces_routier or []}
    return {
        "friches": [
            {"n": f.nom, "ha": f.surface_m2 / 10_000, "km": f.distance_km}
            | {"lat": f.latitude, "lon": f.longitude}
            for f in d.friches[:NB_PAR_COUCHE]
            if f.latitude is not None and f.longitude is not None
        ],
        "zones": [
            {"n": z.nom, "ha": z.surface_ha, "km": z.distance_km}
            | {"lat": z.latitude, "lon": z.longitude}
            for z in d.zones_activite[:NB_PAR_COUCHE]
            if z.latitude is not None and z.longitude is not None
        ],
        "seveso": [
            {"n": i.nom, "s": i.seveso, "km": i.distance_km}
            | {"lat": i.latitude, "lon": i.longitude}
            for i in (d.voisinage.seveso if d.voisinage else [])[:NB_PAR_COUCHE]
            if i.latitude is not None and i.longitude is not None
        ],
        "acces": [
            {"t": mode, "n": nom, "lat": lat, "lon": lon}
            | (
                {"min": a.duree_min, "route": a.distance_route_km}
                if (a := acces.get((mode, nom)))
                else {}
            )
            for mode, nom, lat, lon in d.poles_proches
        ]
        + [
            {"t": "autoroute", "n": a.nom, "lat": a.latitude, "lon": a.longitude}
            | {"min": a.duree_min, "route": a.distance_route_km}
            for a in d.acces_routier or []
            if a.type_acces == "autoroute" and a.latitude is not None and a.longitude is not None
        ],
    }


# Critères du verdict qui décrivent l'adresse et n'ont pas d'objet à placer : une tuile chacun sur
# sa case, s'ils sont évalués. `v` est la mesure dont la carte tire le niveau de la tuile
def facteurs_carte(d: Diagnostic) -> list[dict[str, Any]]:
    lus = {c.nom: c for c in verdict(d) if c.etat != "inconnu"}
    mesures: dict[str, tuple[str, float]] = {}
    if d.seuil:
        domaine = d.seuil.domaine_tension
        rang = 2 if "grise" in domaine else 3 if domaine.startswith("HTB") else 1
        mesures["reseau"] = ("Raccordement", rang)
    if d.urbanisme and d.urbanisme.touches:
        mesures["risques"] = ("Risques", 3 if d.urbanisme.touches[0].distance_m == 0 else 2)
    elif d.plans_prevention and "Risques" in lus:
        mesures["risques"] = ("Risques", 2 if lus["Risques"].etat == "attention" else 1)
    if m := d.main_oeuvre:
        mesures["competences"] = ("Compétences", m.nb_diplomes)
    if d.prix_locaux:
        rang = {"atout": 1, "dans la moyenne": 2, "point faible": 3}[d.prix_locaux.avis]
        mesures["locaux"] = ("Prix des locaux", rang)
    if d.tissu:
        mesures["tissu"] = ("Tissu économique", d.tissu.zone.nb_etablissements)
    if d.trafic:
        mesures["trafic"] = ("Trafic", d.trafic.vehicules_par_jour)
    facteurs = [
        {"t": cle, "v": valeur, "mot": lus[nom].valeur, "etat": lus[nom].etat}
        for cle, (nom, valeur) in mesures.items()
        if nom in lus
    ]
    # L'eau n'est pas un critère du verdict : sa tuile ne sort que si une restriction est en vigueur
    if d.eau and (niveau := d.eau.niveau_max):
        rang = min(3, NIVEAUX.index(niveau) + 1)
        facteurs.append({"t": "eau", "v": rang, "mot": f"{LIBELLES_NIVEAU[niveau]} sécheresse"})
    return facteurs


# Zone à 45 min et ceux qui y vivent ; absente sans diagnostic complet, ou si l'IGN n'a pas répondu
def bassin_carte(d: Diagnostic) -> dict[str, Any] | None:
    m = d.main_oeuvre
    if m is None or not m.nb_communes or d.zone_trajet is None:
        return None
    return {
        "min": m.minutes,
        "sup": round(m.nb_superieur, -2),
        "cap": round(m.nb_cap_bep_bac, -2),
        "hab": round(m.nb_15_ans_plus, -2),
        "an": m.millesime,
        # Le contour extérieur seulement : les enclaves mal desservies chargeraient le dessin
        "contour": [polygone[0] for polygone in d.zone_trajet],
    }


def comparables_carte(d: Diagnostic) -> dict[str, Any] | None:
    if (c := d.communes_comparables) is None:
        return None
    return {
        "intro": INTRO_COMPARABLES[0].upper() + INTRO_COMPARABLES[1:],
        "limite": d.limites.get("communes_comparables"),
        "motif": c.motif_absence,
        # Sans commune à comparer, celle de l'adresse seule ne situe rien
        "communes": [asdict(p) for p in (c.adresse, *c.communes)] if c.communes else [],
    }


def verdict_carte(diagnostic: Diagnostic) -> dict[str, Any]:
    criteres = verdict(diagnostic)
    zone = diagnostic.zone_rte
    site = diagnostic.site_cle_en_main
    return {
        "phrase": phrase_verdict(criteres),
        "demarche": prochaine_demarche(criteres),
        # Ordre de lecture de la fiche, le même que dans `essentiel`
        "reponse": reponse(diagnostic, criteres),
        "facteurs_compte": facteurs(criteres),
        "survie": None
        if (vie := diagnostic.survie) is None
        else {
            "valeur": next(c.valeur for c in criteres if c.nom == "Survie à 3 ans"),
            "code": vie.code_zone_emploi,
            "zone": vie.zone_emploi,
            "annees": [vie.premiere_annee, vie.derniere_annee],
        },
        "criteres": [
            asdict(c) | {"preuve": None if c.preuve == "inconnu" else PREUVES[c.preuve]}
            for c in criteres
        ],
        "resume": resume_adresse(diagnostic),
        "proposes": ligne_proposes(diagnostic),
        "cout_raccordement": cout_raccordement_court(diagnostic)
        if ligne_cout_raccordement(diagnostic)
        else None,
        # Les jauges de l'encart ont besoin des nombres, pas des phrases
        "carbone": {"g": c.intensite_acv_g_co2e_kwh, "seuil": c.seuil_decarbone_g_co2e_kwh}
        if (c := diagnostic.carbone)
        else None,
        "prix": {"eur_kwh": p.prix_reference_eur_kwh} if (p := diagnostic.prix) else None,
        # Gestionnaire du territoire (insulaire en Corse et outre-mer), pas celui du seed
        "raccordement": {
            "mw": s.puissance_mw,
            "domaine": s.domaine_tension,
            "gestionnaire": s.gestionnaire,
        }
        if (s := diagnostic.seuil)
        else None,
        "zone": zone.zone if zone and zone.distance_km <= DISTANCE_ZONE_UTILE_KM else None,
        "site": site.id_site if site else None,
        "couches": couches_carte(diagnostic),
        "facteurs": facteurs_carte(diagnostic),
        "bassin": bassin_carte(diagnostic),
        "comparables": comparables_carte(diagnostic),
    }


# Contour en coordonnées de scène, allégé : un point par kilomètre suffit à cette échelle
PAS_CONTOUR_KM = 1.0


def _contour_scene(grille: Grille, anneau: list[list[float]]) -> list[list[float]]:
    points: list[tuple[float, float]] = []
    for lon, lat in anneau:
        x, z = grille.projection.km(lon, lat)
        if not points or math.dist((x, z), points[-1]) >= PAS_CONTOUR_KM:
            points.append((x, z))
    return [
        [
            round(grille.scene_x0 + (x - grille.x0_km) * grille.echelle, 3),
            round(grille.scene_z0 + (z - grille.z0_km) * grille.echelle, 3),
        ]
        for x, z in points
    ]


# Les couches du verdict passent de coordonnées à des cases de la carte ; hors carte, elles tombent
def _verdict_sur_cases(
    grilles: list[Grille], verdict_adresse: dict[str, Any] | None, departement: str | None
) -> dict[str, Any] | None:
    if not verdict_adresse or "couches" not in verdict_adresse:
        return verdict_adresse
    couches: dict[str, list[dict[str, Any]]] = {}
    for genre, elements in verdict_adresse["couches"].items():
        couches[genre] = []
        for e in elements:
            # Le pôle de fret le plus proche est souvent dans un autre département
            borne = genre != "acces" or e["t"] == "autoroute"
            case = reperer(grilles, e["lon"], e["lat"], departement, borne)
            if case:
                couches[genre].append(
                    {k: v for k, v in e.items() if k not in ("lat", "lon")} | {"case": case}
                )
    resultat = {**verdict_adresse, "couches": couches}
    if bassin := verdict_adresse.get("bassin"):
        grille = grilles[_indice_grille(grilles, departement)]
        contours = [_contour_scene(grille, anneau) for anneau in bassin["contour"]]
        resultat["bassin"] = {**bassin, "contour": [c for c in contours if len(c) > 2]}
    return resultat


# Les adresses suivantes (deux au plus dans l'application, six avec `compare`) voyagent dans la
# première, sous `autres` : la page générée garde une seule ligne à remplacer
def construire_adresse(
    grilles: list[Grille],
    territoire: Territoire | None,
    verdict_adresse: dict[str, Any] | None = None,
    autres: list[Seconde] | None = None,
) -> dict[str, Any] | None:
    if territoire is None:
        return None
    adresse = {
        "libelle": territoire.adresse,
        "commune": territoire.commune,
        "departement": territoire.code_departement,
        "case": reperer(
            grilles, territoire.longitude, territoire.latitude, territoire.code_departement
        ),
        "verdict": _verdict_sur_cases(grilles, verdict_adresse, territoire.code_departement),
    }
    if autres:
        adresse["autres"] = [construire_adresse(grilles, *autre) for autre in autres]
    return adresse


# `</` échappé : un nom contenant `</script>` ne doit pas fermer la balise
def _json(valeur: Any) -> str:
    return json.dumps(valeur, ensure_ascii=False, default=str).replace("</", "<\\/")


# Un import entre fichiers ne marche pas en file:// : la page finale ne fait qu'un
def gabarit(ajouts: dict[str, str] | None = None) -> str:
    def lire(nom: str) -> str:
        return (PAGE / nom).read_text(encoding="utf-8")

    html = GABARIT.read_text(encoding="utf-8")
    for marqueur in MARQUEURS_VITRINE:
        html = html.replace(marqueur, (ajouts or {}).get(marqueur, ""))
    html = html.replace(MARQUEUR_STYLES, lire("styles.css"))
    html = html.replace(MARQUEUR_MODULES, "\n".join(lire(f"{nom}.js") for nom in MODULES_PAGE))
    return html.replace(MARQUEUR_AMORCE, lire("amorce.js"))


def modele_compresse() -> bytes:
    return gzip.compress(MODELES.read_bytes(), mtime=0)


def sons_en_json(exclus: frozenset[str] = frozenset()) -> str:
    fichiers = (p for p in sorted(SONS.glob("*.mp3")) if p.stem not in exclus)
    return json.dumps({p.stem: base64.b64encode(p.read_bytes()).decode() for p in fichiers})


# `embarquer=False` : le modèle et les sons restent hors de la page, qui les télécharge
def rendre_html(
    donnees: dict[str, Any], *, ajouts: dict[str, str] | None = None, embarquer: bool = True
) -> str:
    donnees = dict(donnees)
    adresse = donnees.pop("adresse", None)
    texte = _json(donnees)
    contrat_carte.verifier_donnees(texte)
    # En texte inerte : un module ES ne s'importe pas en file://, l'amorce en fait des URL blob:
    scripts = "\n".join(
        f'<script type="text/plain" id="{identifiant}">\n'
        f"{(VENDOR / nom).read_text(encoding='utf-8')}\n</script>"
        for identifiant, nom in MODULES.items()
    )
    if embarquer:
        glb = base64.b64encode(modele_compresse()).decode()
        scripts += f'\n<script type="text/plain" id="glb">{glb}</script>'
        scripts += f'\n<script type="text/plain" id="sons">{sons_en_json()}</script>'
    html = gabarit(ajouts).replace(MARQUEUR_SCRIPTS, scripts).replace(MARQUEUR_DONNEES, texte)
    html = html.replace(MARQUEUR_CHARTE, charte.css())
    return placer_adresse(html, adresse)


def placer_adresse(html: str, adresse: dict[str, Any] | None) -> str:
    texte = _json(adresse)
    contrat_carte.verifier_adresse(texte)
    html, remplacements = _LIGNE_ADRESSE.subn(lambda m: f"{m.group(1)}{texte};", html)
    if remplacements != 1:
        raise ValueError("ligne de l'adresse introuvable dans la carte")
    return html


def reprendre_adresse(ancienne: str, nouvelle: str) -> str:
    ligne = _LIGNE_ADRESSE.search(ancienne)
    if ligne is None:
        return nouvelle
    # Écrite par une version antérieure, elle peut ne plus convenir à la page : elle est retirée
    try:
        contrat_carte.verifier_adresse(ligne.group(2))
    except contrat_carte.ContratCarteError as error:
        logger.warning("adresse de la carte précédente abandonnée : %s", error)
        return nouvelle
    return _LIGNE_ADRESSE.sub(lambda _: ligne.group(0), nouvelle, count=1)


def _geojson(jeu: str, url: str, settings: Settings) -> Path | None:
    path = dernier_geojson(jeu, settings)
    if path is None:
        try:
            path = telecharger_geojson(jeu, url, settings=settings)
        except (httpx.HTTPError, RetryableStatusError) as error:
            logger.warning("%s indisponible : %s", jeu, error)
    return path


def _grilles(settings: Settings) -> list[Grille]:
    contours = _geojson(CONTOURS_JEU, settings.contours_url, settings)
    if contours is None:
        raise DiagnosticIndisponibleError("contours des departements introuvables (lancer refresh)")
    terres = _geojson(TERRES_JEU, settings.terres_url, settings)
    dates = tuple(p.stat().st_mtime_ns for p in (contours, terres) if p)
    return _grilles_lues(contours, terres, dates)


# Les dates des fichiers font partie de la clé : un fond retéléchargé refait les grilles.
# Le résultat est partagé entre les analyses : ne pas le modifier
@lru_cache(maxsize=1)
def _grilles_lues(contours: Path, terres: Path | None, dates: tuple[int, ...]) -> list[Grille]:
    return construire_grilles(
        lire_contours(contours), terres=lire_terres(terres) if terres else None
    )


# Sans les pays (hors ligne au premier lancement), la France reste seule : le reste suit au refresh
def _monde(grilles: list[Grille], settings: Settings) -> Monde | None:
    pays = _geojson(PAYS_JEU, settings.pays_url, settings)
    return construire_monde(lire_pays(pays), grilles) if pays else None


def chemin(settings: Settings, output: Path | None) -> Path:
    return output or Path(settings.reports_dir) / "carte.html"


def lire_donnees(settings: Settings, **adresse: Any) -> dict[str, Any]:
    gold = lire_donnees_gold(Path(settings.duckdb_path))
    grilles = _grilles(settings)
    try:
        altitudes = completer_altitudes(
            points_terrestres(grilles), settings=settings, run_id="carte"
        )
    except (httpx.HTTPError, RetryableStatusError) as error:
        logger.warning("relief incomplet, cases manquantes a plat : %s", error)
        altitudes = lire_altitudes(settings)
    return construire_donnees(
        grilles,
        altitudes,
        gold,
        monde=_monde(grilles, settings),
        **adresse,
    )


def generer_carte(
    *,
    settings: Settings | None = None,
    territoire: Territoire | None = None,
    verdict_adresse: dict[str, Any] | None = None,
    autres: list[Seconde] | None = None,
    output: Path | None = None,
) -> Path:
    settings = settings or get_settings()
    donnees = lire_donnees(
        settings, territoire=territoire, verdict_adresse=verdict_adresse, autres=autres
    )
    html = rendre_html(donnees)
    path = chemin(settings, output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


# Plus ancienne que le warehouse, le gabarit ou les contours, la carte est refaite
def carte_a_jour(path: Path, settings: Settings) -> bool:
    if not path.exists() or MARQUEUR_ADRESSE not in path.read_text(encoding="utf-8"):
        return False
    sources = [Path(settings.duckdb_path), GABARIT, *PAGE.iterdir(), MODELES, *SONS.glob("*.mp3")]
    sources += (VENDOR / nom for nom in MODULES.values())
    sources += [Path(charte.__file__), *(charte.police(f, g) for f, g in charte.FICHIERS)]
    jeux = (CONTOURS_JEU, TERRES_JEU, PAYS_JEU)
    sources += [p for jeu in jeux if (p := dernier_geojson(jeu, settings))]
    date_carte = path.stat().st_mtime
    return all(not p.exists() or p.stat().st_mtime <= date_carte for p in sources)


# Carte à jour : seule l'épingle bouge ; sinon reconstruction complète
def mettre_a_jour_carte(
    *,
    settings: Settings | None = None,
    territoire: Territoire | None = None,
    verdict_adresse: dict[str, Any] | None = None,
    autres: list[Seconde] | None = None,
    output: Path | None = None,
) -> Path:
    settings = settings or get_settings()
    path = chemin(settings, output)
    if not carte_a_jour(path, settings):
        return generer_carte(
            settings=settings,
            territoire=territoire,
            verdict_adresse=verdict_adresse,
            autres=autres,
            output=path,
        )
    adresse = construire_adresse(_grilles(settings), territoire, verdict_adresse, autres)
    path.write_text(placer_adresse(path.read_text(encoding="utf-8"), adresse), encoding="utf-8")
    return path
