from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.diagnostic import diagnostic_en_dict, formater_diagnostic, lire_diagnostic
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


@avec_dbt
def test_diagnose_shows_supply_quality(medallion_db: Path) -> None:
    diagnostic = lire_diagnostic(territoire("69123", "Lyon"), database=medallion_db)
    texte = formater_diagnostic(diagnostic)
    assert (
        "Qualité de fourniture (Enedis, 2024) : 2,5 % des clients du département au-delà des"
        " seuils de coupure (médiane des départements : 2,5 %), sous le seuil réglementaire de"
        " 3 % ; 2,2 % en moyenne sur cinq ans, seuil dépassé 1 année(s) sur cinq." in texte
    )
    assert diagnostic.limites["continuite_alimentation"] in texte
    assert diagnostic_en_dict(diagnostic)["continuite"]["depasse_seuil"] is False

    ain = formater_diagnostic(lire_diagnostic(territoire("01053"), database=medallion_db))
    assert "au-dessus du seuil réglementaire de 3 %" in ain

    # Corse : Enedis ne publie rien, le diagnostic le dit au lieu de se taire
    ajaccio = lire_diagnostic(territoire("2A004"), database=medallion_db)
    assert ajaccio.continuite is None
    assert "Qualité de fourniture : non publiée pour ce département" in formater_diagnostic(ajaccio)
