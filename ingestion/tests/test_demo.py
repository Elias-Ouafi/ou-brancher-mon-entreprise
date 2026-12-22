from __future__ import annotations

from pathlib import Path

import pytest

from ingestion import demo
from ingestion.tests import medallion


@pytest.fixture
def constructions(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    appels: list[Path] = []

    def construire(dossier: Path) -> Path:
        # L'ancienne base est retirée avant : la nouvelle n'hérite d'aucune table
        base = dossier / "eco2mix.duckdb"
        assert not base.exists()
        base.write_text("base", encoding="utf-8")
        appels.append(dossier)
        return base

    monkeypatch.setattr(medallion, "DBT_BIN", "dbt")
    monkeypatch.setattr(medallion, "build_warehouse", construire)
    return appels


def test_base_refaite_seulement_quand_les_modeles_changent(
    tmp_path: Path, constructions: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    demo.preparer_base(tmp_path)
    demo.preparer_base(tmp_path)
    assert len(constructions) == 1

    monkeypatch.setattr(demo, "_empreinte", lambda: "modèles changés")
    demo.preparer_base(tmp_path)
    demo.preparer_base(tmp_path)
    assert len(constructions) == 2


# Base d'avant l'empreinte : rien ne dit qu'elle suit les modèles, elle est refaite
def test_base_sans_empreinte_refaite(tmp_path: Path, constructions: list[Path]) -> None:
    (tmp_path / "eco2mix.duckdb").write_text("ancienne", encoding="utf-8")
    demo.preparer_base(tmp_path)
    assert len(constructions) == 1


def test_construction_en_echec_refaite_au_lancement_suivant(
    tmp_path: Path, constructions: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    demo.preparer_base(tmp_path)

    def echouer(dossier: Path) -> Path:
        (dossier / "eco2mix.duckdb").write_text("moitié", encoding="utf-8")
        raise RuntimeError("dbt build en échec")

    with monkeypatch.context() as patch:
        patch.setattr(demo, "_empreinte", lambda: "modèles changés")
        patch.setattr(medallion, "build_warehouse", echouer)
        with pytest.raises(RuntimeError):
            demo.preparer_base(tmp_path)
    assert not demo.base_a_jour(demo.settings_demo(tmp_path))
    demo.preparer_base(tmp_path)
    assert len(constructions) == 2
