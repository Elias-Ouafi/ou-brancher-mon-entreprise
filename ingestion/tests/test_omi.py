from __future__ import annotations

import io
import json
import zipfile
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from ingestion import extract_omi
from ingestion.config import Settings
from ingestion.extract_omi import OmiError, lire_quotations, telecharger_quotations

VALEURS = """Quotazioni Immobiliari : Valori di Mercato - Semestre 2026/1
Comune_amm;Comune_descrizione;Sez;Zona;Cod_Tip;Descr_Tipologia;Stato;Stato_prev;Compr_min;Compr_max;Sup_NL_compr;Loc_min;Loc_max;Sup_NL_loc;
F205;MILANO; ;B12;6;Uffici;NORMALE;P;5400;7400;L;25,5;35;L;
F205;MILANO; ;B12;6;Uffici;OTTIMO; ;9200;12800;L;;;;
F205;MILANO; ;B12;20;Abitazioni civili;NORMALE;P;8700;11400;L;26;35;L;
"""


def archive(nom: str = "QI_1_1_20261_VALORI.csv") -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr(nom, VALEURS.encode("latin-1"))
    return tampon.getvalue()


def test_only_business_premises_are_kept() -> None:
    normale, ottimo = lire_quotations(archive(), "2026-S1")

    assert (normale["code_cadastral"], normale["zone"]) == ("F205", "B12")
    assert (normale["etat_dominant"], ottimo["etat_dominant"]) == ("P", "")
    assert (normale["vente_min_eur_m2"], normale["loyer_min_eur_m2_mois"]) == (5_400, 25.5)
    assert ottimo["loyer_min_eur_m2_mois"] is None


@pytest.mark.parametrize("contenu", [b"pas un zip", archive("autre.csv")])
def test_unexpected_archive_is_refused(contenu: bytes) -> None:
    with pytest.raises(OmiError):
        lire_quotations(contenu, "2026-S1")


@pytest.fixture
def reglages(settings: Settings) -> Settings:
    return settings.model_copy(update={"omi_url": "https://omi.test/api", "omi_pause_seconds": 0.0})


def suivi(statut: int) -> list[dict[str, Any]]:
    return [{"progrRich": 77, "statoDettRich": statut}]


def demander(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json=[{"key": 20252}, {"key": 20261}])
    httpx_mock.add_response(method="POST", json=11149)


def test_file_is_awaited_then_downloaded(
    httpx_mock: HTTPXMock, reglages: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(extract_omi, "COMMUNES_ATTENDUES", 1)
    demander(httpx_mock)
    httpx_mock.add_response(json=suivi(0))
    httpx_mock.add_response(json={"result": suivi(2)})
    httpx_mock.add_response(url="https://omi.test/api/rf/77", content=archive())

    lignes = telecharger_quotations(settings=reglages)

    assert {ligne["semestre"] for ligne in lignes} == {"2026-S1"}
    demande = json.loads(httpx_mock.get_requests()[1].content)["request"]
    assert (demande["periodo"], demande["perimetriZona"]) == ("20261", False)
    assert httpx_mock.get_requests()[2].url.params["codiceFiscale"] == "11149"


def test_endless_preparation_is_reported(
    httpx_mock: HTTPXMock, reglages: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(extract_omi, "ATTENTES_MAX", 2)
    demander(httpx_mock)
    httpx_mock.add_response(json=suivi(0))
    httpx_mock.add_response(json=[])

    with pytest.raises(OmiError, match="en préparation"):
        telecharger_quotations(settings=reglages)


def test_truncated_file_is_refused(httpx_mock: HTTPXMock, reglages: Settings) -> None:
    demander(httpx_mock)
    httpx_mock.add_response(json=suivi(2))
    httpx_mock.add_response(url="https://omi.test/api/rf/77", content=archive())

    with pytest.raises(OmiError, match="incomplètes : 1 communes"):
        telecharger_quotations(settings=reglages)


def test_unexpected_answer_is_reported(httpx_mock: HTTPXMock, reglages: Settings) -> None:
    httpx_mock.add_response(json={"erreur": "maintenance"})

    with pytest.raises(OmiError, match="réponse inattendue"):
        telecharger_quotations(settings=reglages)
