from __future__ import annotations

import re
import socket
import subprocess
import sys
from datetime import date
from pathlib import Path

import duckdb
import pytest

from ingestion.config import Settings
from ingestion.diagnostic import formater_diagnostic, lire_diagnostic
from ingestion.export_app import SILVER_INCLUS, exporter_base, exporter_fonds
from ingestion.tests.test_diagnostic import territoire
from reporting import lanceur


@pytest.fixture(scope="module")
def base_reduite(medallion_db: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    destination = tmp_path_factory.mktemp("paquet") / "data/warehouse/eco2mix.duckdb"
    exporter_base(medallion_db, destination)
    return destination


# Java n'est pas dans le paquet : un import de PySpark empêcherait l'application de démarrer.
# En ligne de commande, il doublerait l'attente avant la réponse
def test_l_application_ne_charge_ni_spark_ni_dbt() -> None:
    code = (
        "import sys, ingestion.cli, reporting.lanceur;"
        "import reporting.implantation_pdf, reporting.markdown;"
        "print([m for m in ('pyspark', 'dbt', 'sklearn') if m in sys.modules])"
    )
    sortie = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parents[2],
        capture_output=True,
        text=True,
        check=True,
    )
    assert sortie.stdout.strip() == "[]"


def test_la_base_reduite_donne_le_meme_diagnostic(medallion_db: Path, base_reduite: Path) -> None:
    lyon = territoire("69123", "Lyon", latitude=45.76, longitude=4.83)
    projet = {"puissance_mw": 2.0, "conso_mwh": 15_000.0}
    complet = lire_diagnostic(lyon, **projet, database=medallion_db)
    reduit = lire_diagnostic(lyon, **projet, database=base_reduite)

    assert reduit.chargements and reduit.chargements == complet.chargements
    assert formater_diagnostic(reduit) == formater_diagnostic(complet)


def test_la_base_reduite_ecarte_le_bronze_et_les_tables_non_lues(base_reduite: Path) -> None:
    with duckdb.connect(str(base_reduite), read_only=True) as connection:
        tables = connection.execute(
            "select schema_name, table_name from duckdb_tables()"
        ).fetchall()
        bronze = connection.execute(
            "select distinct column_name from information_schema.columns"
            " where table_schema = 'bronze' and table_name != 'manifeste_sources'"
        ).fetchall()
    assert {nom for schema, nom in tables if schema == "silver"} == SILVER_INCLUS
    assert {schema for schema, _ in tables} == {"bronze", "silver", "gold"}
    # Du bronze, les seules dates de chargement, plus le manifeste des fichiers
    assert bronze == [("ingested_at_utc",)]


# Une table citée par l'application mais absente du paquet ne se verrait qu'à l'ouverture
def test_la_base_reduite_contient_toutes_les_tables_citees(base_reduite: Path) -> None:
    racine = Path(__file__).parents[2]
    fichiers = [
        *(racine / "ingestion/diagnostic").glob("*.py"),
        *(racine / "reporting").glob("*.py"),
        racine / "ingestion/hexagones.py",
        racine / "ingestion/comparaison.py",
    ]
    # Rapport mensuel, hors de l'application
    fichiers.remove(racine / "reporting/data.py")
    citees = {
        nom
        for fichier in fichiers
        for nom in re.findall(
            r"(?:from|join) ((?:silver|gold)\.\w+)", fichier.read_text(encoding="utf-8")
        )
    }
    with duckdb.connect(str(base_reduite), read_only=True) as connection:
        presentes = {
            nom
            for (nom,) in connection.execute(
                "select schema_name || '.' || table_name from duckdb_tables()"
            ).fetchall()
        }
    assert citees and citees <= presentes


def _fonds(bronze: Path) -> None:
    for chemin in (
        "contours_departements/ingest_date=2026-01-01/a.geojson.gz",
        "contours_departements/ingest_date=2026-02-01/a.geojson.gz",
        "terres_emergees/ingest_date=2026-01-01/b.geojson",
        "pays_monde/ingest_date=2026-01-01/c.geojson",
        "relief_ign/ingest_date=2026-01-01/d.parquet",
        "gaspar_risques/ingest_date=2026-01-01/e.parquet",
    ):
        (bronze / chemin).parent.mkdir(parents=True, exist_ok=True)
        (bronze / chemin).write_text("x", encoding="utf-8")


def test_les_fonds_gardent_le_dernier_contour(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, bronze_dir=tmp_path / "bronze")
    _fonds(settings.bronze_dir)
    exporter_fonds(settings, tmp_path / "paquet")
    copies = {p.name: p.parent.name for p in (tmp_path / "paquet").rglob("*") if p.is_file()}
    assert copies == {
        "a.geojson.gz": f"ingest_date={date(2026, 2, 1)}",
        "b.geojson": "ingest_date=2026-01-01",
        "c.geojson": "ingest_date=2026-01-01",
        "d.parquet": "ingest_date=2026-01-01",
    }


def test_un_fond_absent_arrete_la_construction(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, bronze_dir=tmp_path / "vide")
    with pytest.raises(FileNotFoundError, match="fond de carte absent"):
        exporter_fonds(settings, tmp_path / "paquet")


def test_port_occupe_en_prend_un_autre() -> None:
    with socket.socket() as occupe:
        occupe.bind((lanceur.HOTE, 0))
        occupe.listen()
        port = occupe.getsockname()[1]
        assert lanceur.port_libre(port) == 0
    assert lanceur.port_libre(port) == port


def test_le_lanceur_sert_la_base_du_dossier(
    base_reduite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vus = []
    monkeypatch.setattr(lanceur, "page", vus.append)
    racine = base_reduite.parents[2]
    with lanceur.preparer(racine, port=0) as serveur:
        assert lanceur.url(serveur).startswith("http://127.0.0.1:")
    assert vus[0].duckdb_path == base_reduite


def test_sans_donnees_le_lanceur_dit_quoi_faire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(Path.cwd())
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Ou brancher.exe"))
    monkeypatch.setattr(sys, "stdin", None)
    assert lanceur.main(["--sans-ouvrir"]) == 1
    assert "extraire tout le .zip" in capsys.readouterr().err
