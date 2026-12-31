from __future__ import annotations

from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from ingestion import extract_diplomes_ue
from ingestion.config import Settings
from ingestion.extract_diplomes_ue import (
    DiplomesUeError,
    lire_espagne,
    lire_italie,
    lire_pays_bas,
    telecharger_diplomes_ue,
)

ESPAGNE = """\ufeffNacionalidad;Total Nacional;Municipios;Sexo;Nivel de estudios;Unidades;Total
TOTAL;Total Nacional;;Ambos sexos;TOTAL;Personas;2.000
TOTAL;Total Nacional;;Ambos sexos;Educación Superior;Personas;500
TOTAL;Total Nacional;;Ambos sexos;No aplicable (menor de 15 años);Personas;400
TOTAL;Total Nacional;08019 Barcelona;Ambos sexos;TOTAL;Personas;1.100
TOTAL;Total Nacional;08019 Barcelona;Ambos sexos;Educación Superior;Personas;450
TOTAL;Total Nacional;08019 Barcelona;Ambos sexos;No aplicable (menor de 15 años);Personas;100
TOTAL;Total Nacional;08019 Barcelona;Mujeres;Educación Superior;Personas;999
Extranjera;Total Nacional;08019 Barcelona;Ambos sexos;Educación Superior;Personas;999
""".encode()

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


def observation(code: str, niveau: str, valeur: float | None) -> dict[str, Any]:
    return {"WijkenEnBuurten": code, "Opleidingsniveau": niveau, "Value": valeur}


PAYS_BAS = [
    observation(code, niveau, valeur)
    for code, valeurs in {
        "NL01": (300.0, 400.0, 300.0),
        "GM0363": (20.0, 30.0, 50.0),
        "GM0001": (20.0, None, 50.0),
    }.items()
    for niveau, valeur in zip(("2018700", "2018740", "2018790"), valeurs, strict=True)
]


def comptes(lignes: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    return {
        ligne["code_commune"]: (ligne["nb_diplomes"], ligne["nb_habitants"]) for ligne in lignes
    }


def test_spanish_census_leaves_children_out() -> None:
    assert comptes(lire_espagne(ESPAGNE)) == {"ES": (500, 1_600), "08019": (450, 1_000)}


def test_italian_levels_are_not_counted_twice() -> None:
    lignes = lire_italie(ITALIE)

    assert comptes(lignes) == {"IT": (200, 1_000), "015146": (40, 100), "001001": (0, 20)}
    assert {ligne["annee"] for ligne in lignes} == {"2025"}


def test_dutch_municipality_with_a_hidden_level_is_left_out() -> None:
    assert comptes(lire_pays_bas(PAYS_BAS, "2024")) == {"NL": (300, 1_000), "GM0363": (50, 100)}


@pytest.fixture
def reglages(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "ine_diplomes_url": "https://ine.test/csv",
            "istat_diplomes_url": "https://istat.test/data",
            "cbs_diplomes_url": "https://cbs.test/table",
        }
    )


def reponses(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url="https://ine.test/csv", content=ESPAGNE)
    httpx_mock.add_response(url="https://istat.test/data", content=ITALIE)
    httpx_mock.add_response(
        url="https://cbs.test/table/Properties", json={"TemporalCoverage": "2024"}
    )
    httpx_mock.add_response(json={"value": PAYS_BAS[:4], "@odata.nextLink": "https://cbs.test/p2"})
    httpx_mock.add_response(url="https://cbs.test/p2", json={"value": PAYS_BAS[4:]})


def test_three_countries_are_downloaded(
    httpx_mock: HTTPXMock, reglages: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(extract_diplomes_ue, "COMMUNES_ATTENDUES", {"ES": 2, "IT": 2, "NL": 2})
    reponses(httpx_mock)

    lignes = telecharger_diplomes_ue(settings=reglages)

    assert {ligne["pays"] for ligne in lignes} == {"ES", "IT", "NL"}
    assert comptes(lignes)["GM0363"] == (50, 100)


def test_truncated_list_is_refused(httpx_mock: HTTPXMock, reglages: Settings) -> None:
    reponses(httpx_mock)

    with pytest.raises(DiplomesUeError, match="ES incomplets"):
        telecharger_diplomes_ue(settings=reglages)
