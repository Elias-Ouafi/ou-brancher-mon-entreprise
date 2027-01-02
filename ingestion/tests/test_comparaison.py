from __future__ import annotations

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


# Deux fois la même adresse : seule la conclusion reste dans le tableau
@dbt_requis
def test_seule_la_conclusion_reste_quand_tout_est_identique(medallion_db: Path) -> None:
    lyon = _diagnostics(medallion_db)[0]
    differentes, identiques = partager(lignes([lyon, lyon]))
    assert [ligne.indicateur for ligne in differentes] == ["Brancher ici ?"]
    assert "Territoire" in [ligne.indicateur for ligne in identiques]


# L'ordre des lignes suit le projet : une station de recharge regarde d'abord le trafic
@dbt_requis
def test_le_trafic_ouvre_la_comparaison_des_bornes(medallion_db: Path) -> None:
    def suite(activite: str) -> list[str]:
        noms = [x.indicateur for x in lignes(_diagnostics(medallion_db, activite=activite))]
        return noms[noms.index("Plans de prévention") + 1 :]

    assert suite("irve")[0] == "Trafic à proximité"
    assert suite("data-center")[0] == "Locaux d'activité (vente DVF)"
    assert "Trafic à proximité" not in suite("data-center")
