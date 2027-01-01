from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from pypdf import PdfReader
from pytest_httpx import HTTPXMock

from ingestion.acces_routier import Acces
from ingestion.config import Settings
from ingestion.diagnostic import (
    PREUVES,
    Diagnostic,
    PlanPrevention,
    completer_en_ligne,
    diagnostic_en_dict,
    formater_diagnostic,
    lire_diagnostic,
    verdict,
)
from ingestion.georisques import RisquesSite
from ingestion.main_oeuvre import MainOeuvre
from ingestion.prix_locaux import EstimationPrix
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from ingestion.urbanisme import PerimetrePlan, Urbanisme, ZoneUrbanisme
from reporting.carte import verdict_carte
from reporting.implantation import generer_rapport_implantation

pytestmark = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")

PLAN = PlanPrevention("P1", "PPRN", "PPRI Loir", "Inondation", "approuvé", None, None)


@pytest.fixture
def lyon(medallion_db: Path) -> Diagnostic:
    return lire_diagnostic(
        territoire("69123", "Lyon", latitude=45.75, longitude=4.85),
        puissance_mw=12,
        conso_mwh=15_000,
        activite="irve",
        database=medallion_db,
    )


def preuves(d: Diagnostic) -> dict[str, str]:
    return {c.nom: c.preuve for c in verdict(d)}


def a_la_precision(d: Diagnostic, precision: str) -> Diagnostic:
    return replace(d, territoire=replace(d.territoire, precision=precision))


def test_reperes_nationaux_et_mesures_de_zone(lyon: Diagnostic, medallion_db: Path) -> None:
    lus = preuves(lyon)
    assert {lus[nom] for nom in ("Raccordement", "Délai", "Carbone", "Facture")} == {"national"}
    assert {lus[nom] for nom in ("Tissu économique", "Trafic")} == {"zone"}
    # Une île a son propre réseau, donc son propre facteur d'émission
    ajaccio = lire_diagnostic(territoire("2A004", "Ajaccio"), database=medallion_db)
    assert preuves(ajaccio)["Carbone"] == "zone"


def test_le_terrain_ne_se_lit_a_l_adresse_qu_avec_un_numero(lyon: Diagnostic) -> None:
    lu = replace(lyon, urbanisme=Urbanisme([ZoneUrbanisme("U", "U")], [], ()))
    assert preuves(lu)["Terrain"] == "adresse"
    assert preuves(a_la_precision(lu, "street"))["Terrain"] == "zone"
    assert preuves(replace(lyon, urbanisme=Urbanisme([], [], ())))["Terrain"] == "inconnu"
    assert preuves(lyon)["Terrain"] == "inconnu"


def test_les_risques_a_l_adresse_ou_ramenes_a_la_commune(lyon: Diagnostic) -> None:
    def avec(distance_m: float) -> Diagnostic:
        perimetre = PerimetrePlan("PPRI Loir", "naturel", distance_m)
        lus = Urbanisme([], [perimetre], ("naturel", "technologique"))
        return replace(lyon, plans_prevention=[PLAN], urbanisme=lus)

    assert preuves(avec(0))["Risques"] == preuves(avec(900))["Risques"] == "adresse"
    for distance_m in (0, 900):
        assert preuves(a_la_precision(avec(distance_m), "street"))["Risques"] == "zone"
    # Urbanisme en panne : reste la liste des plans de la commune
    assert preuves(replace(lyon, plans_prevention=[PLAN]))["Risques"] == "zone"
    sans_plan = replace(lyon, plans_prevention=[])
    for maille, preuve in (("adresse", "adresse"), ("commune", "zone")):
        d = replace(sans_plan, risques=RisquesSite(None, [], maille))
        assert preuves(d)["Risques"] == preuve
    assert preuves(sans_plan)["Risques"] == "zone"
    assert preuves(replace(lyon, plans_prevention=None))["Risques"] == "inconnu"


def test_le_prix_des_locaux_reste_a_la_zone(lyon: Diagnostic) -> None:
    assert lyon.prix_locaux is not None
    for niveau in ("commune", "departement"):
        prix = replace(lyon.prix_locaux, niveau=niveau, estimation=None)
        assert preuves(replace(lyon, prix_locaux=prix))["Prix des locaux"] == "zone"
    estime = replace(lyon.prix_locaux, estimation=EstimationPrix(2000.0, 1500.0, 2600.0))
    assert preuves(replace(lyon, prix_locaux=estime))["Prix des locaux"] == "zone"
    assert preuves(replace(lyon, prix_locaux=None))["Prix des locaux"] == "inconnu"


def test_les_trajets_partent_de_la_voie_ou_du_centre_de_la_commune(lyon: Diagnostic) -> None:
    lu = replace(
        lyon,
        main_oeuvre=MainOeuvre(45, 2, 100_000, 100_000, 300_000, "2023"),
        acces_routier=[Acces("autoroute", "A7", 2.0, 3.0, 5.0)],
    )
    for precision, preuve in (
        ("housenumber", "adresse"),
        ("street", "adresse"),
        ("municipality", "zone"),
    ):
        lus = preuves(a_la_precision(lu, precision))
        assert lus["Compétences"] == lus["Accès"] == preuve


@pytest.mark.httpx_mock(
    assert_all_responses_were_requested=False, can_send_already_matched_responses=True
)
def test_sources_en_panne_dites_non_evaluees(
    lyon: Diagnostic, medallion_db: Path, httpx_mock: HTTPXMock
) -> None:
    httpx_mock.add_exception(httpx.ReadTimeout("délai dépassé"))
    reglages = Settings(_env_file=None, duckdb_path=medallion_db, retry_wait_seconds=0.0)
    d = completer_en_ligne(lyon, settings=reglages)
    lus = preuves(d)
    assert lus["Terrain"] == lus["Accès"] == lus["Compétences"] == "inconnu"
    assert "adresse" not in lus.values()
    for c in verdict(d):
        assert (c.preuve == "inconnu") == (c.etat == "inconnu"), c.nom


def test_la_preuve_se_lit_dans_chaque_sortie(
    lyon: Diagnostic, medallion_db: Path, tmp_path: Path
) -> None:
    d = replace(lyon, urbanisme=Urbanisme([ZoneUrbanisme("U", "U")], [], ()))
    criteres = diagnostic_en_dict(d)["verdict"]["criteres"]
    assert {c["nom"]: c["preuve"] for c in criteres} == preuves(d)
    assert {c["preuve"] for c in criteres} == set(PREUVES)
    # La carte reçoit le libellé, et rien pour un critère non évalué
    assert {c["nom"]: c["preuve"] for c in verdict_carte(d)["criteres"]} == {
        nom: None if p == "inconnu" else PREUVES[p] for nom, p in preuves(d).items()
    }
    texte = formater_diagnostic(d)
    assert "- Terrain (pour information, mesuré à l'adresse) :" in texte
    assert "- Accès (non évalué) :" in texte

    reglages = Settings(_env_file=None, duckdb_path=medallion_db, reports_dir=tmp_path)
    chemin = generer_rapport_implantation(
        d, format="pdf", settings=reglages, output=tmp_path / "essai.pdf"
    )
    pdf = " ".join(" ".join(p.extract_text() for p in PdfReader(chemin).pages).split())
    assert "Mesuré à l'adresse." in pdf and "Mesuré à la commune ou à la zone" in pdf
    assert "Repère national. Repère national" not in pdf
