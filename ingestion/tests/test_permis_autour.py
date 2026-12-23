from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.config import Settings
from ingestion.diagnostic import essentiel_en_dict, formater_diagnostic, lire_diagnostic
from ingestion.diagnostic.lignes_site import ligne_permis_activite
from ingestion.diagnostic.modeles import PermisActivite
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

pytestmark = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


@pytest.fixture
def reglages(medallion_db: Path) -> Settings:
    return Settings(_env_file=None, duckdb_path=medallion_db)


# Dernière année complète de la base synthétique : 2024 ; le grand permis de 2019 est trop ancien
@pytest.mark.parametrize(
    ("commune", "nom", "latitude", "longitude", "attendu"),
    [
        ("69123", "Lyon", 45.758, 4.8351, PermisActivite(2020, 2024, 1, 0, 1)),
        # Lyon est à 11 km de Saint-Priest, à 21 km de Colombier-Saugnieu
        ("69290", "Saint-Priest", 45.6967, 4.9414, PermisActivite(2020, 2024, 0, 1, 1)),
        ("69299", "Colombier-Saugnieu", 45.7175, 5.1036, PermisActivite(2020, 2024, 0, 0, 0)),
        # Adresse à plus de 15 km du centre de sa propre commune : la commune compte quand même
        ("69123", "Lyon", 45.95, 4.8351, PermisActivite(2020, 2024, 1, 0, 1)),
    ],
)
def test_grands_permis_de_la_commune_et_des_voisines(
    reglages: Settings, commune, nom, latitude, longitude, attendu
) -> None:
    lieu = territoire(commune, nom, latitude=latitude, longitude=longitude)
    assert lire_diagnostic(lieu, settings=reglages).permis_activite == attendu


def test_sortie_avec_sa_limite_et_hors_du_verdict(reglages: Settings) -> None:
    d = lire_diagnostic(
        territoire("69123", "Lyon", latitude=45.758, longitude=4.8351), settings=reglages
    )

    texte = formater_diagnostic(d)
    assert "Grands permis d'activité : 1 permis d'industrie ou d'entrepôt" in texte
    assert "hors des cinq critères du verdict" in texte
    json = essentiel_en_dict(d)
    assert (json["permis_activite"]["rayon_km"], json["permis_activite"]["nb_commune"]) == (15, 1)
    assert "permis_activite" in json["limites"]
    assert "permis" not in str(json["verdict"]).lower()


def test_aucun_permis_dit_sans_jugement() -> None:
    ligne = ligne_permis_activite(PermisActivite(2021, 2025, 0, 0, 0))

    assert ligne.startswith("aucun permis d'industrie ou d'entrepôt") and "15 km" in ligne
