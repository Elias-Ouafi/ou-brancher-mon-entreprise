from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.diagnostic import essentiel_en_dict, formater_diagnostic, lire_diagnostic
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


@avec_dbt
def test_diagnosis_places_the_address_in_its_zone(medallion_db: Path) -> None:
    lyon = lire_diagnostic(
        territoire("69123", "Lyon", latitude=45.76, longitude=4.85), database=medallion_db
    )

    # L'emprise de la zone superficielle couvre Lyon, son triangle ne le contient pas
    assert [(z.nom, z.ressource) for z in lyon.zones_repartition or []] == [
        ("Nappe de test", "eaux souterraines")
    ]
    texte = formater_diagnostic(lyon)
    assert "Tension sur la ressource : en zone de répartition des eaux" in texte
    assert "Nappe de test (eaux souterraines)" in texte
    assert "autorisation dès 8 m³/h" in texte
    assert essentiel_en_dict(lyon)["zones_repartition_eaux"]["seuil_autorisation_m3_h"] == 8
    assert "zones_repartition_eaux" in essentiel_en_dict(lyon)["limites"]

    ajaccio = lire_diagnostic(
        territoire("2A004", "Ajaccio", latitude=41.9, longitude=8.7), database=medallion_db
    )
    assert ajaccio.zones_repartition == []
    assert "hors zone de répartition des eaux" in formater_diagnostic(ajaccio)
