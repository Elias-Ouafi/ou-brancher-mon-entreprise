from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingestion import cli, sites
from ingestion.config import Settings
from ingestion.diagnostic import DiagnosticIndisponibleError
from ingestion.tests.medallion import DBT_BIN

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


@avec_dbt
def test_sites_are_filtered_by_surface_and_listed_by_commune(medallion_db: Path) -> None:
    recherche = sites.chercher_sites(medallion_db, "69", surface_m2=40_000, puissance_mw=12)

    friches = [s for s in recherche.sites if s.type_site == "friche"]
    # F1 (5 ha) et F3 (20 ha) ; F2 est trop petite, F5 reconvertie
    assert sorted(s.nom for s in friches) == ["Site F1", "Site F3"]
    assert recherche.raccordement == "HTA, Enedis (ou ELD)"
    texte = sites.formater_sites(recherche)
    assert "Friches compatibles (Cartofriches) : 2" in texte
    assert "ne prouve ni la capacité électrique" in texte.replace("Cela ", "")
    assert sites.sites_en_csv(recherche).startswith("type_site;commune;")


@avec_dbt
def test_unknown_department_is_refused(medallion_db: Path) -> None:
    with pytest.raises(ValueError, match="département inconnu"):
        sites.chercher_sites(medallion_db, "99")


def test_missing_warehouse_is_reported(tmp_path: Path) -> None:
    with pytest.raises(DiagnosticIndisponibleError, match="introuvable"):
        sites.chercher_sites(tmp_path / "absent.duckdb", "59")


@avec_dbt
def test_sites_command_writes_json(
    medallion_db: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    reglages = Settings(_env_file=None, duckdb_path=medallion_db)
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)
    sortie = tmp_path / "sites.json"

    code = cli.main(["sites", "--departement", "69", "--format", "json", "--output", str(sortie)])

    assert code == 0
    contenu = json.loads(sortie.read_text(encoding="utf-8"))
    assert contenu["departement"] == "69"
    assert contenu["limite"].startswith("Compatible veut dire")
