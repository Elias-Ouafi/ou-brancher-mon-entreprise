from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import pytest
from openpyxl import Workbook
from pytest_httpx import HTTPXMock

from ingestion import cli, extract_voisins, pipeline
from ingestion.config import Settings
from ingestion.europe import Localisation
from ingestion.extract_voisins import VoisinError, telecharger_voisin
from ingestion.geocode import GeocodingError
from ingestion.regions_ue import RATTACHEMENTS, Rattachement, _region_belge, nom_conseil
from ingestion.tests import medallion

NOMINATIM_URL = "https://nominatim.test/search"
INVERSE_URL = "https://nominatim.test/reverse"
CONSEILS_URL = "https://conseils.test/query"
DISTRICTS_URL = "https://districts.test/query"


def classeur(**feuilles: list[list[Any]]) -> bytes:
    livre = Workbook()
    livre.remove(livre.active)
    for nom, lignes in feuilles.items():
        feuille = livre.create_sheet(nom)
        for ligne in lignes:
            feuille.append(ligne)
    tampon = io.BytesIO()
    livre.save(tampon)
    return tampon.getvalue()


def parts(lignes: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    return {x["code_commune"]: (x["nb_diplomes"], x["nb_habitants"]) for x in lignes}


# L'apprentissage avancé (AC) n'est pas du supérieur ; les lignes par sexe ne s'ajoutent pas
def test_irish_degrees() -> None:
    entete = "Census Year,Sex,Administrative Counties 2019,C03753V04502,VALUE"
    niveaux = {"HC": 1, "OD": 2, "HD": 3, "PD": 4, "D": 5, "AC": 50, "T": 100}
    lignes = [
        f"2022,{sexe},{nom},{code},{valeur}"
        for sexe in ("Both Sexes", "Male")
        for nom in ("Ireland", "Dún Laoghaire-Rathdown County Council")
        for code, valeur in niveaux.items()
    ]
    contenu = "\n".join([entete, *lignes]).encode("utf-8-sig")

    assert parts(extract_voisins.lire_diplomes_irlande(contenu)) == {
        "IE": (15, 100),
        "DUN LAOGHAIRE RATHDOWN COUNTY COUNCIL": (15, 100),
    }


def test_portuguese_share_keeps_municipalities_only() -> None:
    valeurs = [
        {"geocod": "PT", "dim_3": "T", "valor": "21.2"},
        {"geocod": "1106", "dim_3": "T", "valor": "43.97"},
        {"geocod": "1106", "dim_3": "H", "valor": "40"},
        {"geocod": "110601", "dim_3": "T", "valor": "50"},
    ]
    lignes = extract_voisins.lire_diplomes_portugal([{"Dados": {"2021": valeurs}}])

    assert parts(lignes) == {"PT": (21.2, 100), "1106": (43.97, 100)}
    with pytest.raises(VoisinError, match="PT"):
        extract_voisins.lire_diplomes_portugal({"erreur": 1})


# Les arrondissements de Vienne font une seule commune ; l'année passée ne compte pas
def test_austrian_shares_become_counts() -> None:
    contenu = (
        "JAHR;GCD;BEV_ABSOLUT;BEV_UNTER15;EDU_15_TER\n"
        "2023;10101;1000;50;90\n"
        "2024;10101;1000;20;25,0\n"
        "2024;90101;1000;0;50\n"
        "2024;90201;1000;0;30\n"
    ).encode("utf-8-sig")

    resultat = parts(extract_voisins.lire_diplomes_autriche(contenu))

    assert resultat["10101"] == pytest.approx((200, 800))
    assert resultat["90001"] == pytest.approx((800, 2000))
    assert resultat["AT"] == pytest.approx((1000, 2800))


# « / » chez un diplôme du supérieur : la différence le retrouve ; partout : rien n'est inventé
def test_german_hidden_values() -> None:
    suffixes = ["", "__1", "__11", "__12", "__13", "__14", "__15", "__16", "__17"]
    entete = ["_RS", "Regionalebene", *(f"BERUFABS_AUSF_STP{s}" for s in suffixes)]
    lignes = [
        ["0", "Bund", 100, 80, 20, 20, 20, 5, 5, 5, 5],
        ["09162", "Stadtkreis/kreisfreie Stadt/Landkreis", 100, 80, 20, 20, 10, "/", 5, 5, 5],
        ["091620000000", "Gemeinde", 100, 80, "/", 20, 10, "/", 5, 5, 5],
        ["091845311112", "Gemeinde", 100, 80, 20, 20, 10, 9, 9, 9, 9],
        ["09", "Land", 100, 80, 20, 20, 10, 9, 9, 9, 9],
    ]
    contenu = classeur(**{"CSV-Hoechster_berufl_Abschluss": [entete, *lignes]})

    assert parts(extract_voisins.lire_diplomes_allemagne(contenu)) == {
        "DE": (20, 100),
        "09162": (30, 100),
        "09184112": (36, 100),
    }
    with pytest.raises(VoisinError, match="absente"):
        extract_voisins.lire_diplomes_allemagne(classeur(Autre=[[1]]))


def test_belgian_latest_sheet() -> None:
    def lieu(code: str, superieur: int) -> list[list[Any]]:
        vides = [0] * 5
        return [
            [code, "nom", "Mannen", *vides, 1, 1, 1, 1, 10, 50],
            [None, None, "Totaal", *vides, superieur, 1, 1, 1, 20, 120],
        ]

    contenu = classeur(
        CENSUS_T01_2022_BE=lieu("01000", 90),
        CENSUS_T01_2023_BE=[*lieu("01000", 27), *lieu("44021", 47)],
    )

    assert parts(extract_voisins.lire_diplomes_belgique(contenu)) == {
        "BE": (30, 100),
        "44021": (50, 100),
    }
    with pytest.raises(VoisinError, match="BE"):
        extract_voisins.lire_diplomes_belgique(classeur(Autre=[[1]]))


# Barnsley change de code ; la dernière période, vide pour le pays, ne sert pas
def test_british_degrees_take_the_last_filled_period() -> None:
    entete = "DATE_NAME,DATE_CODE,GEOGRAPHY_CODE,MEASURES_NAME,OBS_VALUE"
    lignes = [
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
    ]
    resultat = extract_voisins.lire_diplomes_royaume_uni("\n".join([entete, *lignes]).encode())

    assert parts(resultat) == {"UK": (40, 100), "E08000038": (3, 10)}
    assert {x["annee"] for x in resultat} == {"2025"}
    with pytest.raises(VoisinError, match="UK"):
        extract_voisins.lire_diplomes_royaume_uni(entete.encode())


def test_swiss_degrees_and_survival() -> None:
    def ligne(premier: str | None, canton: str | None, total: float) -> list[Any]:
        return [None, premier, canton, total, *[0] * 7, 10, 1, 30, 1]

    diplomes = classeur(
        Canton=[
            [None, "Niveau de formation en 2024", *[None] * 13],
            ligne("Total", None, 100),
            ligne(None, "Bern / Berne", 80),
            ligne(None, "Inconnu", 80),
        ]
    )
    resultat = extract_voisins.lire_diplomes_suisse(diplomes)
    assert parts(resultat) == {"CH": (40, 100), "BE": (40, 80)}
    assert resultat[0]["annee"] == "2024"

    # La génération la plus récente n'a pas encore trois ans
    survie = classeur(
        **{
            "Taux 2021": [["Total", 80, 70, 63.1], ["Berne1)", 80, 70, 63.3]],
            "Taux 2022": [["Total", 80, 70, None]],
        }
    )
    total, berne = extract_voisins.lire_survie_suisse(survie)
    assert (berne["region"], berne["libelle_region"]) == ("BE", "Berne")
    assert (berne["annee_creation"], berne["annee_constat"]) == ("2021", "2024")
    assert berne["part_active"] == pytest.approx(0.633) and berne["nb_creations"] is None
    assert total["region"] == "CH"
    with pytest.raises(VoisinError, match="CH"):
        extract_voisins.lire_survie_suisse(classeur(**{"Taux 2022": [["Total", 80, 70, None]]}))


def test_british_survival_takes_the_last_three_year_cohort() -> None:
    def feuille(annee: int, trois_ans: Any) -> list[list[Any]]:
        return [
            [None, None, f"{annee} Births", *[None] * 5],
            ["K02000001 ", "UNITED KINGDOM", 1000, 900, 90.0, 700, 70.0, trois_ans],
            ["E09000033", " Westminster", 100, 90, 90.0, 70, 70.0, trois_ans and 60],
            ["E12000007", "LONDON", 100, 90, 90.0, 70, 70.0, 60],
            ["E07000026", "Allerdale", 100, 90, 90.0, 70, 70.0, trois_ans and 50],
            ["E07000028", "Carlisle", 200, 90, 90.0, 70, 70.0, trois_ans and 130],
            ["E07000029", "Copeland", 100, 90, 90.0, 70, 70.0, trois_ans and 60],
        ]

    contenu = classeur(**{"Table 5.1c": feuille(2022, 500), "Table 5.1d": feuille(2023, None)})
    pays, westminster, cumberland = extract_voisins.lire_survie_royaume_uni(contenu)

    assert (pays["region"], pays["part_active"]) == ("UK", 0.5)
    assert (westminster["libelle_region"], westminster["part_active"]) == ("Westminster", 0.6)
    assert westminster["annee_constat"] == "2025"
    # Trois districts fondus en un seul
    assert (cumberland["region"], cumberland["nb_creations"]) == ("E06000063", 400)
    assert cumberland["part_active"] == 0.6
    with pytest.raises(VoisinError, match="UK"):
        extract_voisins.lire_survie_royaume_uni(classeur(Table=[[1]]))


def test_british_prices_keep_known_quarters() -> None:
    contenu = classeur(
        **{
            "3.4.2 (incl CCL)": [
                ["Year", "Quarter", "Electricity: Small (Pence per kWh)", "Gas: Small (Pence)"],
                [2024, "4th quarter", 20.0, 5.0],
                [2025, "1st quarter", 24.0, 5.0],
                [2025, "2nd quarter", 25.0, 5.0],
            ]
        }
    )
    lignes = extract_voisins.lire_prix_royaume_uni(contenu, {"2025-T1": 0.8})

    assert lignes == [
        {
            "pays": "UK",
            "periode": "2025-T1",
            "tranche": "MWH20-499",
            "prix_monnaie_kwh": 0.24,
            "monnaie_par_eur": 0.8,
        }
    ]


def test_british_rents_skip_hidden_areas() -> None:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        for table in ("FS2_2", "FS3_2", "FS4_2"):
            archive.writestr(
                f"x/table_{table}.csv",
                "ons_area_codes,area,2024,2025\nK04000001,E&W,1,200\n"
                'E09000033,Westminster,1,"1,600"\nE06000053,Scilly,1,[c]\nE12000007,London,1,300\n',
            )
    lignes = extract_voisins.lire_loyers_royaume_uni(tampon.getvalue())

    assert [(x["code_zone"], x["valeur_m2_an"]) for x in lignes[:2]] == [
        ("UK", 200.0),
        ("E09000033", 1600.0),
    ]
    assert len(lignes) == 6
    vide = io.BytesIO()
    zipfile.ZipFile(vide, "w").close()
    with pytest.raises(VoisinError, match="FS2_2"):
        extract_voisins.lire_loyers_royaume_uni(vide.getvalue())


# Le parking et l'ancienne évaluation tireraient la médiane ; une valeur nulle n'est pas un loyer
def test_irish_rents_keep_the_main_use_at_one_date() -> None:
    def local(date: str | None, *etages: tuple[str, float | None]) -> dict[str, Any]:
        return {
            "ValuationDate": date,
            "ValuationReport": [{"FloorUse": u, "NavPerM2": v} for u, v in etages] or None,
        }

    locaux = [
        local("07/04/2011", ("OFFICE", 100.0), ("OFFICE(S)", 200.0), ("CAR PARK", 1.0)),
        local("07/04/2011", ("OFFICE", 300.0), ("OFFICE", 0.0), ("OFFICE", None)),
        local("01/01/2005", ("OFFICE", 5.0)),
        local(None),
    ]
    (loyer,) = extract_voisins.resumer_loyers_irlande(locaux, "DUBLIN", "bureaux", "OFFICE")

    assert (loyer["valeur_m2_an"], loyer["nb_locaux"]) == (200.0, 3)
    assert loyer["date_valeur"] == "2011-04-07"
    assert extract_voisins.resumer_loyers_irlande([], "DUBLIN", "bureaux", "OFFICE") == []


CHANGE = {
    "dimension": {"time": {"category": {"index": {"2025-Q1": 0, "2025-Q2": 1, "2025-Q3": 2}}}},
    "value": {"0": 0.9, "1": 1.0},
}


def test_northern_irish_census_is_compared_with_itself() -> None:
    entete = "Census Year,LGD2014,Highest level of qualification,VALUE"
    lignes = [
        "2011,N09000003,No qualifications,999",
        "2021,N09000003,No qualifications,60",
        "2021,N09000003,Level 4 qualifications and above,40",
        "2021,N09000001,No qualifications,100",
    ]
    contenu = "\n".join([entete, *lignes]).encode("utf-8-sig")

    assert parts(extract_voisins.lire_diplomes_irlande_du_nord(contenu)) == {
        "N09000003": (40, 100),
        "N09000001": (0, 100),
        "N92000002": (40, 200),
    }


def valeurs(lignes: list[dict[str, Any]]) -> dict[str, tuple[str, float]]:
    return {x["code_zone"]: (x["periode"], x["valeur"]) for x in lignes}


# Un trimestre « n.s. » laisse la place au précédent, pas à un prix de plus d'un an
def test_spanish_land_keeps_the_last_published_quarter() -> None:
    entete = (
        "NIVEL_TERRITORIAL;COD_PROV;NOM_PROV;ANIO;TRIMESTRE;TRAMO_POBLACION;"
        "PRECIO_MEDIO_SUELO_EUR_M2"
    )
    lignes = [
        "NACIONAL;00;TOTAL;2026;3;General;205,92",
        "PROVINCIA;28;Madrid;2026;2;General;1.449,9",
        "PROVINCIA;28;Madrid;2026;3;General;n.s.",
        "PROVINCIA;28;Madrid;2026;3;Mayor 50000 hab;999",
        "PROVINCIA;51;Ceuta;2024;1;General;10",
        "CCAA;00;Madrid;2026;3;General;777",
    ]
    contenu = "\n".join([entete, *lignes]).encode("utf-8-sig")

    assert valeurs(extract_voisins.lire_terrains_espagne(contenu)) == {
        "ES": ("2026-T3", 205.92),
        "28": ("2026-T2", 1449.9),
    }


def test_austrian_land_by_municipality_district_and_vienna() -> None:
    def rangee(*cellules: str | float) -> str:
        return (
            "<t:table-row>"
            + "".join(
                f'<t:table-cell o:value="{c}"><x:p>{c}</x:p></t:table-cell>'
                if isinstance(c, float)
                else f"<t:table-cell><x:p>{c}</x:p></t:table-cell>"
                for c in cellules
            )
            + "</t:table-row>"
        )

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
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        archive.writestr(
            "content.xml",
            f'<r xmlns:t="{espace}:table:1.0" xmlns:o="{espace}:office:1.0"'
            f' xmlns:x="{espace}:text:1.0">{corps}</r>',
        )

    assert valeurs(extract_voisins.lire_terrains_autriche(tampon.getvalue(), "2025")) == {
        "101": ("2025", 310.3),
        "10101": ("2025", 310.3),
        "90001": ("2025", 800.0),
    }


# Berlin est un Land à deux chiffres, ses quartiers ne sont pas des arrondissements
def test_german_land_by_district() -> None:
    def lieu(code: str, nom: str, ventes: str, prix: str) -> list[str]:
        return [
            f"2025;{code};{nom};Veräußerungsfälle von Bauland;Anzahl;9;{ventes}",
            f"2025;{code};{nom};Durchschnittlicher Kaufwert je qm;EUR;1,00;{prix}",
        ]

    contenu = "\n".join(
        [
            "Tabelle: 61511-01-03-4",
            *lieu("DG", "Deutschland", "36318", "271,86"),
            *lieu("01", "  Schleswig-Holstein", "712", "125,37"),
            *lieu("01002", "      Kiel", "1", "."),
            *lieu("11", "  Berlin", "50", "1.756,46"),
            *lieu("11003003", "  Berlin-Pankow", "5", "677,71"),
        ]
    ).encode("cp1252")

    lignes = extract_voisins.lire_terrains_allemagne(contenu)

    assert valeurs(lignes) == {"DE": ("2025", 271.86), "11000": ("2025", 1756.46)}
    assert lignes[1]["nb_observations"] == 50


def test_belgian_houses_keep_the_last_price_of_the_year() -> None:
    def trimestre(code: str, annee: str, t: str, ventes: int, prix: int | None) -> list[Any]:
        return [code, "GENT", annee, t, None, ventes, prix, None]

    contenu = classeur(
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

    assert valeurs(extract_voisins.lire_logements_belgique(contenu)) == {
        "44021": ("2026-T2", 350_000),
        "11001": ("2025-T4", 200_000),
    }


def test_dutch_and_swiss_housing() -> None:
    cle = "GemiddeldeWOZWaardeVanWoningen_1"
    reponse = {
        "value": [
            {"RegioS": "NL01  ", "Perioden": "2026JJ00", cle: 438.0},
            {"RegioS": "GM0363", "Perioden": "2026JJ00", cle: 575.0},
            {"RegioS": "GM0363", "Perioden": "2025JJ00", cle: 1.0},
            {"RegioS": "PV27  ", "Perioden": "2026JJ00", cle: 500.0},
            {"RegioS": "GM0001", "Perioden": "2026JJ00", cle: None},
        ]
    }
    assert valeurs(extract_voisins.lire_logements_pays_bas(reponse)) == {
        "NL": ("2026", 438_000),
        "GM0363": ("2026", 575_000),
    }

    contenu = classeur(
        **{"2023": [["Genf", 1]], "2024": [["Schweiz", 17.8], ["Genf", 21.1], ["Uri", "X"]]}
    )
    assert valeurs(extract_voisins.lire_logements_suisse(contenu)) == {
        "CH": ("2024", 17.8),
        "GE": ("2024", 21.1),
    }


def test_substations_keep_the_weakest_season_and_never_go_negative(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    def saison(code: str, annee: str, disponible: float | None) -> dict[str, Any]:
        return {
            "codigo_da_instalacao": code, "nome": "ALAMEDA", "tensao": "60/10", "ano": annee,
            "disponibilidade": disponible,
        }  # fmt: skip

    portugais = extract_voisins.lire_postes_portugal(
        [
            saison("1106S1", "2025", 5.5),
            saison("1106S1", "2025", 3.5),
            saison("1106S1", "2024", 0.1),
            saison("0409S2", "2025", -1.0),
            saison("0409S3", "2025", None),
        ]
    )
    assert [(p["code_commune"], p["puissance_mva"]) for p in portugais] == [
        ("1106", 3.5),
        ("0409", 0.0),
    ]

    def poste(nom: str, genre: str, demande: float | None) -> dict[str, Any]:
        return {
            "psp_name": nom, "typetable": genre, "pvoltage": 11.0, "demhr": demande,
            "worst_case_constraint_dem_colour": "Red",
            "substation_location": {"lon": -1.2, "lat": 54.5},
        }  # fmt: skip

    acces = extract_voisins._Acces(settings)
    url = settings.northern_powergrid_url
    httpx_mock.add_response(
        url=url, json={"metas": {"default": {"modified": "2026-12-01T10:00:00"}}}
    )
    httpx_mock.add_response(
        url=f"{url}/exports/json",
        json=[
            poste("A", "Primary", 12.5),
            poste("B", "GSP", 90.0),
            poste("C", "Primary", None),
        ],
    )
    (retenu,) = extract_voisins._postes_northern_powergrid(acces)
    assert (retenu["poste"], retenu["periode"], retenu["contrainte"]) == ("A", "2026-12", "forte")

    entete = (
        "AssetID,Substation,Substation Type,Voltage (kV),Location Latitude,Location Longitude,"
        "Estimated Demand Headroom (MVA),Substation Demand RAG Status"
    )
    fichiers = [
        {"format": "CSV", "name": "Headroom Dashboard Data - x", "created": date, "url": adresse}
        for date, adresse in [
            ("2026-03-11", "https://ssen.test/mars.csv"),
            ("2025-09-01", "https://ssen.test/septembre.csv"),
        ]
    ]
    httpx_mock.add_response(url=settings.ssen_url, json={"result": {"resources": fichiers}})
    httpx_mock.add_response(
        url="https://ssen.test/mars.csv",
        text=f"{entete}\n1,Ascot Primary,Primary,33 / 11,51.4,-0.6,17.79,Green\n"
        "2,Amersham GSP,GSP,400 / 132,51.6,-0.6,N/A,Red\n"
        "3,Reading BSP,BSP,132 / 33,51.6,-0.6,5,Red\n",
    )
    (ascot,) = extract_voisins._postes_ssen(acces)
    assert (ascot["poste"], ascot["periode"], ascot["puissance_mva"]) == ("Ascot", "2026-03", 17.79)

    httpx_mock.add_response(url=settings.ssen_url, json={"result": {"resources": []}})
    with pytest.raises(VoisinError, match="SSEN"):
        extract_voisins._postes_ssen(acces)


def test_belgian_closure_rate_by_region(httpx_mock: HTTPXMock, settings: Settings) -> None:
    def faits(mesure: str, flandre: int, belgique: int) -> dict[str, Any]:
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

    httpx_mock.add_response(json=faits("Nombre de radiations", 8, 18))
    httpx_mock.add_response(json=faits("Nombre d\u2019assujettis", 100, 200))

    lignes = extract_voisins._arrets_belgique(extract_voisins._Acces(settings))

    assert valeurs(lignes) == {"BE2": ("2025", 0.08), "BE": ("2025", 0.09)}


def test_belgian_regions_from_the_municipality_code() -> None:
    codes = {"21004": "BE1", "25072": "BE3", "62063": "BE3", "23088": "BE2", "71016": "BE2"}
    assert {code: _region_belge(code) for code in codes} == codes


def tarifs(*totaux: float) -> dict[str, Any]:
    racine = "https://energy.ld.admin.ch/elcom/electricityprice/category/C3"
    return {
        "results": {
            "bindings": [
                {
                    "annee": {"value": "2027"},
                    "profil": {"value": racine},
                    "total": {"value": str(total)},
                }
                for total in totaux
            ]
        }
    }


def test_swiss_price_is_the_median_tariff(
    httpx_mock: HTTPXMock, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec, _, lire = extract_voisins.SOURCES["prix-suisse"]
    monkeypatch.setitem(extract_voisins.SOURCES, "prix-suisse", (spec, 1, lire))
    httpx_mock.add_response(json=tarifs(20, 25, 90))
    httpx_mock.add_response(json=CHANGE)

    (ligne,) = telecharger_voisin("prix-suisse", settings=settings)

    assert (ligne["periode"], ligne["tranche"]) == ("2027", "MWH20-499")
    assert ligne["prix_monnaie_kwh"] == pytest.approx(0.25)
    assert ligne["monnaie_par_eur"] == pytest.approx(0.95)
    with pytest.raises(VoisinError, match="CH"):
        extract_voisins.lire_prix_suisse(tarifs(), {})


def test_truncated_or_unexpected_source_is_reported(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    httpx_mock.add_response(json=tarifs(20))
    httpx_mock.add_response(json=CHANGE)
    with pytest.raises(VoisinError, match="incomplet : 1"):
        telecharger_voisin("prix-suisse", settings=settings)

    httpx_mock.add_response(text="Census Year,Sex\n2022,Both Sexes\n")
    with pytest.raises(VoisinError, match="réponse inattendue"):
        telecharger_voisin("diplomes-irlande", settings=settings)


def test_attached_file_is_found_from_its_page(httpx_mock: HTTPXMock, settings: Settings) -> None:
    acces = extract_voisins._Acces(settings)
    page = {"details": {"attachments": [{"url": None}, {"url": "https://gov.test/table_341.xlsx"}]}}
    httpx_mock.add_response(url="https://gov.test/page", json=page)
    httpx_mock.add_response(url="https://gov.test/table_341.xlsx", content=b"x")
    assert acces.piece_jointe("https://gov.test/page", r"table_341\.xlsx$") == b"x"

    httpx_mock.add_response(url="https://gov.test/vide", json={})
    with pytest.raises(VoisinError, match="absent"):
        acces.piece_jointe("https://gov.test/vide", "x")


def test_irish_rents_ask_each_council_but_cork(httpx_mock: HTTPXMock, settings: Settings) -> None:
    entete = "Census Year,Sex,Administrative Counties 2019,C03753V04502,VALUE"
    lignes = [
        f"2022,Both Sexes,{nom},{code},1"
        for nom in (
            "Ireland",
            "Cork City Council",
            "Carlow County Council",
            "Dún Laoghaire-Rathdown County Council",
        )
        for code in ("HC", "OD", "HD", "PD", "D", "T")
    ]
    httpx_mock.add_response(text="\n".join([entete, *lignes]))
    httpx_mock.add_response(json=[], is_reusable=True)

    assert extract_voisins._loyers_irlande(extract_voisins._Acces(settings)) == []
    conseils = {r.url.params.get("LocalAuthority") for r in httpx_mock.get_requests()[1:]}
    assert conseils == {"CARLOW COUNTY COUNCIL", "DUN LAOGHAIRE RATHDOWN CO CO"}


def test_neighbour_is_loaded_into_bronze(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        pipeline, "telecharger_voisin", lambda nom, **_: medallion.survie_nationale()
    )

    _, premier = pipeline.run_voisin_ingestion("survie-suisse", settings=settings)
    _, second = pipeline.run_voisin_ingestion("survie-suisse", settings=settings)

    assert (premier.rows_inserted, second.rows_inserted) == (5, 0)


# Le MERGE garde ce que la source ne publie plus : silver l'écarte
def test_figures_from_a_past_release_do_not_reach_gold(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        perimes = connection.execute(
            "select code_commune from gold.fct_diplomes_commune_ue where code_commune = '01001'"
            " union all select code_zone from gold.fct_reperes_ue where code_zone = '01001'"
            " union all select poste from gold.fct_puissance_postes_ue where poste = 'Ancien'"
        ).fetchall()
    assert perimes == []


def reglages(settings: Settings, database: Path) -> Settings:
    return settings.model_copy(
        update={
            "nominatim_url": NOMINATIM_URL,
            "nominatim_inverse_url": INVERSE_URL,
            "nominatim_pause_seconds": 0.0,
            "conseils_irlande_url": CONSEILS_URL,
            "districts_ons_url": DISTRICTS_URL,
            "duckdb_path": database,
        }
    )


def osm(nom: str, adresse: dict[str, str] | None = None, **codes: str) -> dict[str, Any]:
    return {"name": nom, "address": adresse or {}, "extratags": codes or None}


def conseil(**attributs: str) -> dict[str, Any]:
    return {"features": [{"attributes": attributs}]}


MUNICH = osm("München", **{"de:amtlicher_gemeindeschluessel": "09162000"})
ZURICH = osm(
    "Zürich", {"ISO3166-2-lvl4": "CH-ZH", "state": "Zurich"}, **{"swisstopo:BFS_NUMMER": "261"}
)


@pytest.mark.parametrize(
    ("pays", "reponse", "attendu"),
    [
        ("DE", MUNICH, ("DE212", "09162000", "München")),
        ("DE", osm("Mare"), None),
        ("AT", osm("Eisenstadt", **{"ref:at:gkz": "10101"}), ("AT112", "10101", "Eisenstadt")),
        ("AT", osm("Mare"), None),
        ("PT", osm("Alvalade", **{"ref:ine": "110654"}), ("PT1A0", "1106", "Lisboa")),
        ("PT", osm("Mare"), None),
        ("BE", osm("", {"town": "Nergens", "city": "Gent"}), ("BE2", "44021", "Gent")),
        ("BE", osm("", {"town": "Nergens"}), None),
        ("LU", osm("Luxembourg", **{"ref:lau2": "0304"}), ("LU000", "0304", "Luxembourg")),
        ("LU", osm("Mare"), None),
        ("CH", ZURICH, ("ZH", "261", "Zürich")),
        ("CH", osm("Mare"), None),
        (
            "IE",
            conseil(ENG_NAME_VALUE="DUBLIN CITY COUNCIL"),
            ("IE061", "DUBLIN CITY COUNCIL", "Dublin City Council"),
        ),
        ("IE", {"features": []}, None),
        (
            "GB",
            conseil(LAD25CD="E09000033", LAD25NM="Westminster"),
            ("E09000033", "E09000033", "Westminster"),
        ),
        ("GB", {"features": []}, None),
    ],
)
def test_address_finds_its_territory(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    pays: str,
    reponse: dict[str, Any],
    attendu: tuple[str | None, str, str] | None,
) -> None:
    httpx_mock.add_response(json=reponse)
    lieu = Localisation("ici", pays, 50.0, 4.0)
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        trouve = RATTACHEMENTS[pays](lieu, connection, reglages(settings, medallion_db))

    if attendu is None:
        assert trouve is None
    else:
        assert trouve is not None
        assert (trouve.code_region, trouve.code_commune, trouve.commune) == attendu


# ArcGIS répond 200 avec une erreur dans le corps
def test_service_error_is_not_an_address_without_council(
    httpx_mock: HTTPXMock, settings: Settings, medallion_db: Path
) -> None:
    httpx_mock.add_response(json={"error": {"code": 400}})
    with (
        duckdb.connect(str(medallion_db), read_only=True) as connection,
        pytest.raises(GeocodingError, match="sans territoire"),
    ):
        RATTACHEMENTS["GB"](
            Localisation("ici", "GB", 51.5, -0.1), connection, reglages(settings, medallion_db)
        )


# L'ElCom ne publie aucun tarif au-delà de 20 000 MWh
def test_missing_band_has_no_period(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    suisse = {
        "display_name": "Suisse", "lat": "46.8", "lon": "8.2", "place_rank": 4,
        "category": "boundary", "type": "administrative", "addresstype": "country",
        "boundingbox": ["45.8", "47.8", "5.9", "10.5"], "address": {"country_code": "ch"},
    }  # fmt: skip
    httpx_mock.add_response(json=[suisse])
    monkeypatch.setattr(cli, "get_settings", lambda: reglages(settings, medallion_db))

    assert cli.main(["europe", "--adresse", "Suisse", "--conso", "70000"]) == 0
    sortie = capsys.readouterr().out
    assert "non publié" in sortie and "None" not in sortie


def test_council_names_agree_between_sources() -> None:
    assert nom_conseil("Dún Laoghaire-Rathdown") == nom_conseil("DUN LAOGHAIRE RATHDOWN")
    assert nom_conseil("Limerick City & County") == "LIMERICK CITY AND COUNTY"
    assert Rattachement("x", "y", "z").code_repli is None


@pytest.mark.parametrize(
    ("pays", "type_lieu", "rang", "reponse", "attendus"),
    [
        (
            "gb",
            "road",
            26,
            conseil(LAD25CD="E09000033", LAD25NM="Westminster"),
            [
                "Pays : Royaume-Uni",
                "0,2500 €/kWh",
                "DESNZ, au change moyen, 2025-T2 – 2026-T1)",
                "60,0 % des 6 000 entreprises créées en 2022",
                "encore actives en 2025, plus que la moyenne du pays",
                "ONS)",
                "70 à Westminster, 70,0 %",
                "bureaux : 600 £/m² par an, +200 % face à la moyenne d'Angleterre",
                "au niveau de 04/2021",
                "Proche (33 / 11 kV, à 1,1 km) : 2,0 MVA, poste ou réseau amont saturé (SSEN,",
                "Voisin (11 kV, à 2,2 km) : 12,0 MVA (Northern Powergrid, 2026-12)",
                "Supported by Northern Powergrid Open Data",
            ],
        ),
        (
            "ch",
            "city",
            14,
            ZURICH,
            [
                "0,3000 €/kWh",
                "au change moyen, 2027)",
                "65,0 % des entreprises créées en 2021",
                "encore actives en 2024 (Suisse : 63,0 % ; OFS)",
                "50 dans le canton (Zurich), 50,0 %",
                "Habitants de ce territoire",
                "loyer des logements (zone Zürich) : 20,0 CHF/m² par mois, +25 %",
            ],
        ),
        (
            "gb",
            "road",
            26,
            conseil(LAD25CD="N09000003", LAD25NM="Belfast"),
            ["34 à Belfast, 34,0 %", "(Irlande du Nord : 32,0 % ; NISRA, recensement, 2021)"],
        ),
        (
            "ie",
            "road",
            26,
            conseil(ENG_NAME_VALUE="DUBLIN CITY COUNCIL"),
            [
                "45 à Dublin City Council",
                "bureaux : 150 €/m² par an, médiane de 1 200 surfaces, au niveau de 04/2011",
                "pas le loyer demandé aujourd'hui",
            ],
        ),
        (
            "ie",
            "road",
            26,
            conseil(ENG_NAME_VALUE="CORK CITY COUNCIL"),
            ["Loyer des locaux : non disponible pour Cork City Council (Tailte Éireann)"],
        ),
        (
            "de",
            "city",
            12,
            osm("Unterföhring", **{"de:amtlicher_gemeindeschluessel": "09184147"}),
            [
                "30 dans l'arrondissement (Kreis) de la commune, 30,0 %",
                "Survie à 3 ans : non",
                "terrain prêt à bâtir (zone München, Landkreis) : 1 000 €/m², +400 %",
                "2025, 40 ventes)",
                "pas le prix d'un bureau",
            ],
        ),
        (
            "pt",
            "city",
            14,
            osm("Lisboa", **{"ref:ine": "1106"}),
            [
                "Diplômés du supérieur : à Lisboa, 40,0 %",
                "postes de Lisboa (1 en tout)",
                "Alameda (60/10 kV) : 3,5 MVA (E-REDES, 2025)",
                "Prix des locaux : non disponible, aucune source",
            ],
        ),
        (
            "be",
            "city",
            14,
            osm("", {"city": "Gent"}),
            [
                "la Belgique est absente d'Eurostat ; à défaut, radiations de la TVA en 2025 :"
                " 8,0 % des 700 assujettis (Région flamande ; Belgique : 9,0 % ; Statbel)",
                "Diplômés du supérieur : non disponibles",
                "ni maison vendue, prix médian à Gent (Statbel)",
            ],
        ),
        (
            "at",
            "city",
            14,
            osm("Eisenstadt", **{"ref:at:gkz": "10101"}),
            ["terrain à bâtir (Eisenstadt) : 300 €/m², +50 % face à la commune médiane"],
        ),
        (
            "lu",
            "city",
            14,
            osm("Luxembourg", **{"ref:lau2": "0304"}),
            ["ne départage aucune adresse"],
        ),
    ],
)
def test_neighbour_end_to_end(
    httpx_mock: HTTPXMock,
    settings: Settings,
    medallion_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pays: str,
    type_lieu: str,
    rang: int,
    reponse: dict[str, Any],
    attendus: list[str],
) -> None:
    lieu = {
        "display_name": "une adresse",
        "lat": "50.0",
        "lon": "4.0",
        "place_rank": rang,
        "category": "boundary" if type_lieu == "city" else "highway",
        "type": "administrative" if type_lieu == "city" else "residential",
        "boundingbox": ["49.9", "50.1", "3.9", "4.1"],
        "addresstype": type_lieu,
        "address": {"country_code": pays},
    }
    httpx_mock.add_response(json=[lieu])
    httpx_mock.add_response(json=reponse)
    monkeypatch.setattr(cli, "get_settings", lambda: reglages(settings, medallion_db))

    assert cli.main(["europe", "--adresse", "une adresse", "--conso", "350"]) == 0
    sortie = capsys.readouterr().out
    for attendu in attendus:
        assert attendu in sortie, sortie
