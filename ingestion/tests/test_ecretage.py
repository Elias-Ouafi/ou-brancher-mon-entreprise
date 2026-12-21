from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pytest_httpx import HTTPXMock

from ingestion import cli
from ingestion.config import Settings
from ingestion.courbe import Courbe
from ingestion.diagnostic import (
    completer_solaire_courbe,
    formater_essentiel,
    lire_diagnostic,
)
from ingestion.diagnostic.lignes_facture import ligne_flexible
from ingestion.ecretage import avec_solaire, ecreter
from ingestion.tests.conftest import courbe_annuelle
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")

MIDI = datetime(2025, 6, 1, 12, tzinfo=UTC)


def _jour(pointe_kw: float, heures: int) -> list[tuple[datetime, float]]:
    return [(MIDI + timedelta(hours=h), pointe_kw if h < heures else 100.0) for h in range(0, 48)]


def test_battery_holds_the_energy_above_the_target() -> None:
    dix, vingt = ecreter(_jour(1000, 2), 1.0)

    assert (dix.pointe_visee_kw, dix.puissance_batterie_kw) == (900, 100)
    assert dix.capacite_kwh == pytest.approx(200)
    assert vingt.capacite_kwh == pytest.approx(400)


def test_battery_recharges_between_two_peaks() -> None:
    points = _jour(1000, 2) + [(i + timedelta(days=2), kw) for i, kw in _jour(1000, 2)]

    assert ecreter(points, 1.0)[0].capacite_kwh == pytest.approx(200)


def test_flat_load_cannot_be_shaved() -> None:
    assert [e.capacite_kwh for e in ecreter(_jour(1000, 48), 1.0)] == [None, None]


def test_solar_lowers_a_midday_peak_only() -> None:
    courbe = Courbe(
        pas_minutes=60, points=tuple((MIDI + timedelta(hours=h), 500.0) for h in range(2))
    )
    midi = (6, 1, 12)

    avec = avec_solaire(courbe, {midi: 100.0}, 200)

    # La seconde heure n'a pas de soleil : la pointe ne bouge pas
    assert avec.pointe_nette_kw == 500
    assert avec_solaire(courbe, {midi: 100.0, (6, 1, 13): 100.0}, 200).pointe_nette_kw == 400


def test_solar_needs_the_load_curve(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["essentiel", "--adresse", "Lyon", "--solaire-kwc", "100"])

    assert "--solaire-kwc demande --courbe" in capsys.readouterr().err


@avec_dbt
def test_curve_gives_storage_and_solar_lines(medallion_db: Path, httpx_mock: HTTPXMock) -> None:
    horaires = [{"time": "20230601:1010", "P": 250000.0}]
    httpx_mock.add_response(json={"outputs": {"hourly": horaires}})
    courbe = courbe_annuelle(800, 1000)
    d = lire_diagnostic(territoire("69123"), courbe=courbe, database=medallion_db)

    d = completer_solaire_courbe(d, courbe, 500, settings=Settings(_env_file=None))

    sortie = formater_essentiel(d)
    assert "Écrêtage : Réduire la pointe de 10 %" in sortie
    assert "Avec 500 kWc de solaire" in sortie


@avec_dbt
def test_solar_failure_does_not_block(medallion_db: Path, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_exception(httpx.ConnectError("hors ligne"), is_reusable=True)
    courbe = courbe_annuelle(800, 1000)
    d = lire_diagnostic(territoire("69123"), courbe=courbe, database=medallion_db)

    d = completer_solaire_courbe(
        d, courbe, 500, settings=Settings(_env_file=None, max_retries=1, retry_wait_seconds=0)
    )

    assert "Solaire non évalué : PVGIS" in formater_essentiel(d)


@avec_dbt
@pytest.mark.parametrize(
    ("commune", "puissance", "attendu"),
    [("69123", 12, "au plus tard le 1er août 2027"), ("69123", 45, "à demander à RTE"),
     ("2A004", 12, "1er janvier 2028"), ("69123", 0.1, None)],
)  # fmt: skip
def test_flexible_offer_depends_on_the_operator(
    medallion_db: Path, commune: str, puissance: float, attendu: str | None
) -> None:
    d = lire_diagnostic(territoire(commune), puissance_mw=puissance, database=medallion_db)

    ligne = ligne_flexible(d)

    assert (ligne is None) if attendu is None else (attendu in ligne)
