from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_httpx import HTTPXMock

from ingestion.comparaison import lignes
from ingestion.config import Settings
from ingestion.diagnostic import (
    completer_main_oeuvre,
    diagnostic_en_dict,
    formater_diagnostic,
    lire_diagnostic,
)
from ingestion.diagnostic.formats import nombre_fr
from ingestion.diagnostic.verdict import _critere_competences, phrase_verdict
from ingestion.main_oeuvre import (
    VIVIER_ATOUT,
    VIVIER_FAIBLE,
    MainOeuvre,
    MainOeuvreError,
    lire_isochrone,
    lire_zone_trajet,
)
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from reporting import carte

ISOCHRONE_URL = "https://isochrone.test/isochrone"
avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")
LYON = territoire("69123", "Lyon", latitude=45.76, longitude=4.83)
# Contient les centres de Lyon et de Colombier-Saugnieu, pas L'Abergement-Clémenciat ni Ajaccio
AUTOUR_DE_LYON = [[4.7, 45.6], [5.2, 45.6], [5.2, 45.9], [4.7, 45.9], [4.7, 45.6]]


def test_isochrone_demandee_en_voiture_a_l_arrivee_sur_45_minutes(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    reglages = settings.model_copy(update={"isochrone_url": ISOCHRONE_URL})
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(ISOCHRONE_URL)),
        json={"geometry": {"type": "Polygon", "coordinates": [AUTOUR_DE_LYON]}},
    )

    assert lire_zone_trajet(latitude=45.76, longitude=4.83, settings=reglages) == [[AUTOUR_DE_LYON]]
    parametres = httpx_mock.get_request().url.params
    assert (parametres["point"], parametres["costValue"]) == ("4.83,45.76", "2700")
    assert (parametres["profile"], parametres["direction"]) == ("car", "arrival")


@pytest.fixture
def reglages(medallion_db: Path, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        duckdb_path=medallion_db,
        bronze_dir=tmp_path / "bronze",
        isochrone_url=ISOCHRONE_URL,
        retry_wait_seconds=0.0,
    )


@pytest.mark.parametrize(
    ("diplomes", "niveau"),
    [
        (VIVIER_FAIBLE - 1, "point faible"),
        (VIVIER_FAIBLE, "dans la moyenne"),
        (VIVIER_ATOUT - 1, "dans la moyenne"),
        (VIVIER_ATOUT, "atout"),
    ],
)
def test_niveau_du_vivier_hors_conclusion(diplomes: int, niveau: str) -> None:
    d = SimpleNamespace(
        main_oeuvre=MainOeuvre(45, 2, diplomes, 0, 2e6, "2023"),
        postes=None,
        territoire=SimpleNamespace(est_precis=True),
    )
    critere = _critere_competences(d)
    assert critere.valeur.endswith(f" min, {niveau}")
    assert "moins de 130 000" in critere.detail and "plus de 760 000" in critere.detail
    assert phrase_verdict([critere]).startswith("Poursuivre l'étude")


# Une grande tuile « Compétences » doit dire la même chose que le verdict
def test_la_carte_reprend_les_reperes_du_vivier() -> None:
    page = carte.gabarit()
    assert f"competences: [{VIVIER_FAIBLE}, {VIVIER_ATOUT}]" in page
    assert f"{nombre_fr(VIVIER_FAIBLE)} et {nombre_fr(VIVIER_ATOUT)}" in page


@avec_dbt
def test_diplomes_sommes_dans_l_isochrone_et_recrutements_du_departement(
    httpx_mock: HTTPXMock, reglages: Settings
) -> None:
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(ISOCHRONE_URL)),
        json={"geometry": {"type": "Polygon", "coordinates": [AUTOUR_DE_LYON]}},
    )
    diagnostic = completer_main_oeuvre(lire_diagnostic(LYON, settings=reglages), settings=reglages)

    m = diagnostic.main_oeuvre
    assert (m.nb_communes, m.nb_superieur, m.nb_cap_bep_bac) == (2, 250_700.0, 101_100.0)
    texte = formater_diagnostic(diagnostic)
    assert (
        "Main-d'œuvre : 250 700 diplômés du supérieur et 101 100 titulaires d'un CAP-BEP ou d'un"
        " bac, parmi 452 500 habitants de 15 ans ou plus (2 communes à moins de 45 min en"
        " voiture, recensement 2023)" in texte
    )
    # Le métier hors seed (A0X40) n'est pas compté
    assert "400 projets de recrutement en 2026" in texte
    assert "dont 75,0 % jugés difficiles" in texte
    assert "1 des 4 croisements bassin-métier sont sous secret statistique" in texte
    sortie = diagnostic_en_dict(diagnostic)
    assert sortie["main_oeuvre"]["nb_communes"] == 2
    # Le contour sert à la carte, pas à la sortie JSON
    assert diagnostic.zone_trajet == [[AUTOUR_DE_LYON]] and "zone_trajet" not in sortie
    tableau = {ligne.indicateur: ligne.valeurs for ligne in lignes([diagnostic, diagnostic])}
    assert tableau["Main-d'œuvre à 45 min"][0] == (
        "dans la moyenne : 250 700 du supérieur, 101 100 CAP-BEP ou bac"
    )
    assert tableau["Recrutements techniques (BMO)"][0] == "400 projets, 75,0 % difficiles"


@avec_dbt
def test_diplomes_rapportes_aux_postes_du_projet(httpx_mock: HTTPXMock, reglages: Settings) -> None:
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(ISOCHRONE_URL)),
        json={"geometry": {"type": "Polygon", "coordinates": [AUTOUR_DE_LYON]}},
    )
    lu = lire_diagnostic(LYON, postes=20_000, settings=reglages)
    diagnostic = completer_main_oeuvre(lu, settings=reglages)

    attendu = "13 du supérieur, 5,1 CAP-BEP ou bac, pour 20 000 postes"
    assert f"Diplômés par poste à pourvoir : {attendu}" in formater_diagnostic(diagnostic)
    tableau = {ligne.indicateur: ligne.valeurs for ligne in lignes([diagnostic, lu])}
    assert tableau["Diplômés par poste"][0] == attendu
    # Zone à 45 min non consultée : le dire plutôt que taire l'option
    assert tableau["Diplômés par poste"][1].startswith("non disponible")
    ratio = diagnostic_en_dict(diagnostic)["diplomes_par_poste"]
    assert ratio == {"superieur": 12.535, "cap_bep_bac": 5.055}


@avec_dbt
def test_aucune_commune_recensee_dans_l_isochrone_est_dite_non_disponible(
    httpx_mock: HTTPXMock, reglages: Settings
) -> None:
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(ISOCHRONE_URL)),
        json={"geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}},
    )
    diagnostic = completer_main_oeuvre(lire_diagnostic(LYON, settings=reglages), settings=reglages)

    assert "Main-d'œuvre : non disponible : aucune commune recensée" in formater_diagnostic(
        diagnostic
    )
    main_oeuvre = next(
        x for x in lignes([diagnostic, diagnostic]) if x.indicateur == "Main-d'œuvre à 45 min"
    )
    assert main_oeuvre.valeurs[0] == "non disponible"
    assert replace(diagnostic, postes=80).diplomes_par_poste is None


# Une zone coupée par un fleuve ou une île arrive en plusieurs polygones
@pytest.mark.parametrize(
    ("geometrie", "zone"),
    [
        (
            {"type": "Polygon", "coordinates": [[[1, 2, 30], [3, 4, 30]]]},
            [[[[1, 2], [3, 4]]]],
        ),
        (
            {"type": "MultiPolygon", "coordinates": [[[[1, 2], [3, 4]]], [[[5, 6]]]]},
            [[[[1, 2], [3, 4]]], [[[5, 6]]]],
        ),
        ({"type": "Point", "coordinates": [1, 2]}, None),
        ({"type": "Polygon", "coordinates": []}, None),
        (None, None),
    ],
)
def test_isochrone_entiere_ou_refusee(geometrie: dict | None, zone: list | None) -> None:
    if zone is None:
        with pytest.raises(MainOeuvreError):
            lire_isochrone({"geometry": geometrie})
    else:
        assert lire_isochrone({"geometry": geometrie}) == zone
