from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.comparaison import lignes as lignes_comparees
from ingestion.diagnostic import essentiel_en_dict, formater_diagnostic, lire_diagnostic
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


@avec_dbt
def test_reseaux_du_rayon_les_plus_proches_d_abord(medallion_db: Path) -> None:
    lyon = territoire("69123", "Lyon", latitude=45.75, longitude=4.85)
    diagnostic = lire_diagnostic(lyon, database=medallion_db)

    assert diagnostic.reseaux_chaleur is not None
    assert [(r.nom, round(r.distance_km)) for r in diagnostic.reseaux_chaleur] == [
        ("Lyon Centre", 1),
        ("Chaufferie Est", 3),
        ("Réseau 6902C", 6),
    ]
    texte = formater_diagnostic(diagnostic)
    assert (
        "Réseaux de chaleur : le plus proche, Lyon Centre (Lyon) à 1 km, 65 % d'énergies"
        " renouvelables et de récupération, classé ; puis Chaufferie Est (Lyon) à 3 km,"
        " tracé non publié, centre de la commune" in texte
    )
    reponse = essentiel_en_dict(diagnostic)
    assert reponse["reseaux_chaleur"]["plus_proches"][0]["nom"] == "Lyon Centre"
    assert "reseaux_chaleur" in reponse["limites"]
    loin = lire_diagnostic(
        territoire("01053", "Bourg", latitude=46.2, longitude=5.2), database=medallion_db
    )
    assert loin.reseaux_chaleur == []
    assert "Réseaux de chaleur : aucun réseau recensé à moins de 10 km" in formater_diagnostic(loin)
    comparees = {c.indicateur: c.valeurs for c in lignes_comparees([diagnostic, loin])}
    assert comparees["Réseau de chaleur (France Chaleur Urbaine)"] == [
        "Lyon Centre, à 1 km",
        "aucun à moins de 10 km",
    ]
