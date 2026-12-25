from __future__ import annotations

import re
from pathlib import Path

import duckdb
import httpx
import pytest
from pytest_httpx import HTTPXMock

from ingestion.config import Settings
from ingestion.extract_sitadel import (
    SitadelError,
    telecharger_mouvements,
    telecharger_permis,
    telecharger_surfaces,
)
from ingestion.tests.medallion import DBT_BIN

EN_TETE = (
    '"COMM";"TYPE_DAU";"NUM_DAU";"ETAT_DAU";"DATE_REELLE_AUTORISATION";"DATE_REELLE_DOC";'
    '"DATE_REELLE_DAACT";"SURF_IND_CREEE";"SURF_ENT_CREEE"\n'
)
MIXTE = '"01004";"PC";"00100419A1027";5;"2019-11-29";"2022-11-03";;2125;300\n'
ENTREPOT = '"59183";"PC";"05918324A0004";2;"2024-12-16";;;0;234070\n'
EN_TETE_MOUVEMENTS = '"MOD","DATE_EFF","TYPECOM_AV","COM_AV","TYPECOM_AP","COM_AP"\n'


def test_permis_mixte_garde_une_fois_et_demandeur_jamais_demande(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    httpx_mock.add_response(
        url=re.compile(r".*SURF_IND_CREEE=gt.*"), text="\ufeff" + EN_TETE + MIXTE
    )
    httpx_mock.add_response(
        url=re.compile(r".*SURF_ENT_CREEE=gt.*"), text=EN_TETE + MIXTE + ENTREPOT
    )

    mixte, entrepot = telecharger_permis(settings=settings)

    assert mixte["numero"] == "00100419A1027" and mixte["code_commune"] == "01004"
    assert (mixte["surface_industrie_m2"], mixte["surface_entrepot_m2"]) == (2125.0, 300.0)
    assert mixte["date_ouverture_chantier"] == "2022-11-03" and mixte["date_achevement"] is None
    assert entrepot["surface_entrepot_m2"] == 234_070.0
    for requete in httpx_mock.get_requests():
        assert "DEM" not in requete.url.params["columns"]


@pytest.mark.parametrize(
    ("contenu", "message"), [("a;b\n1;2\n", "colonnes absentes"), (EN_TETE, "aucun permis")]
)
def test_permis_illisibles_refuses(
    httpx_mock: HTTPXMock, settings: Settings, contenu: str, message: str
) -> None:
    httpx_mock.add_response(text=contenu, is_reusable=True)
    with pytest.raises(SitadelError, match=message):
        telecharger_permis(settings=settings)


EN_TETE_SURFACES = '"ANNEE";"COMM";"DESTINATION";"SDP_AUT";"SDP_COM"\n'
SURFACES = (
    '"2025";"59183";"Autres activites - industrie";894;\n'
    '"2024";"59183";"Autres activites - industrie";7964;12466\n'
    '"2024";"59183";"Autres activites - entrepot";925;2159\n'
    '"2012";"59183";"Autres activites - entrepot";0;0\n'
)


def test_surfaces_somment_industrie_et_entrepot_sans_les_zeros(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    httpx_mock.add_response(text=EN_TETE_SURFACES + SURFACES)

    recente, precedente = telecharger_surfaces(settings=settings)

    # Chantiers de la dernière année pas encore publiés : colonne vide
    assert (recente["annee"], recente["surface_commencee_m2"]) == ("2025", 0.0)
    assert precedente == {
        "code_commune": "59183",
        "annee": "2024",
        "surface_non_commencee_m2": 8_889.0,
        "surface_commencee_m2": 14_625.0,
    }


def test_surfaces_vides_refusees(httpx_mock: HTTPXMock, settings: Settings) -> None:
    httpx_mock.add_response(text=EN_TETE_SURFACES)
    with pytest.raises(SitadelError, match="aucune commune"):
        telecharger_surfaces(settings=settings)


def test_millesime_annonce_mais_pas_encore_public_repli_sur_le_precedent(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    httpx_mock.add_response(status_code=400, json={"message": "pas disponible avant"})
    httpx_mock.add_response(
        json={"next_millesime_href": "https://sdes.test/catalogue?datafileMillesime=2026-11"}
    )
    httpx_mock.add_response(text=EN_TETE_SURFACES + SURFACES)

    assert len(telecharger_surfaces(settings=settings)) == 2
    courant, fiche, precedent = httpx_mock.get_requests()
    assert "millesime" not in courant.url.params and not fiche.url.path.endswith("/csv")
    assert precedent.url.params["millesime"] == "2026-11"


@pytest.mark.parametrize("statut", [400, 404])
def test_refus_sans_millesime_precedent_remonte(
    httpx_mock: HTTPXMock, settings: Settings, statut: int
) -> None:
    httpx_mock.add_response(status_code=statut)
    if statut == 400:
        httpx_mock.add_response(json={"next_millesime_href": None})
    with pytest.raises(httpx.HTTPStatusError):
        telecharger_surfaces(settings=settings)


def test_seules_les_fusions_et_changements_de_code_sont_gardes(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    httpx_mock.add_response(
        text=EN_TETE_MOUVEMENTS
        + '"32","2016-01-01","COM","53014","COM","53062"\n'
        # Rétablissement, commune nouvelle vers elle-même, commune devenue déléguée
        + '"21","2014-01-01","COM","89344","COM","89326"\n'
        + '"32","2016-01-01","COM","53062","COM","53062"\n'
        + '"32","2016-01-01","COM","53014","COMD","53014"\n'
    )

    [mouvement] = telecharger_mouvements(settings=settings)

    assert (mouvement["code_avant"], mouvement["code_apres"]) == ("53014", "53062")


def test_mouvements_vides_refuses(httpx_mock: HTTPXMock, settings: Settings) -> None:
    httpx_mock.add_response(text=EN_TETE_MOUVEMENTS)
    with pytest.raises(SitadelError, match="aucune fusion"):
        telecharger_mouvements(settings=settings)


@pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")
def test_gold_par_commune_en_vigueur_sans_permis_annules(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        lignes = connection.execute(
            "select code_insee_commune, annee, nb_permis, nb_grands_permis,"
            " nb_grands_permis_commences, surface_industrie_m2, surface_entrepot_m2,"
            " est_annee_complete from gold.fct_permis_activite_commune order by 1, 2"
        ).fetchall()

    assert lignes == [
        ("01001", 2015, 1, 1, 0, 0.0, 12_000.0, True),
        ("01001", 2026, 1, 0, 0, 600.0, 0.0, False),
        ("69123", 2024, 2, 1, 1, 1_800.0, 4_000.0, True),
        ("69290", 2019, 1, 1, 0, 0.0, 8_000.0, True),
        ("69290", 2020, 1, 0, 0, 700.0, 0.0, True),
    ]
