from __future__ import annotations

import csv
import gzip
import io
import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

import openpyxl
from pydantic import SecretStr
from pytest_httpx import HTTPXMock

from ingestion import datasets as jeux
from ingestion import extract_diplomes_ue, extract_mobilite, extract_production, extract_sitadel
from ingestion import extract_enedis as enedis
from ingestion import extract_main_oeuvre as main_oeuvre
from ingestion import extract_rte as rte
from ingestion import extract_voisins as voisins
from ingestion.config import Settings
from ingestion.datasets import DatasetSpec
from ingestion.extract_dvf import lire_mutations
from ingestion.extract_edf_sei import telecharger_production
from ingestion.extract_fret import lire_chantiers, lire_ports, telecharger_aeroports
from ingestion.extract_friches import lire_friches
from ingestion.extract_gaspar import lire_export, lire_plans
from ingestion.extract_omi import lire_quotations
from ingestion.extract_reseaux_chaleur import telecharger_reseaux_chaleur
from ingestion.extract_sismique import lire_page as lire_zonage
from ingestion.extract_tissu import telecharger_tissu, telecharger_zones_emploi
from ingestion.extract_zre import lire_zones

Lignes = list[dict[str, Any]]
Lecture = Callable[[HTTPXMock, Settings], Lignes]


# `attendu` : toutes les lignes, réduites aux colonnes qu'un piège du format fausserait
@dataclass(frozen=True, slots=True)
class Source:
    nom: str
    spec: DatasetSpec
    lire: Lecture
    attendu: Lignes


def _lu(lecteur: Callable[..., Lignes], *contenus: Any) -> Lecture:
    return lambda _mock, _settings: lecteur(*contenus)


def repondre(httpx_mock: HTTPXMock, *contenus: Any) -> None:
    for contenu in contenus:
        if isinstance(contenu, bytes):
            httpx_mock.add_response(content=contenu)
        else:
            httpx_mock.add_response(json=contenu)


# Les réponses sont servies dans l'ordre des requêtes
def _recu(telecharger: Callable[..., Lignes], *contenus: Any) -> Lecture:
    def lire(httpx_mock: HTTPXMock, settings: Settings) -> Lignes:
        repondre(httpx_mock, *contenus)
        return telecharger(settings=settings)

    return lire


def _voisin(lecteur: Callable[..., Lignes], *contenus: Any) -> Lecture:
    def lire(httpx_mock: HTTPXMock, settings: Settings) -> Lignes:
        repondre(httpx_mock, *contenus)
        return lecteur(voisins._Acces(settings))

    return lire


def _texte(*lignes: str, encodage: str = "utf-8-sig") -> bytes:
    return "\n".join([*lignes, ""]).encode(encodage)


def zippe(**fichiers: str | bytes) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        for nom, contenu in fichiers.items():
            archive.writestr(nom, contenu)
    return tampon.getvalue()


def classeur(**feuilles: list[list[Any]]) -> bytes:
    livre = openpyxl.Workbook()
    livre.remove(livre.active)
    for nom, lignes in feuilles.items():
        feuille = livre.create_sheet(nom)
        for ligne in lignes:
            feuille.append(ligne)
    tampon = io.BytesIO()
    livre.save(tampon)
    return tampon.getvalue()


# --- Énergie ---------------------------------------------------------------------------------

JETON = {"access_token": "jeton", "expires_in": 7200}


def reglages_rte(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "rte_client_id": "client-test",
            "rte_client_secret": SecretStr("secret-test"),
            "ecowatt_client_id": "eco-test",
            "ecowatt_client_secret": SecretStr("eco-secret"),
        }
    )


# L'API publie du plus récent au plus ancien
def calendrier_tempo(**couleurs: str) -> dict[str, Any]:
    valeurs = [
        {"start_date": f"2026-09-{jour[1:]}T00:00:00+02:00", "value": couleur}
        for jour, couleur in reversed(couleurs.items())
    ]
    return {"tempo_like_calendars": {"values": valeurs}}


def _tempo(httpx_mock: HTTPXMock, settings: Settings) -> Lignes:
    repondre(httpx_mock, JETON, calendrier_tempo(j01="BLUE", j02="PURPLE", j03="RED"))
    with rte.RteTempoClient(reglages_rte(settings)) as client:
        return client.fetch_calendar(rte.DayRange.month(2026, 9), today=date(2026, 10, 3))


def _ecowatt(httpx_mock: HTTPXMock, settings: Settings) -> Lignes:
    def jour(quand: str, niveau: int, *heures: int) -> dict[str, Any]:
        valeurs = [{"pas": pas, "hvalue": h} for pas, h in enumerate(heures)]
        return {"jour": quand, "dvalue": niveau, "message": "Signal", "values": valeurs}

    signaux = [
        jour("2026-10-30T00:00:00+01:00", 2, 1, 2, 3),
        jour("2026-10-29T00:00:00+01:00", 1),
        jour("2026-10-31T00:00:00+01:00", 9),
    ]
    repondre(httpx_mock, JETON, {"signals": signaux})
    with rte.RteEcowattClient(reglages_rte(settings)) as client:
        return client.fetch_signaux()


ENTETE_ENTREPRISES = "Année,Code commune,Tri,IRIS,Adresse,Sites,Conso,Grand secteur,NAF"
ENTETE_PROFILS = "Horodate,Région,Profil,Secteur,Points,Courbe,Indice"
ENTETE_SECTEURS = "Année,Commune,Secteur,NAF,Sites,Conso"

ENERGIE = [
    Source(
        "tempo", jeux.RTE_TEMPO, _tempo,
        # Une couleur inconnue ne devient pas un jour
        [
            {"date_heure": "2026-09-01T00:00:00+02:00", "couleur": "BLUE"},
            {"date_heure": "2026-09-03T00:00:00+02:00", "couleur": "RED"},
        ],
    ),
    Source(
        "ecowatt", jeux.RTE_ECOWATT, _ecowatt,
        [
            {"date_heure": "2026-10-29T00:00:00+01:00", "niveau": 1, "heures_en_alerte": 0},
            {"date_heure": "2026-10-30T00:00:00+01:00", "niveau": 2, "heures_en_alerte": 2},
        ],
    ),
    Source(
        "edf-sei", jeux.EDF_SEI_PRODUCTION,
        _recu(
            telecharger_production,
            _texte(
                "territoire;statut;date_heure;production_totale_mw;thermique_mw;bagasse_charbon_mw",
                "Corse;Validé;2019-01-01T00:00:00+00:00;339.88;139.89;",
                # Heure sans secondes, selon les années
                "Réunion;Estimé;2024-01-01T00:00+00:00;500.0;200.0;150.5",
            ),
        ),
        [
            {"date_heure": "2019-01-01T00:00:00+00:00", "thermique_mw": 139.89,
             "bagasse_charbon_mw": None, "eolien_mw": None},
            {"date_heure": "2024-01-01T00:00:00+00:00", "thermique_mw": 200,
             "bagasse_charbon_mw": 150.5, "eolien_mw": None},
        ],
    ),
    Source(
        "enedis-entreprises", jeux.ENEDIS_CONSO_ENTREPRISES,
        _lu(enedis.lire_page, _texte(ENTETE_ENTREPRISES, "2025,69123,4,691230102,,1,5.0,INCONNU,")),
        [{"annee": "2025", "code_commune": "69123", "adresse": None, "code_secteur_naf2": None,
          "consommation_annuelle_totale_de_ladresse_mwh": "5.0"}],
    ),
    Source(
        "enedis-secteurs", jeux.ENEDIS_CONSO_SECTEURS,
        _recu(
            enedis.telecharger_conso_secteurs,
            _texte(
                ENTETE_SECTEURS, "2016,59183,INDUSTRIE,,4,812.5", "2025,59183,TERTIAIRE,52,28,9"
            ),
        ),
        # Avant 2018, pas de détail NAF : la clé reste remplie
        [
            {"annee": "2016", "code_secteur_naf2": "00", "conso_totale_mwh": "812.5"},
            {"annee": "2025", "code_secteur_naf2": "52", "conso_totale_mwh": "9"},
        ],
    ),
    Source(
        "enedis-profils", jeux.PROFILS_CHARGE_SUP36,
        _lu(
            enedis.lire_page_profils,
            _texte(
                ENTETE_PROFILS,
                "2026-06-30T23:30:00+02:00,11,ENT3 (+ ENT4 + ENT5),S2: Industrie,1799,99878,98",
                "2026-06-30T23:00:00+02:00,11,ENT1 (+ ENT2),S3: Tertiaire,12,,S",
            ),
        ),
        [
            {"date_heure": "2026-06-30T21:30:00+00:00", "profil": "ENT3", "secteur": "S2",
             "courbe_moyenne_wh": 99878},
            {"date_heure": "2026-06-30T21:00:00+00:00", "profil": "ENT1", "secteur": "S3",
             "courbe_moyenne_wh": None},
        ],
    ),
    Source(
        "enedis-continuite", jeux.CONTINUITE_ALIMENTATION,
        _recu(
            enedis.telecharger_continuite,
            {"schema": [{"key": "aaa2024"}, {"key": "ndeg_departement"}, {"key": "aaa2023"}]},
            _texte('"N° Département","aaa2023","aaa2024"', '"01",0.59,', '"69",1.5,2.25'),
        ),
        # Une année non publiée reste absente, jamais à zéro
        [
            {"code_departement": "01", "annee": "2023", "part_mal_alimentes_pct": 0.59},
            {"code_departement": "69", "annee": "2023", "part_mal_alimentes_pct": 1.5},
            {"code_departement": "69", "annee": "2024", "part_mal_alimentes_pct": 2.25},
        ],
    ),
    Source(
        "sites-production", jeux.SITES_PRODUCTION,
        _recu(
            extract_production.telecharger_sites,
            [{"code_commune": "59273", "commune": "Gravelines", "code_departement": "59",
              "filiere": "Nucléaire", "puissance_kw": 5_460_000.0, "energie_kwh": 31_000_000_000,
              "nb_installations": 6}],
        ),
        [{"puissance_mw": 5_460, "energie_gwh": 31_000, "nb_installations": 6}],
    ),
]  # fmt: skip


# --- Risques, eau, chaleur -------------------------------------------------------------------

ENTETE_RISQUES = "cod_commune;lib_commune;lib_risque;num_risque"
ENTETE_PLANS = (
    "CODE MODELE;CODE PROCEDURE;LIBELLE PROCEDURE;CODE INSEE COMMUNE;CODE RISQUE 1;"
    "LIBELLE RISQUE 1;CODE RISQUE 2;LIBELLE RISQUE 2;CODE RISQUE 3;LIBELLE RISQUE 3;"
    "PRESCRIPTION;APPROBATION;LIBELLE ETAT;LIBELLE SOUS-ETAT"
)
PLAN = "PPRN-I;P1;PPRI de Lyon ;69123;10;Naturel;11;Inondation;112;Par une crue lente;2004-01-07;"
GASPAR = zippe(
    **{
        "ddrm_risq_gaspar_2026-04-01.csv": _texte(ENTETE_RISQUES, "91161;Chilly;Séisme;13"),
        "ddrm_risq_gaspar_2026-10-05.csv": _texte(
            ENTETE_RISQUES, "91161;Chilly-Mazarin;Inondation;11", "2A004;Ajaccio;Feu de forêt;16"
        ),
        "pprn_gaspar_2026-04-01.csv": _texte(ENTETE_PLANS),
        "pprn_gaspar_2026-10-05.csv": _texte(
            ENTETE_PLANS,
            f"{PLAN}2009-03-02;Opposable;Approuvé",
            # Même commune, procédure et aléa : la dernière ligne publiée l'emporte
            f"{PLAN}2010-01-01;Opposable;Approuvé",
        ),
        "pprt_gaspar_2026-10-05.csv": _texte(
            ENTETE_PLANS,
            "PPRT;T1;PPRT Total;69152;20;Technologique;21;Risque industriel;;;2015-04-21;;"
            "Prescrit;Prorogé",
        ),
    }
)

CARRE = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}
DEUX_POLYGONES = {
    "type": "MultiPolygon",
    "coordinates": [
        [[[10.123456, 40], [11, 40], [11, 41], [10.123456, 40]]],
        [[[12, 42], [13, 42], [13, 43.987654], [12, 42]]],
    ],
}


def zone_sismique(gid: str, zone: str, geometrie: dict[str, Any] = CARRE) -> dict[str, Any]:
    proprietes = {"gid": gid, "type_zone": zone[0], "zone_sismicite": zone}
    return {"type": "Feature", "properties": proprietes, "geometry": geometrie}


def zone_repartition(gid: int, nom: str | None, type_zre: str) -> dict[str, Any]:
    return {
        "type": "Feature",
        "properties": {
            "gid": gid,
            "CodeNatZone": f"0300{gid}",
            "TypeZone": "ZRE",
            "NomZone": nom,
            "StZone": "Validé",
            "TypeZRE": type_zre,
        },
        # Le Sandre publie parfois une troisième coordonnée : elle est ignorée
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[2.0, 48.0, 0], [3.0, 48.0, 0], [3.0, 49.0, 0], [2.0, 48.0, 0]]],
        },
    }


def _reseau(nom: str | None, x: float, y: float, **proprietes: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "properties": {"nom_reseau": nom, **proprietes},
        "geometry": {"type": "MultiLineString", "coordinates": [[[x, y]]]},
    }


# Pièges constatés : tracés en Lambert-93, réseaux sans identifiant, deux entités du même nom, des
# sommets à quelques mètres et des coordonnées hors de France
CHALEUR = zippe(
    **{
        "reseaux_de_chaleur.geojson": json.dumps(
            {
                "features": [
                    _reseau("Centre", 0, 0)
                    | {
                        "properties": {
                            "Identifiant reseau": "0301C", "nom_reseau": "Centre",
                            "Taux EnR&R": 61.2, "reseaux classes": True, "departement": "Allier",
                        },
                        "geometry": {
                            "type": "MultiLineString",
                            "coordinates": [[[700_000 + 30 * k, 6_600_000] for k in range(11)]],
                        },
                    },
                    _reseau("Avignon", 700_000, 6_610_000),
                    _reseau("Avignon", 700_000, 6_620_000),
                    _reseau("Hors de France", -1_022_531, 120),
                    {"type": "Feature", "properties": {"nom_reseau": None}, "geometry": None},
                ]
            }
        ),
        "reseaux_de_chaleur_sans_traces.geojson": json.dumps(
            {
                "features": [
                    _reseau("Bourg", 0, 0)
                    | {"geometry": {"type": "Point", "coordinates": [700_000, 6_630_000]}}
                ]
            }
        ),
    }
)  # fmt: skip

CENTRE = {"reseau_id": "0301C", "a_trace": "oui", "classe": "oui", "taux_enr_pct": 61.2}

RISQUES = [
    Source(
        "gaspar-risques", jeux.GASPAR_RISQUES, _lu(lire_export, GASPAR),
        [
            {"code_commune": "91161", "num_risque": "11", "millesime": "2026-10-05"},
            {"code_commune": "2A004", "num_risque": "16", "millesime": "2026-10-05"},
        ],
    ),
    Source(
        "gaspar-plans", jeux.GASPAR_PLANS, _lu(lire_plans, GASPAR),
        [
            {"type_plan": "PPRN", "code_procedure": "P1", "code_risque": "112",
             "date_approbation": "2010-01-01", "libelle_plan": "PPRI de Lyon"},
            {"type_plan": "PPRT", "code_procedure": "T1", "code_risque": "21",
             "date_approbation": None, "sous_etat": "Prorogé"},
        ],
    ),
    Source(
        "zonage-sismique", jeux.ZONAGE_SISMIQUE,
        _lu(
            lire_zonage,
            {"features": [zone_sismique("7", "3 - MODEREE"),
                          zone_sismique("8", "5 - FORTE", DEUX_POLYGONES)]},
        ),
        [
            {"gid": "7", "zone_sismicite": "3", "lon_min": 0, "lat_max": 2},
            {"gid": "8", "zone_sismicite": "5", "lon_min": 10.12346, "lat_max": 43.98765},
        ],
    ),
    Source(
        "zones-repartition-eaux", jeux.ZONES_REPARTITION_EAUX,
        _lu(lire_zones, {"features": [zone_repartition(7, None, "ZRESout")]}),
        [{"type_zre": "ZRESout", "nom_zone": "", "lon_min": 2, "lat_max": 49,
          "geometrie": "[[[[2.0,48.0],[3.0,48.0],[3.0,49.0],[2.0,48.0]]]]"}],
    ),
    Source(
        "reseaux-chaleur", jeux.RESEAUX_CHALEUR,
        _recu(
            telecharger_reseaux_chaleur,
            {"resources": [
                {"url": "https://fcu.test/ancienne.zip", "last_modified": "2026-09-14T10:31:22"},
                {"url": "https://fcu.test/notice.xlsx", "last_modified": "2026-11-01T00:00:00"},
                {"url": "https://fcu.test/recente.zip", "last_modified": "2026-10-16T13:01:06"},
            ]},
            CHALEUR,
        ),
        # Sommets à 0, 120, 240 et 300 m ; l'origine du Lambert-93 est à 46,5° N et 3° E
        [
            CENTRE | {"rang": "1", "latitude": 46.5, "longitude": 3.0},
            *(CENTRE | {"rang": str(rang)} for rang in (2, 3, 4)),
            {"reseau_id": "sans-id:Avignon", "rang": "1", "a_trace": "oui"},
            {"reseau_id": "sans-id:Avignon", "rang": "2", "a_trace": "oui"},
            {"reseau_id": "sans-id:Bourg", "rang": "1", "a_trace": "non"},
        ],
    ),
]  # fmt: skip


# --- Transport -------------------------------------------------------------------------------

AEROPORTS_EN_TETE = (
    "ANMOIS;APT;APT_NOM;APT_ZON;APT_PEQ;APT_PAX_dep;APT_PAX_arr;APT_PAX_tr;"
    "APT_FRP_dep;APT_FRP_arr;APT_NMVT_mxt;APT_NMVT_cgo"
)
IRVE = (
    b"consolidated_latitude,consolidated_longitude,puissance_nominale,code_insee_commune\n"
    b"45.75,4.85,22,69123\n45.75,4.85,150,69123\n45.75,4.85,150000,69123\n,,22,69123\n"
)
ENTETE_TRAFIC = "route;xD;yD;xF;yF;TMJA;anneeMesureTrafic;concessionPrD;ratio_PL\n"
TRAFIC_RECENT = ENTETE_TRAFIC + "A0001;700000;6600000;701000;6600000;9000;2024;C;10\n"
TRAFIC_ANCIEN = ENTETE_TRAFIC + (
    "A0001;700000;6600000;701000;6600000;1;2019;C;\n"
    "A0001;710000;6600000;711000;6600000;3000;2019;N;\n"
    "N0007;652000,5;6862000;653000;6862000;5000;2019;N;8,5\n"
    "N0008;652000;6862000;653000;6862000;;2019;N;\n"
)

TRANSPORT = [
    Source(
        "ports", jeux.PORTS_FRET,
        _lu(
            lire_ports,
            _texte(
                '"LOCODE_PORT";"PORT";"FACADE";"STATUT";"MOUV";"ANNEE";"TONNAGE_TOT";"MAR_TOT"'
                ';"EVP_TOT"',
                '"FR001";"HAROPA";"MAN";"GPM";"Entree";"2025";50000000;46000000;1600000',
                '"FR001";"HAROPA";"MAN";"GPM";"Sortie";"2025";34000000;32000000;1600000',
                encodage="utf-8",
            ),
        ),
        # Marchandises hors tare, séparées du tonnage total qui compte camions et conteneurs
        [{"locode": "FR001", "marchandises_t": 78e6, "tonnage_total_t": 84e6,
          "conteneurs_evp": 3.2e6}],
    ),
    Source(
        "aeroports", jeux.AEROPORTS_FRET,
        _recu(
            telecharger_aeroports,
            {"resources": [
                {"title": "Notice_ASP_serie_APT.pdf", "url": "https://dgac.test/n.pdf"},
                {"title": "ASP_LSN_1990_2025.zip", "url": "https://dgac.test/lsn.zip"},
                {"title": "ASP_APT_1990_2025.zip", "url": "https://dgac.test/apt.zip"},
            ]},
            zippe(**{
                "ASP_APT_2025.csv": _texte(
                    AEROPORTS_EN_TETE,
                    "202501;LFPG;PARIS-CHARLES DE GAULLE;MT;1;1;1;0;80000,5;77000;100;3300",
                    "202502;LFPG;PARIS-CHARLES DE GAULLE;MT;1;1;1;0;79000;78000,5;100;3400",
                ),
                "LISEZMOI.txt": "ignoré",
            }),
        ),
        # Deux mois sur douze : l'année se dit incomplète
        [{"code_oaci": "LFPG", "annee": "2025", "fret_t": 314_001, "vols_cargo": 6_700,
          "nb_mois": 2}],
    ),
    Source(
        "chantiers-rail-route", jeux.CHANTIERS_RAIL_ROUTE,
        _lu(
            lire_chantiers,
            _texte(
                "Nom du chantier;Adresse 1;CP;Latitude;Longitude;VILLE;N°;"
                "Longueur apte à la manutention (ml);Nom de la cour;Manutention 2021",
                "AVIGNON COURTINE;Chemin;84000;43.939732;4.792701;AVIGNON;116;277;116/120;Grue(s)",
                "AVIGNON COURTINE;Chemin;84000;43.939732;4.792701;AVIGNON;120;285;;1 Portique",
            ),
        ),
        [{"chantier": "AVIGNON COURTINE", "longueur_m": 562, "manutention": "1 Portique, Grue(s)",
          "latitude": 43.939732, "longitude": 4.792701}],
    ),
    Source(
        "bornes", jeux.BORNES_RECHARGE, _recu(extract_mobilite.telecharger_bornes, IRVE),
        # Une puissance saisie en watts est ignorée, le point de charge reste compté
        [{"nb_pdc": 3, "nb_pdc_rapides": 1, "puissance_kw": 172}],
    ),
    Source(
        "trafic", jeux.TRAFIC_ROUTIER,
        _recu(
            extract_mobilite.telecharger_trafic,
            TRAFIC_RECENT.encode("latin-1"), TRAFIC_ANCIEN.encode("latin-1"),
        ),
        # L'ancien comptage ne complète que les sections non concédées
        [
            {"route": "A0001", "annee": 2024, "tmja": 9_000, "latitude_debut": 46.5,
             "longitude_debut": 3.0},
            {"route": "A0001", "annee": 2019, "tmja": 3_000},
            {"route": "N0007", "annee": 2019, "tmja": 5_000, "part_poids_lourds_pct": 8.5},
        ],
    ),
]  # fmt: skip


# --- Foncier ---------------------------------------------------------------------------------

DVF_EN_TETE = (
    "id_mutation,date_mutation,numero_disposition,nature_mutation,valeur_fonciere,"
    "code_commune,code_departement,type_local,surface_reelle_bati,longitude,latitude"
)
ACTIVITE = "Local industriel. commercial ou assimilé"
DVF = _texte(
    DVF_EN_TETE,
    f"1,2025-01-07,000001,Vente,250000,69123,69,{ACTIVITE},60,4.85,45.75",
    f"1,2025-01-07,000001,Vente,250000,69123,69,{ACTIVITE},40,4.85,45.75",
    "1,2025-01-07,000001,Vente,250000,69123,69,Dépendance,,4.85,45.75",
    f"2,2025-01-07,000001,Vente,100,69123,69,{ACTIVITE},50,4.8,45.7",
    "2,2025-01-07,000001,Vente,100,69123,69,Maison,90,4.8,45.7",
    f"3,2025-01-08,000001,Echange,100,69123,69,{ACTIVITE},50,4.8,45.7",
    "4,2025-01-09,000001,Vente,100,69123,69,Appartement,50,4.8,45.7",
    encodage="utf-8",
)

URL_DVF = "https://dvf.test/{annee}/full.csv.gz"


# Une vente d'un local d'activité : son numéro et sa date
def ventes_dvf(debut: str) -> bytes:
    vente = f"{debut},000001,Vente,100000,01053,01,{ACTIVITE},50,5.2,46.2"
    return gzip.compress(_texte(DVF_EN_TETE, vente, encodage="utf-8"))


ENTETE_FRICHES = (
    '"site_id";"site_nom";"site_type";"site_statut";"site_reconv_type";"site_actu_date";'
    '"comm_insee";"comm_nom";"bati_surface";"unite_fonciere_surface";"proprio_type";'
    '"sol_pollution_existe";"urba_zone_type";"geompoint"\n'
)
FRICHE = '"{}";"{}";"inconnu";"friche sans projet";NA;NA;"01001";"Étrez";NA;38601;NA;NA;NA;{}\n'
# Constaté en réel : des lignes en UTF-8 et d'autres en Windows-1252 dans le même fichier
FRICHES = (
    ENTETE_FRICHES.encode()
    + FRICHE.format("A", "Découflé", '"POINT (1.33 49.5)"').encode("utf-8")
    + FRICHE.format("B", "Dépôt", '"POINT (5 46)"').encode("cp1252")
    + FRICHE.format("C", "Sans point", "NA").encode("utf-8")
)

ENTETE_PERMIS = (
    '"COMM";"TYPE_DAU";"NUM_DAU";"ETAT_DAU";"DATE_REELLE_AUTORISATION";"DATE_REELLE_DOC";'
    '"DATE_REELLE_DAACT";"SURF_IND_CREEE";"SURF_ENT_CREEE"'
)
PERMIS_MIXTE = '"01004";"PC";"00100419A1027";5;"2019-11-29";"2022-11-03";;2125;300'
PERMIS_ENTREPOT = '"59183";"PC";"05918324A0004";2;"2024-12-16";;;0;234070'
SURFACES = _texte(
    '"ANNEE";"COMM";"DESTINATION";"SDP_AUT";"SDP_COM"',
    '"2025";"59183";"Autres activites - industrie";894;',
    '"2024";"59183";"Autres activites - industrie";7964;12466',
    '"2024";"59183";"Autres activites - entrepot";925;2159',
    '"2012";"59183";"Autres activites - entrepot";0;0',
)
OMI = """Quotazioni Immobiliari : Valori di Mercato - Semestre 2026/1
Comune_amm;Comune_descrizione;Sez;Zona;Cod_Tip;Descr_Tipologia;Stato;Stato_prev;Compr_min;Compr_max;Sup_NL_compr;Loc_min;Loc_max;Sup_NL_loc;
F205;MILANO; ;B12;6;Uffici;NORMALE;P;5400;7400;L;25,5;35;L;
F205;MILANO; ;B12;6;Uffici;OTTIMO; ;9200;12800;L;;;;
F205;MILANO; ;B12;20;Abitazioni civili;NORMALE;P;8700;11400;L;26;35;L;
"""


def archive_omi(nom: str = "QI_1_1_20261_VALORI.csv") -> bytes:
    return zippe(**{nom: OMI.encode("latin-1")})


# Semestres publiés, accusé de la demande, fichier prêt, fichier
REPONSES_OMI = [
    [{"key": 20252}, {"key": 20261}],
    11149,
    [{"progrRich": 77, "statoDettRich": 2}],
    archive_omi(),
]

FONCIER = [
    Source(
        "dvf", jeux.VENTES_LOCAUX,
        _lu(lambda: lire_mutations(csv.DictReader(io.StringIO(DVF.decode())))),
        # Échange et vente sans local d'activité écartés ; un logement dans le lot reste compté
        [
            {"id_mutation": "1", "valeur_fonciere": 250_000, "surface_bati_m2": 100,
             "nb_locaux_activite": 2, "nb_locaux_habitation": 0},
            {"id_mutation": "2", "valeur_fonciere": 100, "surface_bati_m2": 50,
             "nb_locaux_activite": 1, "nb_locaux_habitation": 1},
        ],
    ),
    Source(
        "friches", jeux.FRICHES, _lu(lire_friches, FRICHES),
        [
            {"site_nom": "Découflé", "comm_nom": "Étrez", "longitude": 1.33, "latitude": 49.5,
             "unite_fonciere_surface_m2": 38_601, "bati_surface_m2": None},
            {"site_nom": "Dépôt", "comm_nom": "Étrez", "longitude": 5, "latitude": 46,
             "unite_fonciere_surface_m2": 38_601, "bati_surface_m2": None},
        ],
    ),
    Source(
        "permis", jeux.PERMIS_ACTIVITE,
        _recu(
            extract_sitadel.telecharger_permis,
            _texte(ENTETE_PERMIS, PERMIS_MIXTE),
            _texte(ENTETE_PERMIS, PERMIS_MIXTE, PERMIS_ENTREPOT),
        ),
        # Un permis mixte sort des deux requêtes et ne compte qu'une fois
        [
            {"numero": "00100419A1027", "code_commune": "01004", "surface_industrie_m2": 2_125,
             "surface_entrepot_m2": 300, "date_ouverture_chantier": "2022-11-03",
             "date_achevement": None},
            {"numero": "05918324A0004", "code_commune": "59183", "surface_entrepot_m2": 234_070},
        ],
    ),
    Source(
        "surfaces", jeux.SURFACES_ACTIVITE_COMMUNE,
        _recu(extract_sitadel.telecharger_surfaces, SURFACES),
        # Chantiers de la dernière année pas encore publiés : colonne vide
        [
            {"annee": "2025", "surface_non_commencee_m2": 894, "surface_commencee_m2": 0},
            {"annee": "2024", "surface_non_commencee_m2": 8_889, "surface_commencee_m2": 14_625},
        ],
    ),
    Source(
        "mouvements-communes", jeux.MOUVEMENTS_COMMUNES,
        _recu(
            extract_sitadel.telecharger_mouvements,
            _texte(
                '"MOD","DATE_EFF","TYPECOM_AV","COM_AV","TYPECOM_AP","COM_AP"',
                '"32","2016-01-01","COM","53014","COM","53062"',
                # Rétablissement, commune nouvelle vers elle-même, commune devenue déléguée
                '"21","2014-01-01","COM","89344","COM","89326"',
                '"32","2016-01-01","COM","53062","COM","53062"',
                '"32","2016-01-01","COM","53014","COMD","53014"',
            ),
        ),
        [{"code_avant": "53014", "code_apres": "53062"}],
    ),
    Source(
        "omi", jeux.OMI_PRIX_LOCAUX, _lu(lire_quotations, archive_omi(), "2026-S1"),
        [
            {"code_cadastral": "F205", "zone": "B12", "etat_dominant": "P",
             "vente_min_eur_m2": 5_400, "loyer_min_eur_m2_mois": 25.5},
            {"code_cadastral": "F205", "zone": "B12", "etat_dominant": "",
             "vente_min_eur_m2": 9_200, "loyer_min_eur_m2_mois": None},
        ],
    ),
]  # fmt: skip


# --- Main-d'œuvre et tissu économique --------------------------------------------------------

ENTETE_INSEE = (
    '"GEO";"GEO_OBJECT";"AGE";"SEX";"EDUC";"RP_MEASURE";"FREQ";"OBS_STATUS";"TIME_PERIOD";'
    '"OBS_VALUE"'
)


def _insee(*lignes: tuple[str, str, str, str, int, str]) -> bytes:
    corps = [
        f'"{geo}";"{objet}";"Y_GE15";"{sexe}";"{educ}";"POP";"A";"A";{annee};{valeur}'
        for geo, objet, sexe, educ, annee, valeur in lignes
    ]
    return zippe(**{"DS_data.csv": _texte(ENTETE_INSEE, *corps), "DS_metadata.csv": ""})


RECENSEMENT = _insee(
    ("91161", "COM", "_T", "500T702_RP", 2023, "5225.9"),
    ("91161", "COM", "_T", "300_RP", 2023, "2816.6"),
    # Valeur vide : comptée dans une autre catégorie
    ("91161", "COM", "_T", "350T351_RP", 2023, ""),
    ("91161", "COM", "_T", "_T", 2023, "14306.8"),
    # Autre sexe, autre maille, diplôme non retenu, millésime ancien
    ("91161", "COM", "F", "500T702_RP", 2023, "3000"),
    ("91161", "COM", "F", "_T", 2023, "7000"),
    ("75101", "ARM", "_T", "500T702_RP", 2023, "9000"),
    ("91161", "COM", "_T", "001T100_RP", 2023, "2545"),
    ("91161", "COM", "_T", "_T", 2017, "14000"),
    # Effectif total absent : pas de population inventée
    ("01001", "COM", "_T", "500T702_RP", 2017, "70"),
)

ENTETE_FLORES = (
    '"GEO";"GEO_OBJECT";"FREQ";"ACTIVITY";"NUMBER_EMPL";"LEGAL_FORM_WITH_PUBLIC";'
    '"FLORES_MEASURE";"OBS_STATUS";"TIME_PERIOD";"OBS_VALUE"'
)


def flores(*valeurs: tuple[str, str, str, str, str, str]) -> bytes:
    corps = [
        f'"{geo}";"{objet}";"A";"{secteur}";"{taille}";"1T9X7";"{mesure}";"A";"2024";{valeur}'
        for geo, objet, secteur, taille, mesure, valeur in valeurs
    ]
    return zippe(**{"DS_FLORES_A17_2024_data.csv": _texte(ENTETE_FLORES, *corps)})


# Reproduit les deux défauts du classeur de l'Insee : couleur invalide et dimension « A1 »
def classeur_zones_emploi() -> bytes:
    sain = classeur(
        Composition_communale=[
            ["Zones d'emploi 2020"],
            ["Code géographique communal"],
            ["CODGEO", "LIBGEO", "ZE2020", "LIBZE2020"],
            ["01001", "L'Abergement-Clémenciat", "0051", "Alençon"],
        ]
    )
    with zipfile.ZipFile(io.BytesIO(sain)) as source:
        fichiers = {nom: source.read(nom) for nom in source.namelist()}
    styles, feuille = "xl/styles.xml", "xl/worksheets/sheet1.xml"
    fichiers[styles] = (
        fichiers[styles]
        .replace(b"<fonts", b'<fonts x="1"', 1)
        .replace(b"<color theme=", b'<color rgb="zz" theme=')
    )
    fichiers[feuille] = fichiers[feuille].replace(b'ref="A1:D4"', b'ref="A1"')
    return zippe(**{"ZE2020.xlsx": zippe(**fichiers)})


EMPLOI = [
    Source(
        "diplomes", jeux.DIPLOMES_COMMUNE, _recu(main_oeuvre.telecharger_diplomes, RECENSEMENT),
        [{"code_commune": "91161", "millesime": "2023", "nb_cap_bep": 2_816.6, "nb_bac": 0,
          "nb_superieur": 5_225.9, "nb_15_ans_plus": 14_306.8}],
    ),
    Source(
        "population", jeux.POPULATION_COMMUNE, _lu(main_oeuvre.lire_population, RECENSEMENT),
        [
            {"code_commune": "91161", "millesime": "2017", "nb_15_ans_plus": 14_000},
            {"code_commune": "91161", "millesime": "2023", "nb_15_ans_plus": 14_306.8},
        ],
    ),
    Source(
        "recrutements", jeux.RECRUTEMENTS_BMO,
        _lu(
            main_oeuvre.lire_recrutements,
            classeur(
                Description_des_variables=[["x"]],
                BMO_2026_open_data=[
                    ["annee", "Code métier BMO", "Nom métier BMO", "Dept", "met", "xmet", "smet"],
                    [2026, "G1X74", "Froid", "91", "100", "90", "0"],
                    [2026, "G1X74", "Froid", "91", "53", "58", "*"],
                    # Bassin sous secret : compté à part, jamais comme zéro
                    [2026, "G1X74", "Froid", "91", "*", "*", "*"],
                    [2026, "G1X74", "Froid", 1, "4", "1", "0"],
                    # Total national : ni département ni métier
                    [2026, "G1X74", "Froid", None, "157", "149", "0"],
                    [2026, None, "Ensemble", "91", "153", "148", "0"],
                ],
            ),
        ),
        [
            {"code_departement": "91", "projets": 153, "projets_difficiles": 148,
             "nb_bassins": 3, "nb_bassins_secrets": 1},
            {"code_departement": "01", "projets": 4, "projets_difficiles": 1,
             "nb_bassins": 1, "nb_bassins_secrets": 0},
        ],
    ),
    Source(
        "etudiants", jeux.ETUDIANTS_COMMUNE,
        _recu(
            main_oeuvre.telecharger_etudiants,
            _texte(
                "com_code;rentree;categorie_etablissement;etudiants",
                "69381;2025;Universités;100",
                "69387;2025;Écoles d'ingénieurs;40",
                "69387;2025;Lycées;",
                "69387;2024;Universités;999",
                "75105;2025;Écoles normales supérieures;5",
                "13201;2025;Lycées;7",
                # Campus à l'étranger et commune inconnue
                "99216;2025;Universités;2100",
                ";2025;Lycées;3",
            ),
        ),
        # Paris, Lyon et Marseille sont publiés par arrondissement
        [{"code_commune": "69123", "rentree": "2025", "universites": 100, "ecoles": 40,
          "lycees": 0},
         {"code_commune": "75056", "rentree": "2025", "universites": 5, "ecoles": 0},
         {"code_commune": "13055", "rentree": "2025", "lycees": 7}],
    ),
    Source(
        "salaries", jeux.SALARIES_ACTIVITE_COMMUNE,
        _recu(
            main_oeuvre.telecharger_salaries,
            {"fields": [{"name": "code_commune"}, {"name": "effectifs_salaries_2019"}]},
            _texte(
                "code_commune;code_ape;effectifs_salaries_2018;effectifs_salaries_2019",
                "69381;2511Z;10;12",
                "69387;1071C;;3",
                "69387;5210B;;40",
                # Transport de voyageurs : ni industrie ni logistique
                "69387;4939A;500;500",
                "01001;3320A;0;",
            ),
        ),
        [
            {"code_commune": "69123", "annee": "2018", "salaries_industrie": 10,
             "salaries_logistique": 0},
            {"code_commune": "69123", "annee": "2019", "salaries_industrie": 15,
             "salaries_logistique": 40},
        ],
    ),
    Source(
        "tissu", jeux.TISSU_ECONOMIQUE,
        _recu(
            telecharger_tissu,
            flores(
                ("59183", "COM", "JZ", "_T", "UNIT_LOC", "34.0"),
                ("59183", "COM", "JZ", "_T", "EMPL3112", "224.0"),
                ("F", "FRANCE", "_T", "_T", "UNIT_LOC", "9.0"),
                # Tranche d'effectif, autre maille, métropole seule, secteur vide
                ("59183", "COM", "JZ", "E10T19", "UNIT_LOC", "3.0"),
                ("59", "DEP", "JZ", "_T", "UNIT_LOC", "900.0"),
                ("FM", "FRANCE", "_T", "_T", "UNIT_LOC", "8.0"),
                ("59183", "COM", "C2", "_T", "UNIT_LOC", "0.0"),
                # Secret statistique : un secteur égal au total n'apprend rien, seul le total reste
                ("15031", "COM", "_T", "_T", "UNIT_LOC", "12.0"),
                ("15031", "COM", "GZ", "_T", "UNIT_LOC", "12.0"),
                ("15031", "COM", "C1", "_T", "UNIT_LOC", ""),
            ),
        ),
        [
            {"maille": "commune", "code_zone": "59183", "code_secteur": "JZ",
             "nb_etablissements": 34, "nb_salaries": 224},
            {"maille": "france", "code_zone": "F", "code_secteur": "_T",
             "nb_etablissements": 9, "nb_salaries": 0},
            {"maille": "commune", "code_zone": "15031", "code_secteur": "_T",
             "nb_etablissements": 12, "nb_salaries": 0},
        ],
    ),
    Source(
        "zones-emploi", jeux.ZONES_EMPLOI, _recu(telecharger_zones_emploi, classeur_zones_emploi()),
        [{"code_commune": "01001", "code_zone_emploi": "0051", "libelle_zone_emploi": "Alençon"}],
    ),
    Source(
        "communes-centres", jeux.COMMUNES_CENTRES,
        _recu(
            extract_production.telecharger_centres,
            [
                {"code": "97411", "nom": "Saint-Denis", "codeDepartement": "974",
                 "centre": {"type": "Point", "coordinates": [55.4444, -20.9434]}},
                # Commune sans centre publié : ignorée plutôt que posée en (0, 0)
                {"code": "99999", "nom": "Sans centre", "codeDepartement": "99"},
            ],
        ),
        [{"code_commune": "97411", "longitude": 55.4444, "latitude": -20.9434}],
    ),
]  # fmt: skip


# --- Hors de France --------------------------------------------------------------------------

ESPAGNE = _texte(
    "Nacionalidad;Total Nacional;Municipios;Sexo;Nivel de estudios;Unidades;Total",
    *(
        f"{nationalite};Total Nacional;{commune};{sexe};{niveau};Personas;{total}"
        for nationalite, commune, sexe, niveau, total in [
            ("TOTAL", "", "Ambos sexos", "TOTAL", "2.000"),
            ("TOTAL", "", "Ambos sexos", "Educación Superior", "500"),
            ("TOTAL", "", "Ambos sexos", "No aplicable (menor de 15 años)", "400"),
            ("TOTAL", "08019 Barcelona", "Ambos sexos", "TOTAL", "1.100"),
            ("TOTAL", "08019 Barcelona", "Ambos sexos", "Educación Superior", "450"),
            ("TOTAL", "08019 Barcelona", "Ambos sexos", "No aplicable (menor de 15 años)", "100"),
            ("TOTAL", "08019 Barcelona", "Mujeres", "Educación Superior", "999"),
            ("Extranjera", "08019 Barcelona", "Ambos sexos", "Educación Superior", "999"),
        ]
    ),
)
# ML est déjà dans ML_RDD ; ITC4C est une province, pas une commune
ITALIE = b"""REF_AREA,EDU_ATTAIN,TIME_PERIOD,OBS_VALUE
IT,ALL,2025,1000
IT,BL,2025,50
IT,ML_RDD,2025,150
015146,ALL,2025,100
015146,BL,2025,10
015146,ML,2025,25
015146,ML_RDD,2025,30
001001,ALL,2025,20
ITC4C,ALL,2025,500
"""
# Une commune dont un niveau est masqué est écartée
PAYS_BAS = [
    {"WijkenEnBuurten": code, "Opleidingsniveau": niveau, "Value": valeur}
    for code, valeurs in {
        "NL01": (300.0, 400.0, 300.0),
        "GM0363": (20.0, 30.0, 50.0),
        "GM0001": (20.0, None, 50.0),
    }.items()
    for niveau, valeur in zip(("2018700", "2018740", "2018790"), valeurs, strict=True)
]


def diplomes_irlande(*noms: str) -> bytes:
    niveaux = {"HC": 1, "OD": 2, "HD": 3, "PD": 4, "D": 5, "AC": 50, "T": 100}
    return _texte(
        "Census Year,Sex,Administrative Counties 2019,C03753V04502,VALUE",
        *(
            f"2022,{sexe},{nom},{code},{valeur}"
            for sexe in ("Both Sexes", "Male")
            for nom in noms
            for code, valeur in niveaux.items()
        ),
    )


def _diplomes_allemagne() -> bytes:
    suffixes = ["", "__1", "__11", "__12", "__13", "__14", "__15", "__16", "__17"]
    entete = ["_RS", "Regionalebene", *(f"BERUFABS_AUSF_STP{s}" for s in suffixes)]
    lignes = [
        ["0", "Bund", 100, 80, 20, 20, 20, 5, 5, 5, 5],
        # « / » chez un diplôme du supérieur : la différence le retrouve
        ["09162", "Stadtkreis/kreisfreie Stadt/Landkreis", 100, 80, 20, 20, 10, "/", 5, 5, 5],
        # Partout : rien n'est inventé
        ["091620000000", "Gemeinde", 100, 80, "/", 20, 10, "/", 5, 5, 5],
        ["091845311112", "Gemeinde", 100, 80, 20, 20, 10, 9, 9, 9, 9],
        ["09", "Land", 100, 80, 20, 20, 10, 9, 9, 9, 9],
    ]
    return classeur(**{"CSV-Hoechster_berufl_Abschluss": [entete, *lignes]})


def _diplomes_belgique() -> bytes:
    def lieu(code: str, superieur: int) -> list[list[Any]]:
        vides = [0] * 5
        return [
            [code, "nom", "Mannen", *vides, 1, 1, 1, 1, 10, 50],
            [None, None, "Totaal", *vides, superieur, 1, 1, 1, 20, 120],
        ]

    return classeur(
        CENSUS_T01_2022_BE=lieu("01000", 90),
        CENSUS_T01_2023_BE=[*lieu("01000", 27), *lieu("44021", 47)],
    )


# Barnsley change de code ; la dernière période, vide pour le pays, ne sert pas
DIPLOMES_ROYAUME_UNI = _texte(
    "DATE_NAME,DATE_CODE,GEOGRAPHY_CODE,MEASURES_NAME,OBS_VALUE",
    *(
        f"Jan {annee}-Dec {annee},{annee}-12,{code},{mesure},{valeur}"
        for annee, code, mesure, valeur in [
            (2024, "K02000001", "Numerator", 1),
            (2024, "K02000001", "Denominator", 10),
            (2025, "K02000001", "Numerator", 40),
            (2025, "K02000001", "Denominator", 100),
            (2025, "E08000016", "Numerator", 3),
            (2025, "E08000016", "Denominator", 10),
            (2025, "E06000053", "Denominator", 10),
            (2026, "E08000016", "Numerator", 9),
            (2026, "K02000001", "Numerator", ""),
        ]
    ),
)


def _diplomes_suisse() -> bytes:
    def ligne(premier: str | None, canton: str | None, total: float) -> list[Any]:
        return [None, premier, canton, total, *[0] * 7, 10, 1, 30, 1]

    return classeur(
        Canton=[
            [None, "Niveau de formation en 2024", *[None] * 13],
            ligne("Total", None, 100),
            ligne(None, "Bern / Berne", 80),
            ligne(None, "Inconnu", 80),
        ]
    )


def _survie_royaume_uni() -> bytes:
    def feuille(annee: int, trois_ans: Any) -> list[list[Any]]:
        def lieu(code: str, nom: str, creations: int, actives: Any) -> list[Any]:
            return [code, nom, creations, 90, 90.0, 70, 70.0, trois_ans and actives]

        return [
            [None, None, f"{annee} Births", *[None] * 5],
            lieu("K02000001 ", "UNITED KINGDOM", 1000, 500),
            lieu("E09000033", " Westminster", 100, 60),
            [*lieu("E12000007", "LONDON", 100, 60)[:7], 60],
            # Trois districts fondus en un seul
            lieu("E07000026", "Allerdale", 100, 50),
            lieu("E07000028", "Carlisle", 200, 130),
            lieu("E07000029", "Copeland", 100, 60),
        ]

    return classeur(**{"Table 5.1c": feuille(2022, True), "Table 5.1d": feuille(2023, None)})


CHANGE = {
    "dimension": {"time": {"category": {"index": {"2025-Q1": 0, "2025-Q2": 1, "2025-Q3": 2}}}},
    "value": {"0": 0.9, "1": 1.0},
}


def tarifs_suisses(*totaux: float) -> dict[str, Any]:
    profil = "https://energy.ld.admin.ch/elcom/electricityprice/category/C3"
    lignes = [
        {"annee": {"value": "2027"}, "profil": {"value": profil}, "total": {"value": str(total)}}
        for total in totaux
    ]
    return {"results": {"bindings": lignes}}


LOYERS_ROYAUME_UNI = zippe(
    **{
        f"x/table_{table}.csv": "ons_area_codes,area,2024,2025\nK04000001,E&W,1,200\n"
        'E09000033,Westminster,1,"1,600"\nE06000053,Scilly,1,[c]\nE12000007,London,1,300\n'
        for table in ("FS2_2", "FS3_2", "FS4_2")
    }
)


def _locaux_irlande() -> list[dict[str, Any]]:
    def local(date_valeur: str | None, *etages: tuple[str, float | None]) -> dict[str, Any]:
        return {
            "ValuationDate": date_valeur,
            "ValuationReport": [{"FloorUse": u, "NavPerM2": v} for u, v in etages] or None,
        }

    return [
        local("07/04/2011", ("OFFICE", 100.0), ("OFFICE(S)", 200.0), ("CAR PARK", 1.0)),
        local("07/04/2011", ("OFFICE", 300.0), ("OFFICE", 0.0), ("OFFICE", None)),
        local("01/01/2005", ("OFFICE", 5.0)),
        local(None),
    ]


def _terrains_autriche() -> bytes:
    def rangee(*cellules: str | float) -> str:
        corps = "".join(
            f'<t:table-cell o:value="{c}"><x:p>{c}</x:p></t:table-cell>'
            if isinstance(c, float)
            else f"<t:table-cell><x:p>{c}</x:p></t:table-cell>"
            for c in cellules
        )
        return f"<t:table-row>{corps}</t:table-row>"

    espace = "urn:oasis:names:tc:opendocument:xmlns"
    corps = "".join(
        [
            rangee("B.Nr.", "Bezirk", "G. Nr.", "Gemeinde", "Euro/m²"),
            rangee("101", "Eisenstadt(Stadt)", "", "Bezirksdurchschnitt", 310.3),
            rangee("", "", "10101", "Eisenstadt", 310.3),
            rangee("", "", "10102", "Ohne", ""),
            rangee("910", "Wien 10.", "", "Bezirksdurchschnitt", 700.0),
            rangee("911", "Wien 11.", "", "Bezirksdurchschnitt", 900.0),
        ]
    )
    return zippe(
        **{
            "content.xml": f'<r xmlns:t="{espace}:table:1.0" xmlns:o="{espace}:office:1.0"'
            f' xmlns:x="{espace}:text:1.0">{corps}</r>'
        }
    )


def _terrains_allemagne() -> bytes:
    def lieu(code: str, nom: str, ventes: str, prix: str) -> list[str]:
        return [
            f"2025;{code};{nom};Veräußerungsfälle von Bauland;Anzahl;9;{ventes}",
            f"2025;{code};{nom};Durchschnittlicher Kaufwert je qm;EUR;1,00;{prix}",
        ]

    return _texte(
        "Tabelle: 61511-01-03-4",
        *lieu("DG", "Deutschland", "36318", "271,86"),
        *lieu("01", "  Schleswig-Holstein", "712", "125,37"),
        *lieu("01002", "      Kiel", "1", "."),
        *lieu("11", "  Berlin", "50", "1.756,46"),
        *lieu("11003003", "  Berlin-Pankow", "5", "677,71"),
        encodage="cp1252",
    )


def _logements_belgique() -> bytes:
    def trimestre(code: str, annee: str, t: str, ventes: int, prix: int | None) -> list[Any]:
        return [code, "GENT", annee, t, None, ventes, prix, None]

    return classeur(
        **{
            "Par commune": [
                ["refnis", "localité", "année", "période", None, "nombre", "prix", None],
                trimestre("44021", "2026", "Q3", 3, None),
                trimestre("44021", "2026", "Q2", 30, 350_000),
                trimestre("44021", "2026", "Q1", 30, 340_000),
                trimestre("11001", "2025", "Q4", 30, 200_000),
                trimestre("11002", "2025", "Q3", 30, 100_000),
            ]
        }
    )


def _faits_belges(mesure: str, flandre: int, belgique: int) -> dict[str, Any]:
    return {
        "facts": [
            {"Section": section, "Année": "2025", "Région": region, mesure: valeur}
            for section, region, valeur in [
                (None, "Région flamande", flandre),
                (None, None, belgique),
                (None, "Etranger", 1),
                ("A AGRICULTURE", "Région flamande", 1),
            ]
        ]
    }


def _poste_npg(nom: str, genre: str, demande: float | None) -> dict[str, Any]:
    return {
        "psp_name": nom, "typetable": genre, "pvoltage": 11.0, "demhr": demande,
        "worst_case_constraint_dem_colour": "Red",
        "substation_location": {"lon": -1.2, "lat": 54.5},
    }  # fmt: skip


WOZ = "GemiddeldeWOZWaardeVanWoningen_1"


def _diplome(code: str, diplomes: float, habitants: float, **autres: Any) -> dict[str, Any]:
    return {"code_commune": code, "nb_diplomes": diplomes, "nb_habitants": habitants, **autres}


def _repere(zone: str, periode: str, valeur: float, **autres: Any) -> dict[str, Any]:
    return {"code_zone": zone, "periode": periode, "valeur": valeur, **autres}


_UE = jeux.DIPLOMES_COMMUNE_UE

HORS_DE_FRANCE = [
    # Les enfants de moins de 15 ans sortent du total
    Source(
        "diplomes-espagne", _UE, _lu(extract_diplomes_ue.lire_espagne, ESPAGNE),
        [_diplome("ES", 500, 1_600), _diplome("08019", 450, 1_000)],
    ),
    Source(
        "diplomes-italie", _UE, _lu(extract_diplomes_ue.lire_italie, ITALIE),
        [_diplome("IT", 200, 1_000, annee="2025"), _diplome("015146", 40, 100),
         _diplome("001001", 0, 20)],
    ),
    Source(
        "diplomes-pays-bas", _UE, _lu(extract_diplomes_ue.lire_pays_bas, PAYS_BAS, "2024"),
        [_diplome("NL", 300, 1_000), _diplome("GM0363", 50, 100)],
    ),
    # L'apprentissage avancé (AC) n'est pas du supérieur ; les lignes par sexe ne s'ajoutent pas
    Source(
        "diplomes-irlande", _UE,
        _lu(
            voisins.lire_diplomes_irlande,
            diplomes_irlande("Ireland", "Dún Laoghaire-Rathdown County Council"),
        ),
        [_diplome("IE", 15, 100), _diplome("DUN LAOGHAIRE RATHDOWN COUNTY COUNCIL", 15, 100)],
    ),
    Source(
        "diplomes-portugal", _UE,
        _lu(
            voisins.lire_diplomes_portugal,
            [{"Dados": {"2021": [
                {"geocod": "PT", "dim_3": "T", "valor": "21.2"},
                {"geocod": "1106", "dim_3": "T", "valor": "43.97"},
                {"geocod": "1106", "dim_3": "H", "valor": "40"},
                {"geocod": "110601", "dim_3": "T", "valor": "50"},
            ]}}],
        ),
        [_diplome("PT", 21.2, 100), _diplome("1106", 43.97, 100)],
    ),
    # Les arrondissements de Vienne font une seule commune ; l'année passée ne compte pas
    Source(
        "diplomes-autriche", _UE,
        _lu(
            voisins.lire_diplomes_autriche,
            _texte(
                "JAHR;GCD;BEV_ABSOLUT;BEV_UNTER15;EDU_15_TER",
                "2023;10101;1000;50;90",
                "2024;10101;1000;20;25,0",
                "2024;90101;1000;0;50",
                "2024;90201;1000;0;30",
            ),
        ),
        [_diplome("AT", 1_000, 2_800), _diplome("10101", 200, 800),
         _diplome("90001", 800, 2_000)],
    ),
    Source(
        "diplomes-allemagne", _UE, _lu(voisins.lire_diplomes_allemagne, _diplomes_allemagne()),
        [_diplome("DE", 20, 100), _diplome("09162", 30, 100), _diplome("09184112", 36, 100)],
    ),
    Source(
        "diplomes-belgique", _UE, _lu(voisins.lire_diplomes_belgique, _diplomes_belgique()),
        [_diplome("BE", 30, 100), _diplome("44021", 50, 100)],
    ),
    Source(
        "diplomes-royaume-uni", _UE,
        _lu(voisins.lire_diplomes_royaume_uni, DIPLOMES_ROYAUME_UNI),
        [_diplome("UK", 40, 100, annee="2025"), _diplome("E08000038", 3, 10, annee="2025")],
    ),
    Source(
        "diplomes-irlande-du-nord", _UE,
        _lu(
            voisins.lire_diplomes_irlande_du_nord,
            _texte(
                "Census Year,LGD2014,Highest level of qualification,VALUE",
                "2011,N09000003,No qualifications,999",
                "2021,N09000003,No qualifications,60",
                "2021,N09000003,Level 4 qualifications and above,40",
                "2021,N09000001,No qualifications,100",
            ),
        ),
        [_diplome("N09000003", 40, 100), _diplome("N09000001", 0, 100),
         _diplome("N92000002", 40, 200)],
    ),
    Source(
        "diplomes-suisse", _UE, _lu(voisins.lire_diplomes_suisse, _diplomes_suisse()),
        [_diplome("CH", 40, 100, annee="2024"), _diplome("BE", 40, 80, annee="2024")],
    ),
    # La génération la plus récente n'a pas encore trois ans
    Source(
        "survie-royaume-uni", jeux.SURVIE_NATIONALE,
        _lu(voisins.lire_survie_royaume_uni, _survie_royaume_uni()),
        [
            {"region": "UK", "part_active": 0.5, "annee_constat": "2025"},
            {"region": "E09000033", "libelle_region": "Westminster", "part_active": 0.6},
            {"region": "E06000063", "nb_creations": 400, "part_active": 0.6},
        ],
    ),
    Source(
        "survie-suisse", jeux.SURVIE_NATIONALE,
        _lu(
            voisins.lire_survie_suisse,
            classeur(**{
                "Taux 2021": [["Total", 80, 70, 63.1], ["Berne1)", 80, 70, 63.3]],
                "Taux 2022": [["Total", 80, 70, None]],
            }),
        ),
        [
            {"region": "CH", "annee_creation": "2021", "part_active": 0.631},
            {"region": "BE", "libelle_region": "Berne", "annee_constat": "2024",
             "part_active": 0.633, "nb_creations": None},
        ],
    ),
    # Un trimestre sans taux de change est laissé de côté
    Source(
        "prix-royaume-uni", jeux.PRIX_HORS_UE,
        _lu(
            voisins.lire_prix_royaume_uni,
            classeur(**{"3.4.2 (incl CCL)": [
                ["Year", "Quarter", "Electricity: Small (Pence per kWh)", "Gas: Small (Pence)"],
                [2024, "4th quarter", 20.0, 5.0],
                [2025, "1st quarter", 24.0, 5.0],
                [2025, "2nd quarter", 25.0, 5.0],
            ]}),
            {"2025-T1": 0.8},
        ),
        [{"pays": "UK", "periode": "2025-T1", "tranche": "MWH20-499", "prix_monnaie_kwh": 0.24,
          "monnaie_par_eur": 0.8}],
    ),
    # Médiane des tarifs, au change moyen
    Source(
        "prix-suisse", jeux.PRIX_HORS_UE,
        _voisin(voisins._prix_suisse, tarifs_suisses(20, 25, 90), CHANGE),
        [{"periode": "2027", "tranche": "MWH20-499", "prix_monnaie_kwh": 0.25,
          "monnaie_par_eur": 0.95}],
    ),
    Source(
        "loyers-royaume-uni", jeux.VALEURS_LOCATIVES,
        _lu(voisins.lire_loyers_royaume_uni, LOYERS_ROYAUME_UNI),
        [{"code_zone": zone, "valeur_m2_an": valeur}
         for _ in range(3) for zone, valeur in (("UK", 200), ("E09000033", 1_600))],
    ),
    # Parking, ancienne évaluation et valeur nulle fausseraient la médiane
    Source(
        "loyers-irlande", jeux.VALEURS_LOCATIVES,
        _lu(voisins.resumer_loyers_irlande, _locaux_irlande(), "DUBLIN", "bureaux", "OFFICE"),
        [{"valeur_m2_an": 200, "nb_locaux": 3, "date_valeur": "2011-04-07"}],
    ),
    # Chaque poste a une ligne par saison : la plus faible engage l'année, jamais sous zéro
    Source(
        "postes-portugal", jeux.PUISSANCE_POSTES_UE,
        _lu(
            voisins.lire_postes_portugal,
            [
                {"codigo_da_instalacao": code, "nome": "ALAMEDA", "tensao": "60/10", "ano": annee,
                 "disponibilidade": disponible}
                for code, annee, disponible in [
                    ("1106S1", "2025", 5.5), ("1106S1", "2025", 3.5), ("1106S1", "2024", 0.1),
                    ("0409S2", "2025", -1.0), ("0409S3", "2025", None),
                ]
            ],
        ),
        [{"code_commune": "1106", "puissance_mva": 3.5},
         {"code_commune": "0409", "puissance_mva": 0}],
    ),
    Source(
        "postes-northern-powergrid", jeux.PUISSANCE_POSTES_UE,
        _voisin(
            voisins._postes_northern_powergrid,
            {"metas": {"default": {"modified": "2026-12-01T10:00:00"}}},
            [_poste_npg("A", "Primary", 12.5), _poste_npg("B", "GSP", 90.0),
             _poste_npg("C", "Primary", None)],
        ),
        [{"poste": "A", "periode": "2026-12", "contrainte": "forte", "puissance_mva": 12.5}],
    ),
    Source(
        "postes-ssen", jeux.PUISSANCE_POSTES_UE,
        _voisin(
            voisins._postes_ssen,
            {"result": {"resources": [
                {"format": "CSV", "name": "Headroom Dashboard Data - x", "created": cree,
                 "url": f"https://ssen.test/{cree}.csv"}
                for cree in ("2026-03-11", "2025-09-01")
            ]}},
            _texte(
                "AssetID,Substation,Substation Type,Voltage (kV),Location Latitude,"
                "Location Longitude,Estimated Demand Headroom (MVA),Substation Demand RAG Status",
                "1,Ascot Primary,Primary,33 / 11,51.4,-0.6,17.79,Green",
                "2,Amersham GSP,GSP,400 / 132,51.6,-0.6,N/A,Red",
                "3,Reading BSP,BSP,132 / 33,51.6,-0.6,5,Red",
            ),
        ),
        [{"poste": "Ascot", "periode": "2026-03", "puissance_mva": 17.79}],
    ),
    # Un trimestre « n.s. » laisse la place au précédent, pas à un prix de plus d'un an
    Source(
        "terrains-espagne", jeux.REPERES_UE,
        _lu(
            voisins.lire_terrains_espagne,
            _texte(
                "NIVEL_TERRITORIAL;COD_PROV;NOM_PROV;ANIO;TRIMESTRE;TRAMO_POBLACION;"
                "PRECIO_MEDIO_SUELO_EUR_M2",
                "NACIONAL;00;TOTAL;2026;3;General;205,92",
                "PROVINCIA;28;Madrid;2026;2;General;1.449,9",
                "PROVINCIA;28;Madrid;2026;3;General;n.s.",
                "PROVINCIA;28;Madrid;2026;3;Mayor 50000 hab;999",
                "PROVINCIA;51;Ceuta;2024;1;General;10",
                "CCAA;00;Madrid;2026;3;General;777",
            ),
        ),
        [_repere("ES", "2026-T3", 205.92), _repere("28", "2026-T2", 1_449.9)],
    ),
    Source(
        "terrains-autriche", jeux.REPERES_UE,
        _lu(voisins.lire_terrains_autriche, _terrains_autriche(), "2025"),
        [_repere("101", "2025", 310.3), _repere("10101", "2025", 310.3),
         _repere("90001", "2025", 800)],
    ),
    # Berlin est un Land à deux chiffres, ses quartiers ne sont pas des arrondissements
    Source(
        "terrains-allemagne", jeux.REPERES_UE,
        _lu(voisins.lire_terrains_allemagne, _terrains_allemagne()),
        [_repere("DE", "2025", 271.86), _repere("11000", "2025", 1_756.46, nb_observations=50)],
    ),
    Source(
        "logements-belgique", jeux.REPERES_UE,
        _lu(voisins.lire_logements_belgique, _logements_belgique()),
        [_repere("44021", "2026-T2", 350_000), _repere("11001", "2025-T4", 200_000)],
    ),
    # Valeurs publiées en milliers d'euros
    Source(
        "logements-pays-bas", jeux.REPERES_UE,
        _lu(
            voisins.lire_logements_pays_bas,
            {"value": [
                {"RegioS": "NL01  ", "Perioden": "2026JJ00", WOZ: 438.0},
                {"RegioS": "GM0363", "Perioden": "2026JJ00", WOZ: 575.0},
                {"RegioS": "GM0363", "Perioden": "2025JJ00", WOZ: 1.0},
                {"RegioS": "PV27  ", "Perioden": "2026JJ00", WOZ: 500.0},
                {"RegioS": "GM0001", "Perioden": "2026JJ00", WOZ: None},
            ]},
        ),
        [_repere("NL", "2026", 438_000), _repere("GM0363", "2026", 575_000)],
    ),
    Source(
        "logements-suisse", jeux.REPERES_UE,
        _lu(
            voisins.lire_logements_suisse,
            classeur(**{
                "2023": [["Genf", 1]],
                "2024": [["Schweiz", 17.8], ["Genf", 21.1], ["Uri", "X"]],
            }),
        ),
        [_repere("CH", "2024", 17.8), _repere("GE", "2024", 21.1)],
    ),
    Source(
        "arrets-belgique", jeux.REPERES_UE,
        _voisin(
            voisins._arrets_belgique,
            _faits_belges("Nombre de radiations", 8, 18),
            _faits_belges("Nombre d\u2019assujettis", 100, 200),
        ),
        [_repere("BE2", "2025", 0.08), _repere("BE", "2025", 0.09)],
    ),
]  # fmt: skip

SOURCES = [*ENERGIE, *RISQUES, *TRANSPORT, *FONCIER, *EMPLOI, *HORS_DE_FRANCE]
