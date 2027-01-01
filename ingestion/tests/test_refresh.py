from __future__ import annotations

from typing import Any

import pytest

from ingestion import cli, refresh
from ingestion.config import Settings
from ingestion.datasets import TERRITORIAL_SPECS
from ingestion.extract_voisins import SOURCES


@pytest.fixture
def appels(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    journal: list[str] = []

    def consolidation(*, spec: Any, months: int | None, **_: Any) -> None:
        journal.append(f"{spec.dataset_id}:{months}")

    def ingestion(*, spec: Any, **_: Any) -> None:
        if spec.dataset_id == "postes-electriques-rte":
            raise ConnectionError("ODRÉ injoignable")
        journal.append(spec.dataset_id)

    monkeypatch.setattr(refresh, "run_consolidation", consolidation)
    monkeypatch.setattr(refresh, "run_ingestion", ingestion)
    monkeypatch.setattr(
        refresh, "run_prix_entreprises_ingestion", lambda **_: journal.append("prix")
    )
    monkeypatch.setattr(refresh, "run_geo_ingestion", lambda **_: journal.append("geo"))
    monkeypatch.setattr(refresh, "run_gaspar_ingestion", lambda **_: journal.append("gaspar"))
    monkeypatch.setattr(
        refresh, "run_zonage_sismique_ingestion", lambda **_: journal.append("sismique")
    )
    monkeypatch.setattr(
        refresh, "run_zones_repartition_ingestion", lambda **_: journal.append("zre")
    )
    monkeypatch.setattr(refresh, "run_edf_sei_ingestion", lambda **_: journal.append("edf-sei"))
    monkeypatch.setattr(
        refresh, "run_production_ingestion", lambda **_: journal.append("production")
    )
    monkeypatch.setattr(refresh, "run_fret_ingestion", lambda **_: journal.append("fret"))
    monkeypatch.setattr(refresh, "run_locaux_ingestion", lambda **_: journal.append("locaux"))
    monkeypatch.setattr(refresh, "run_permis_ingestion", lambda **_: journal.append("permis"))
    monkeypatch.setattr(refresh, "run_friches_ingestion", lambda **_: journal.append("friches"))
    monkeypatch.setattr(refresh, "run_bornes_ingestion", lambda **_: journal.append("bornes"))
    monkeypatch.setattr(refresh, "run_trafic_ingestion", lambda **_: journal.append("trafic"))
    monkeypatch.setattr(
        refresh, "run_reseaux_chaleur_ingestion", lambda **_: journal.append("chaleur")
    )
    monkeypatch.setattr(
        refresh, "run_main_oeuvre_ingestion", lambda **_: journal.append("main-oeuvre")
    )
    monkeypatch.setattr(refresh, "run_salaries_ingestion", lambda **_: journal.append("salaries"))
    monkeypatch.setattr(refresh, "run_tissu_ingestion", lambda **_: journal.append("tissu"))
    monkeypatch.setattr(refresh, "run_survie_ingestion", lambda **_: journal.append("survie"))
    monkeypatch.setattr(refresh, "run_europe_ingestion", lambda **_: journal.append("europe"))
    monkeypatch.setattr(
        refresh, "run_diplomes_ue_ingestion", lambda **_: journal.append("diplomes-ue")
    )
    monkeypatch.setattr(refresh, "run_voisin_ingestion", lambda nom, **_: journal.append(nom))
    monkeypatch.setattr(refresh, "run_omi_ingestion", lambda **_: journal.append("omi"))
    monkeypatch.setattr(
        refresh, "run_enedis_entreprises_ingestion", lambda **_: journal.append("entreprises")
    )
    monkeypatch.setattr(
        refresh, "run_enedis_secteurs_ingestion", lambda **_: journal.append("secteurs")
    )
    monkeypatch.setattr(
        refresh, "run_profils_charge_ingestion", lambda **_: journal.append("profils-charge")
    )
    monkeypatch.setattr(
        refresh, "run_continuite_ingestion", lambda **_: journal.append("continuite")
    )
    monkeypatch.setattr(refresh, "dbt_build", lambda settings: journal.append("dbt"))
    monkeypatch.setattr(refresh, "entrainer_prix_locaux", lambda _: journal.append("prix"))
    monkeypatch.setattr(refresh, "compacter", lambda base: journal.append("compactage"))
    return journal


def test_toutes_les_sources_puis_dbt_malgre_une_panne(
    appels: list[str], settings: Settings
) -> None:
    bilan = refresh.run_refresh(settings=settings, months=180)

    attendus = len(TERRITORIAL_SPECS) + 30 + len(SOURCES)
    assert len(bilan) == attendus
    assert appels[0] == "eco2mix-national-cons-def:180"
    assert appels[1] == "eco2mix-national-tr"
    assert appels[-26 - len(SOURCES) :] == [
        "gaspar", "sismique", "zre", "edf-sei", "production", "fret", "locaux", "permis",
        "friches", "bornes", "trafic", "chaleur", "main-oeuvre", "salaries", "tissu",
        "survie", "europe", "diplomes-ue", *SOURCES, "omi", "entreprises", "secteurs",
        "profils-charge",
        "continuite", "dbt", "prix", "compactage",
    ]  # fmt: skip
    assert [e.nom for e in bilan if not e.reussie] == ["postes-electriques-rte"]
    assert bilan[-1].reussie


def test_la_commande_signale_l_echec(
    appels: list[str], settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    assert cli.main(["refresh"]) == 1
    assert "eco2mix-national-cons-def:None" in appels


def test_dbt_introuvable(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setattr(refresh.shutil, "which", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="dbt introuvable"):
        refresh.dbt_build(settings)
