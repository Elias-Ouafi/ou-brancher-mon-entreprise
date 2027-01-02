from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path

import duckdb
import pytest

from ingestion.config import Settings
from ingestion.transform import PARIS_TZ

pytest.importorskip("matplotlib", reason="groupe report non installé (uv sync --group report)")
pytest.importorskip("reportlab", reason="groupe report non installé (uv sync --group report)")

from reporting.data import Options, collect
from reporting.monthly import generate_monthly_report

JUIN = date(2026, 6, 1)
NOW = datetime(2026, 7, 2, 9, 0, tzinfo=PARIS_TZ)


@pytest.fixture(scope="module")
def connection(medallion_db: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect(str(medallion_db), read_only=True)
    yield connection
    connection.close()


def test_best_window_is_the_cheapest_blue_off_peak(connection: duckdb.DuckDBPyConnection) -> None:
    rapport = collect(connection, JUIN, now=NOW)

    meilleur = rapport.meilleurs_creneaux[0]
    # 0 h–3 h le 30 juin : heures creuses du jour Tempo bleu de la veille
    assert (meilleur.debut, meilleur.couleur, meilleur.periode) == (
        datetime(2026, 6, 30, 0, 0, tzinfo=PARIS_TZ),
        "bleu",
        "hc",
    )
    assert meilleur.prix_moyen == pytest.approx(0.1325)
    pire = rapport.pires_creneaux[0]
    assert (pire.couleur, pire.periode) == ("rouge", "hp")
    # Les créneaux retenus ne se chevauchent pas
    creneaux = sorted(rapport.meilleurs_creneaux, key=lambda c: c.debut)
    assert all(a.fin <= b.debut for a, b in pairwise(creneaux))


def test_flexible_usage_savings(connection: duckdb.DuckDBPyConnection) -> None:
    rapport = collect(connection, JUIN, Options(usage_flexible_kwh=10), now=NOW)

    economie = rapport.economie
    assert economie.nb_jours == 1
    # Meilleur créneau : bleu HC à 0,1325 €. Référence 18 h–21 h : rouge HP à 0,7060 €
    assert economie.cout_optimise == pytest.approx(10 * 0.1325)
    assert economie.cout_reference == pytest.approx(10 * 0.7060)
    # Référence : 18 h (20 g), 19 h et 20 h (pic à 80 g) -> 60 g/kWh de moyenne
    assert economie.co2_reference_kg == pytest.approx(10 * 60 / 1000)
    assert economie.co2_optimise_kg == pytest.approx(10 * 20 / 1000)


def test_report_without_tempo_falls_back_to_carbon_only(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    # Octobre 2025 : couleurs connues, mais aucune grille tarifaire avant 2026
    rapport = collect(connection, date(2025, 10, 1), now=NOW)

    assert rapport.heures_attendues == 745
    assert not rapport.prix_disponibles
    assert rapport.meilleurs_creneaux[0].prix_moyen is None
    assert rapport.economie.gain_euros is None


def test_pdf_is_written(medallion_db: Path, tmp_path: Path) -> None:
    settings = Settings(_env_file=None, duckdb_path=medallion_db, reports_dir=tmp_path)

    chemin = generate_monthly_report(JUIN, settings=settings, now=NOW)

    assert chemin.name == "eco2mix_rapport_2026-06.pdf"
    contenu = chemin.read_bytes()
    assert contenu.startswith(b"%PDF")
    assert len(contenu) > 50_000


def test_markdown_report_from_end_to_end(medallion_db: Path, tmp_path: Path) -> None:
    settings = Settings(_env_file=None, duckdb_path=medallion_db, reports_dir=tmp_path)

    chemin = generate_monthly_report(JUIN, settings=settings, format="md", now=NOW)

    assert chemin.name == "eco2mix_rapport_2026-06.md"
    texte = chemin.read_text(encoding="utf-8")
    for attendu in (
        "# Électricité en France — juin 2026",
        "24 heures mesurées sur 720",
        "28 jour(s) sans couleur",
        "| Jours rouges / blancs / bleus | 1 / 0 / 1 |",
        # Deux heures de pic consécutives forment un seul épisode
        "| mardi 30 juin, 19 h–21 h | 2 h | 80 g/kWh | 80 g/kWh |",
        "**Jours rouges :** mardi 30 juin.",
        "1 jour(s) de tension sur 2 jour(s) relevé(s) : mardi 30 juin (orange)",
        "| bleu | creuses | 6 | 0,1325 €/kWh | 20 g/kWh |",
    ):
        assert attendu in texte.replace("\u00a0", " ").replace("\u202f", " ")
    images = list((tmp_path / "eco2mix_rapport_2026-06_graphiques").glob("*.png"))
    assert len(images) == 4
    # Liens relatifs : le dossier se déplace avec le document
    assert all(f"](eco2mix_rapport_2026-06_graphiques/{image.name})" in texte for image in images)


@pytest.mark.parametrize("format", ["pdf", "md"])
def test_month_without_data(medallion_db: Path, tmp_path: Path, format: str) -> None:
    settings = Settings(_env_file=None, duckdb_path=medallion_db, reports_dir=tmp_path)

    chemin = generate_monthly_report(date(2024, 1, 1), settings=settings, format=format, now=NOW)

    if format == "pdf":
        assert chemin.read_bytes().startswith(b"%PDF")
    else:
        assert "Aucune donnée éCO2mix disponible" in chemin.read_text(encoding="utf-8")
