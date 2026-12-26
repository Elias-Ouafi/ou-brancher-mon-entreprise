from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from ingestion.config import Settings
from ingestion.diagnostic import (
    Critere,
    Diagnostic,
    PlanPrevention,
    completer_essentiel,
    essentiel_en_dict,
    formater_essentiel,
    lire_diagnostic,
    phrase_verdict,
    verdict,
)
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from ingestion.urbanisme import (
    PerimetrePlan,
    Urbanisme,
    UrbanismeError,
    ZoneUrbanisme,
    lire_urbanisme,
    plans_tous_publies,
)

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")

LAT, LON = 45.75, 4.85
REGLAGES = Settings(_env_file=None, apicarto_gpu_base_url="https://gpu.test/")


def _zone(typezone: str, libelle: str) -> dict[str, Any]:
    return {"type": "Feature", "properties": {"typezone": typezone, "libelle": libelle}}


# Carré de 0,01° dont le bord ouest est à `ecart` degrés à l'est de l'adresse
def _plan(nom: str, ecart: float) -> dict[str, Any]:
    o, e, s, n = LON + ecart, LON + ecart + 0.01, LAT - 0.005, LAT + 0.005
    anneau = [[o, s], [e, s], [e, n], [o, n], [o, s]]
    return {
        "type": "Feature",
        "geometry": {"type": "MultiPolygon", "coordinates": [[anneau]]},
        "properties": {"nomsuplitt": nom},
    }


def _repondre(
    mock: HTTPXMock, zones: list | None, pm1: list | None = None, pm3: list | None = None
) -> None:
    def reponse(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("zone-urba"):
            features = zones
        else:
            features = {"PM1": pm1, "PM3": pm3}[request.url.params["categorie"]]
        if features is None:
            return httpx.Response(500)
        return httpx.Response(200, json={"type": "FeatureCollection", "features": features})

    mock.add_callback(reponse, is_reusable=True)


def test_zonage_et_perimetres_du_plus_proche_au_plus_loin(httpx_mock: HTTPXMock) -> None:
    _repondre(
        httpx_mock,
        [_zone("U", "UI"), _zone("U", "UI")],
        [_plan("PPRI loin", 0.02), _plan("PPRI ici", -0.005)],
        [_plan("PPRT bord", 0.001)],
    )
    u = lire_urbanisme(latitude=LAT, longitude=LON, settings=REGLAGES)

    assert u.zones == [ZoneUrbanisme("UI", "U")]
    assert [p.nom for p in u.perimetres] == ["PPRI ici", "PPRT bord", "PPRI loin"]
    assert u.perimetres[0].distance_m == 0
    # 0,001° de longitude à 45,75° de latitude : environ 78 m
    assert u.perimetres[1].distance_m == pytest.approx(78, abs=2)
    assert [p.nom for p in u.touches] == ["PPRI ici", "PPRT bord"]
    assert u.familles_lues == ("naturel", "technologique")


# Une couche en panne n'efface pas les autres ; toutes en panne, l'échec est dit
def test_lecture_partielle_puis_panne_totale(httpx_mock: HTTPXMock) -> None:
    _repondre(httpx_mock, [_zone("N", "Nb")], None, [])
    u = lire_urbanisme(latitude=LAT, longitude=LON, settings=REGLAGES)
    assert u.zones == [ZoneUrbanisme("Nb", "N")]
    assert u.familles_lues == ("technologique",)


def test_panne_totale(httpx_mock: HTTPXMock) -> None:
    _repondre(httpx_mock, None)
    with pytest.raises(UrbanismeError):
        lire_urbanisme(latitude=LAT, longitude=LON, settings=REGLAGES)


@pytest.mark.parametrize(
    ("type_zone", "fermee"),
    [("U", False), ("AUc", False), ("AUs", True), ("A", True), ("N", True), ("Nh", True)],
)
def test_zones_fermees_a_la_construction(type_zone: str, fermee: bool) -> None:
    assert ZoneUrbanisme("x", type_zone).est_fermee is fermee


LUES = ("naturel", "technologique")


# « Hors périmètre » ne se dit que si chaque plan de la commune est reconnu par son nom
@pytest.mark.parametrize(
    ("plans", "publies", "lues", "attendu"),
    [
        ([("PPRN", "PPRi-Loir", "Inondation")], ["PPRI Vallée du Loir"], LUES, True),
        # Le plan d'une commune voisine ne prouve rien
        ([("PPRN", "PPRI Le Haillan", "Inondation")], ["PPRI - Eysines"], LUES, False),
        # Un second plan non publié suffit à garder l'alerte
        (
            [("PPRN", "PPRI Loir", "Inondation"), ("PPRN", "PPRI Meurthe", "Inondation")],
            ["PPRI Vallée du Loir"],
            LUES,
            False,
        ),
        # Deux plans ne peuvent pas être reconnus dans le même périmètre
        (
            [("PPRN", "PPRI Loir", "Inondation"), ("PPRN", "PPR Loir", "Inondation")],
            ["PPRI Loir"],
            LUES,
            False,
        ),
        # Deux aléas déclarés, un seul publié
        (
            [("PPRN", "PPR Metz", "Inondation, Mouvement de terrain")],
            ["PPRi commune de Metz"],
            LUES,
            False,
        ),
        # Un nom sans rien de propre ne se reconnaît pas
        ([("PPRN", "PPRI", "Inondation")], ["PPRI"], LUES, False),
        ([("PPRN", "PPRI Loir", "Inondation")], ["PPRI Loir"], ("technologique",), False),
        ([("PPRT", "PPRT Loir", "")], ["PPRI Loir"], LUES, False),
    ],
)
def test_hors_perimetre_demande_une_preuve(
    plans: list, publies: list[str], lues: tuple[str, ...], attendu: bool
) -> None:
    perimetres = [PerimetrePlan(nom, "naturel", 900.0) for nom in publies]
    assert plans_tous_publies(plans, Urbanisme([], perimetres, lues)) is attendu


def _critere(d: Diagnostic, nom: str) -> Critere:
    return next(c for c in verdict(d) if c.nom == nom)


@avec_dbt
def test_le_terrain_agricole_est_un_obstacle(medallion_db: Path) -> None:
    lyon = lire_diagnostic(territoire("69123", "Lyon"), database=medallion_db)

    def terrain(*types: str) -> Critere:
        zones = [ZoneUrbanisme(t, t) for t in types]
        return _critere(replace(lyon, urbanisme=Urbanisme(zones, [], ())), "Terrain")

    assert terrain("A").etat == "obstacle"
    assert terrain("A", "U").etat == "attention"
    # Une zone urbaine n'est jamais « favorable » : le règlement peut exclure l'activité
    assert terrain("U").etat == "info"
    assert (terrain().etat, terrain().valeur) == ("inconnu", "aucun zonage publié")
    assert _critere(lyon, "Terrain").valeur == "zonage non lu"
    # Sans numéro, le point n'est que le milieu de la rue : l'obstacle ne s'affirme pas
    rue = replace(lyon.territoire, precision="street")
    lyon_rue = replace(lyon, territoire=rue, urbanisme=Urbanisme([ZoneUrbanisme("A", "A")], [], ()))
    critere = _critere(lyon_rue, "Terrain")
    assert critere.etat == "attention" and "préciser le numéro" in critere.detail
    agricole = replace(lyon, urbanisme=Urbanisme([ZoneUrbanisme("A", "A")], [], ()))
    assert phrase_verdict(verdict(agricole)).startswith("Obstacle relevé : terrain")


@avec_dbt
def test_les_risques_se_lisent_a_l_adresse(medallion_db: Path) -> None:
    base = lire_diagnostic(territoire("69123", "Lyon"), database=medallion_db)
    plan = PlanPrevention("P1", "PPRN", "PPRI Loir", "Inondation", "approuvé", None, None)
    lyon = replace(base, plans_prevention=[plan])

    def risques(d: Diagnostic, distance: float) -> Critere:
        perimetre = PerimetrePlan("PPRI Loir", "naturel", distance)
        return _critere(replace(d, urbanisme=Urbanisme([], [perimetre], LUES)), "Risques")

    assert risques(lyon, 0).valeur == "dans le périmètre d'un plan"
    assert risques(lyon, 120).valeur == "au bord du périmètre d'un plan"
    assert risques(lyon, 0).etat == risques(lyon, 120).etat == "attention"
    loin = risques(lyon, 900)
    assert (loin.etat, loin.valeur) == ("info", "hors du périmètre publié des plans")
    rue = replace(lyon, territoire=replace(lyon.territoire, precision="street"))
    assert risques(rue, 900).etat == "attention"
    # Un plan seulement prescrit n'a pas encore de périmètre opposable : l'alerte reste
    prescrit = replace(lyon, plans_prevention=[replace(plan, etat="prescrit")])
    assert risques(prescrit, 900).etat == "attention"
    # Le périmètre d'un plan voisin compte, même si la commune n'en a aucun
    assert risques(replace(lyon, plans_prevention=[]), 0).etat == "attention"


# La réponse courte lit aussi le zonage : elle conclut comme le diagnostic complet
@avec_dbt
def test_essentiel_lit_le_zonage(httpx_mock: HTTPXMock, medallion_db: Path) -> None:
    _repondre(httpx_mock, [_zone("A", "Ap")], [_plan("PPRI du Rhône", -0.005)], [])
    reglages = REGLAGES.model_copy(update={"duckdb_path": medallion_db})
    d = completer_essentiel(
        lire_diagnostic(
            territoire("69123", "Lyon", latitude=LAT, longitude=LON), settings=reglages
        ),
        settings=reglages,
    )

    texte = formater_essentiel(d)
    assert "Zonage d'urbanisme : zone agricole (Ap)" in texte
    assert "PPRI du Rhône (adresse dedans)" in texte
    assert "Obstacle relevé : terrain ; à lever aussi : risques" in texte
    json = essentiel_en_dict(d)
    assert json["urbanisme"]["zones"][0]["type_zone"] == "A"
    assert "urbanisme" in json["limites"]
    assert "changer de terrain" in json["verdict"]["demarche"]


# Une adresse connue à la commune pointe la mairie : son zonage ne se lit pas
@avec_dbt
def test_pas_de_zonage_pour_une_adresse_a_la_commune(medallion_db: Path) -> None:
    mairie = replace(territoire("69123", "Lyon"), precision="municipality")
    d = completer_essentiel(lire_diagnostic(mairie, database=medallion_db))
    assert d.urbanisme is None and "commune seulement" in (d.urbanisme_erreur or "")
    assert _critere(d, "Terrain").etat == "inconnu"
