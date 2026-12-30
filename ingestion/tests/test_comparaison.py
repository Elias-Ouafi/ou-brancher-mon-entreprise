from __future__ import annotations

import csv
import io
import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from ingestion import cli
from ingestion.acces_routier import Acces
from ingestion.comparaison import (
    communs,
    comparaison_en_csv,
    comparaison_en_json,
    comparaison_en_markdown,
    formater_comparaison,
    lignes,
    limites,
    partager,
)
from ingestion.config import Settings
from ingestion.diagnostic import Diagnostic, lire_diagnostic
from ingestion.eau import SituationEau, ZoneRestriction
from ingestion.georisques import lire_gaspar, lire_rapport
from ingestion.solaire import Batiment, Productible
from ingestion.tests.conftest import FIXTURES_DIR
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from ingestion.zones_activite import ZoneActivite

dbt_requis = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


def _rapport_lyon():
    return lire_rapport(
        json.loads((FIXTURES_DIR / "georisques_rapport_lyon.json").read_text(encoding="utf-8"))
    )


# Lyon (sites, contraintes, postes) et la Corse-du-Sud (hors réseau RTE)
def _diagnostics(medallion_db: Path, **options: Any) -> list[Diagnostic]:
    return [
        lire_diagnostic(
            territoire("69123", "Lyon", latitude=45.7637, longitude=4.8357),
            database=medallion_db,
            **options,
        ),
        lire_diagnostic(
            territoire("2A004", "Ajaccio", latitude=41.9192, longitude=8.7386),
            database=medallion_db,
            **options,
        ),
    ]


def _valeurs(tableau: list[Any], indicateur: str) -> list[str]:
    return next(ligne.valeurs for ligne in tableau if ligne.indicateur == indicateur)


@dbt_requis
def test_rows_depend_on_the_address_only(medallion_db: Path) -> None:
    tableau = lignes(_diagnostics(medallion_db))

    assert [ligne.indicateur for ligne in tableau] == [
        "Survie à 3 ans (Sirene)",
        "Facteurs",
        "Brancher ici ?",
        "Démarche suivante",
        "Territoire",
        "Géocodage",
        "Zonage d'urbanisme",
        "Plans de prévention",
        "Recrutements techniques (BMO)",
        "Locaux d'activité (vente DVF)",
        "Tissu économique (Flores)",
        "Électricité décarbonée",
        "Industrie : commune",
        "Industrie : département",
        "Région : couverture",
        "Contraintes RTE (3-5 ans)",
        "Postes RTE du département",
        "Zone prioritaire RTE",
        "Site clé en main (France 2030)",
        "Friches (Cartofriches)",
        "Réseau de chaleur (France Chaleur Urbaine)",
        "Parking à solariser (APER)",
    ]
    lyon, corse = _valeurs(tableau, "Brancher ici ?")
    assert lyon.startswith("À lever d'abord")
    assert "carbone" in corse
    assert _valeurs(tableau, "Contraintes RTE (3-5 ans)") == [
        "3, dont 2 plus de 75 fois par an",
        "réseau hors RTE",
    ]
    assert _valeurs(tableau, "Électricité décarbonée") == [
        "oui, 51,9 gCO₂e/kWh (France continentale)",
        "non, 594 gCO₂e/kWh (Corse)",
    ]
    assert _valeurs(tableau, "Postes RTE du département") == [
        "3 (HTB1 1, HTB2 1, HTB3 1)",
        "aucun (réseau hors RTE)",
    ]
    lyon, corse = _valeurs(tableau, "Zone prioritaire RTE")
    assert lyon.startswith("Vallée de la chimie, à 7 km ; capacité 2029")
    assert corse == "aucune (réseau hors RTE)"


@dbt_requis
def test_risk_rows_appear_once_georisques_was_asked(medallion_db: Path) -> None:
    lyon, corse = _diagnostics(medallion_db)
    gaspar = json.loads((FIXTURES_DIR / "georisques_gaspar_ajaccio.json").read_text("utf-8"))
    diagnostics = [
        replace(lyon, risques=_rapport_lyon()),
        replace(
            corse,
            risques=replace(
                _rapport_lyon(), risques=lire_gaspar(gaspar, {"2A004"}), maille="commune"
            ),
        ),
    ]
    tableau = lignes(diagnostics)

    naturels = _valeurs(tableau, "Risques naturels")
    assert naturels[0].startswith("Inondation, Remontée de nappe, Séisme (faible)")
    assert naturels[1].startswith("commune seulement : Feu de forêt")
    assert _valeurs(tableau, "Non évalués à l'adresse") == ["Rupture de barrage", "—"]


@dbt_requis
def test_unreachable_georisques_is_said_in_the_table(medallion_db: Path) -> None:
    diagnostics = [replace(d, risques_erreur="coupure") for d in _diagnostics(medallion_db)]
    assert (
        _valeurs(lignes(diagnostics), "Risques naturels")
        == ["non évalués (Géorisques injoignable)"] * 2
    )


@dbt_requis
def test_on_demand_sources_get_one_short_row_each(medallion_db: Path) -> None:
    lyon, corse = _diagnostics(medallion_db)
    lyon = replace(
        lyon,
        eau=SituationEau([ZoneRestriction("SUP", "Rhône", "crise", date(2026, 9, 30), 3, None)]),
        nb_zones_activite=2,
        zones_activite=[ZoneActivite("ZI Nord", 0.0, 40, contient_adresse=True)],
        acces_routier=[
            Acces("autoroute", "A7", 1.2, None, None),
            Acces("port", "Lyon Édouard Herriot", 4.0, 6.5, 12),
        ],
        batiment=Batiment("Industriel", None, 3200, 9.0, contient_adresse=True, distance_m=0),
        productible=Productible(1250, 36, 0),
        solaire_consulte=True,
    )
    # Ajaccio : aucune source à la demande consultée, sauf l'eau, injoignable
    corse = replace(corse, eau_erreur="coupure")
    tableau = lignes([lyon, corse])

    assert _valeurs(tableau, "Restrictions d'eau (VigiEau)") == [
        "crise en vigueur jusqu'au 30/09/2026 ; usages très réduits ou suspendus",
        "non consultées (VigiEau injoignable)",
    ]
    assert _valeurs(tableau, "Zones d'activité (BD TOPO)") == [
        "2 à moins de 5 km ; ZI Nord (adresse dedans)",
        "—",
    ]
    assert _valeurs(tableau, "Accès routier (voiture)") == [
        "autoroute A7 à 1 km à vol d'oiseau ; port à 12 min",
        "—",
    ]
    assert _valeurs(tableau, "Bâtiment et solaire (PVGIS)") == [
        "industriel, 3 200 m² au sol ; 1 250 kWh/kWc/an",
        "—",
    ]
    codes = {code for code, _ in limites([lyon, corse], tableau)}
    assert {"restrictions_eau", "zones_activite", "acces_routier",
            "solaire", "friches"} <= codes  # fmt: skip


@dbt_requis
def test_address_independent_figures_are_given_once(medallion_db: Path) -> None:
    diagnostics = _diagnostics(medallion_db, puissance_mw=12, conso_mwh=350)
    texte = "\n".join(communs(diagnostics))

    assert texte.count("Puissance 12 MW → HTA") == 1
    assert texte.count("Données chargées le 01/07/2026") == 1
    assert "Prix de l'électricité pour l'entreprise" in texte
    assert "Carbone du réseau et coût horaire d'un profil type" in texte
    # Le verdict carbone dépend du territoire : il n'est pas répété sous le tableau
    assert "Électricité du réseau" not in texte
    # Une adresse en Corse : les prix communs valent pour la métropole continentale
    assert "valent pour la métropole continentale" in texte
    assert texte.count("Obligation solaire : bâtiment neuf") == 1
    # Ajaccio garde le seuil national des parkings ; la toiture existante attend la BD TOPO
    assert _valeurs(lignes(diagnostics), "Parking à solariser (APER)") == ["plus de 1 500 m²"] * 2
    assert "Toiture existante (L171-5)" not in [ligne.indicateur for ligne in lignes(diagnostics)]


@dbt_requis
def test_every_limit_is_listed_once(medallion_db: Path) -> None:
    diagnostics = _diagnostics(medallion_db, puissance_mw=12)
    diagnostics = [replace(d, risques=_rapport_lyon()) for d in diagnostics]
    tableau = lignes(diagnostics)
    codes = [code for code, _ in limites(diagnostics, tableau)]

    assert len(codes) == len(set(codes))
    assert {"pression_industrielle", "zones_raccordement_rte", "risques_site",
            "capacite_raccordement", "prix_entreprise"} <= set(codes)  # fmt: skip


@dbt_requis
def test_text_table_wraps_into_columns(medallion_db: Path) -> None:
    texte = formater_comparaison(_diagnostics(medallion_db), largeur=100)

    assert texte.startswith("COMPARAISON DE 2 ADRESSES (sans classement)")
    lignes_tableau = texte[: texte.index("IDENTIQUE POUR TOUTES")].splitlines()
    assert max(len(ligne) for ligne in lignes_tableau) <= 100
    assert "LIMITES" in texte


@dbt_requis
def test_markdown_csv_and_json_carry_the_same_rows(medallion_db: Path) -> None:
    diagnostics = _diagnostics(medallion_db)
    nb_lignes = len(lignes(diagnostics))
    differentes, identiques = partager(lignes(diagnostics))
    assert len(differentes) + len(identiques) == nb_lignes

    # Le tableau ne garde que ce qui départage ; l'identique est listé dessous, une fois
    markdown = comparaison_en_markdown(diagnostics)
    assert markdown.count("\n| ") == len(differentes) + 1
    for ligne in identiques:
        assert f"\n- {ligne.indicateur} : {ligne.valeurs[0]}" in markdown

    lecteur = list(csv.reader(io.StringIO(comparaison_en_csv(diagnostics)), delimiter=";"))
    adresses = ["1 rue de test, Lyon", "1 rue de test, Ajaccio"]
    assert lecteur[0] == ["indicateur", *adresses, "identique", "limite"]
    assert len(lecteur) == nb_lignes + 1
    par_nom = {rangee[0]: rangee[1:] for rangee in lecteur}
    assert par_nom["Territoire"][2:] == ["non", ""]
    assert par_nom["Industrie : commune"][3].startswith("Ne compte que les sites raccordés")
    assert [rangee[3] for rangee in lecteur[1:]] == ["non"] * len(differentes) + ["oui"] * len(
        identiques
    )

    contenu = json.loads(comparaison_en_json(diagnostics))
    assert len(contenu["tableau"]) == nb_lignes
    assert len(contenu["diagnostics"]) == 2


def test_gaspar_subtypes_read_alone_get_their_type() -> None:
    payload = {
        "data": [
            {
                "code_insee": "69123",
                "risques_detail": [
                    {"num_risque": "11", "libelle_risque_long": "Inondation"},
                    {"num_risque": "112", "libelle_risque_long": "Par une crue lente"},
                    {"num_risque": "17", "libelle_risque_long": "Phénomène atmosphérique"},
                    {"num_risque": "172", "libelle_risque_long": "Tempête et grains (vent)"},
                ],
            }
        ]
    }
    assert [r.libelle for r in lire_gaspar(payload, {"69123"})] == [
        "Inondation par une crue lente",
        "Tempête et grains (vent)",
    ]


def _ban(httpx_mock: HTTPXMock, label: str, citycode: str, city: str, context: str) -> None:
    httpx_mock.add_response(
        json={
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [4.85, 45.75]},
                    "properties": {
                        "label": label,
                        "score": 0.95,
                        "type": "housenumber",
                        "citycode": citycode,
                        "city": city,
                        "postcode": "00000",
                        "context": context,
                    },
                }
            ],
        }
    )


@pytest.fixture
def reglages(settings: Settings, medallion_db: Path) -> Settings:
    return settings.model_copy(
        update={"ban_base_url": "https://ban.test/geocodage", "duckdb_path": medallion_db}
    )


@dbt_requis
@pytest.mark.usefixtures("urbanisme_injoignable")
def test_compare_command_writes_a_spreadsheet(
    httpx_mock: HTTPXMock, reglages: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _ban(httpx_mock, "10 Rue A 69003 Lyon", "69383", "Lyon", "69, Rhône, Auvergne-Rhône-Alpes")
    _ban(httpx_mock, "1 Cours B 20000 Ajaccio", "2A004", "Ajaccio", "2A, Corse-du-Sud, Corse")
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)
    sortie = tmp_path / "comparaison.csv"

    code = cli.main(
        ["compare", "--adresse", "A", "--adresse", "B", "--sans-risques", "--sans-carte",
         "--format", "csv", "--output", str(sortie)]
    )  # fmt: skip

    assert code == 0
    assert sortie.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "Brancher ici ?" in sortie.read_text(encoding="utf-8-sig")
    entete = sortie.read_text(encoding="utf-8-sig").splitlines()[0]
    assert entete == "indicateur;10 Rue A 69003 Lyon;1 Cours B 20000 Ajaccio;identique;limite"


# L'ordre des lignes suit le projet : une station de recharge regarde d'abord le trafic
@dbt_requis
def test_le_trafic_ouvre_la_comparaison_des_bornes(medallion_db: Path) -> None:
    def suite(activite: str) -> list[str]:
        noms = [x.indicateur for x in lignes(_diagnostics(medallion_db, activite=activite))]
        return noms[noms.index("Plans de prévention") + 1 :]

    assert suite("irve")[0] == "Trafic à proximité"
    assert suite("data-center")[0] == "Locaux d'activité (vente DVF)"
    assert "Trafic à proximité" not in suite("data-center")


# Deux fois la même adresse : seule la conclusion reste dans le tableau
@dbt_requis
def test_seule_la_conclusion_reste_quand_tout_est_identique(medallion_db: Path) -> None:
    lyon = _diagnostics(medallion_db)[0]
    differentes, identiques = partager(lignes([lyon, lyon]))
    assert [ligne.indicateur for ligne in differentes] == ["Brancher ici ?"]
    assert "Territoire" in [ligne.indicateur for ligne in identiques]


# La comparaison épingle toutes ses adresses sur la carte, sauf avec --sans-carte
@dbt_requis
@pytest.mark.usefixtures("urbanisme_injoignable")
@pytest.mark.parametrize(("option", "epinglees"), [([], 2), (["--sans-carte"], 0)])
def test_compare_pins_every_address_on_the_map(
    httpx_mock: HTTPXMock,
    reglages: Settings,
    monkeypatch: pytest.MonkeyPatch,
    option: list[str],
    epinglees: int,
) -> None:
    _ban(httpx_mock, "10 Rue A 69003 Lyon", "69383", "Lyon", "69, Rhône, Auvergne-Rhône-Alpes")
    _ban(httpx_mock, "1 Cours B 20000 Ajaccio", "2A004", "Ajaccio", "2A, Corse-du-Sud, Corse")
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)
    placees: list[int] = []
    monkeypatch.setattr(
        cli, "_placer_sur_carte", lambda diagnostics, _: placees.append(len(diagnostics))
    )

    code = cli.main(["compare", "--adresse", "A", "--adresse", "B", "--sans-risques", *option])

    assert code == 0
    assert placees == ([epinglees] if epinglees else [])


def test_compare_takes_the_same_project_options_as_diagnose() -> None:
    args = cli.build_parser().parse_args(
        ["compare", "--adresse", "A", "--adresse", "B", "--conso", "350", "--ca", "2 000 000",
         "--va", "800000", "--surface", "400", "--courbe", "courbe.csv"]
    )  # fmt: skip
    assert (args.conso, args.ca, args.va, args.surface) == (350, 2_000_000, 800_000, 400)
    assert args.courbe == "courbe.csv"


@pytest.mark.parametrize("nb", [1, 7])
def test_compare_needs_two_to_six_addresses(nb: int) -> None:
    arguments = ["compare", "--sans-risques"]
    for i in range(nb):
        arguments += ["--adresse", f"adresse {i}"]
    assert cli.main(arguments) == 1


@dbt_requis
@pytest.mark.usefixtures("urbanisme_injoignable")
def test_compare_names_the_address_it_cannot_geocode(
    httpx_mock: HTTPXMock,
    reglages: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _ban(httpx_mock, "10 Rue A 69003 Lyon", "69383", "Lyon", "69, Rhône, Auvergne-Rhône-Alpes")
    httpx_mock.add_response(json={"type": "FeatureCollection", "features": []})
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)

    assert cli.main(["compare", "--adresse", "A", "--adresse", "nulle part", "--sans-risques"]) == 1
    assert "'nulle part'" in caplog.text
