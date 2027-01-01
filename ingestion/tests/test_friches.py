from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.diagnostic import (
    essentiel_en_dict,
    formater_diagnostic,
    lire_diagnostic,
    verdict,
)
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


@avec_dbt
def test_diagnostic_donne_les_friches_du_rayon_les_plus_proches_d_abord(
    medallion_db: Path,
) -> None:
    lyon = territoire("69123", "Lyon", latitude=45.75, longitude=4.85)
    diagnostic = lire_diagnostic(lyon, database=medallion_db)

    assert diagnostic.nb_friches == 2
    assert [(f.site_id, round(f.distance_km)) for f in diagnostic.friches] == [("F1", 2), ("F2", 5)]
    texte = formater_diagnostic(diagnostic)
    assert "2 friches de 1 ha ou plus à moins de 10 km" in texte
    assert (
        "Site F1 à Lyon (friche industrielle, 5,0 ha, zone U, friche sans projet) à 2 km" in texte
    )
    foncier = next(c for c in verdict(diagnostic) if c.nom == "Terrain")
    assert "2 friche(s) de 1 ha ou plus à moins de 10 km" in foncier.detail
    reponse = essentiel_en_dict(diagnostic)["friches"]
    assert (
        reponse["nb_dans_le_rayon"] == 2 and "friches" in essentiel_en_dict(diagnostic)["limites"]
    )

    loin = lire_diagnostic(
        territoire("01053", "Bourg", latitude=46.2, longitude=5.2), database=medallion_db
    )
    assert loin.nb_friches == 0
    assert "aucune friche de 1 ha ou plus référencée à moins de 10 km" in formater_diagnostic(loin)
