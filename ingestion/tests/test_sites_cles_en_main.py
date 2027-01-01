from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.comparaison import lignes
from ingestion.diagnostic import formater_diagnostic, lire_diagnostic
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

dbt_requis = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")

LYON = (45.7637, 4.8357)
SAINT_DENIS_REUNION = (-20.8823, 55.4504)


def _diagnostic(medallion_db: Path, code: str, position: tuple[float, float]):
    latitude, longitude = position
    return lire_diagnostic(
        territoire(code, latitude=latitude, longitude=longitude), database=medallion_db
    )


@dbt_requis
def test_outre_mer_et_metropole_ne_se_melangent_pas(medallion_db: Path) -> None:
    reunion = _diagnostic(medallion_db, "97411", SAINT_DENIS_REUNION).site_cle_en_main
    assert reunion is not None and reunion.commune == "Saint-Paul"
    assert reunion.distance_km < 30

    # La Corse n'a aucun site : le plus proche du continent ne compte pas
    assert _diagnostic(medallion_db, "2A004", (41.9192, 8.7386)).site_cle_en_main is None

    # Un point de l'océan Indien rattaché au Rhône : le site retenu reste en métropole
    rhone = _diagnostic(medallion_db, "69123", SAINT_DENIS_REUNION).site_cle_en_main
    assert rhone is not None and rhone.code_insee_commune != "97415"


@dbt_requis
def test_block_3_and_comparison_show_the_site_with_its_limit(medallion_db: Path) -> None:
    diagnostic = _diagnostic(medallion_db, "69123", LYON)
    texte = formater_diagnostic(diagnostic)

    assert (
        "Site industriel clé en main (France 2030) le plus proche : Salaise-sur-Sanne, à 47 km ;"
        " annoncé prêt en 2026 - 2027" in texte
    )
    assert diagnostic.limites["sites_cles_en_main"] in texte

    corse = _diagnostic(medallion_db, "2A004", (41.9192, 8.7386))
    tableau = lignes([diagnostic, corse])
    valeurs = next(ligne.valeurs for ligne in tableau if ligne.indicateur.startswith("Site clé"))
    assert valeurs == [
        "Salaise-sur-Sanne, à 47 km ; prêt en 2026 - 2027",
        "aucun dans ce territoire",
    ]
