from __future__ import annotations

import shutil
from pathlib import Path

import duckdb

from ingestion.config import Settings
from ingestion.diagnostic.chargements import SOURCES_CHARGEES
from ingestion.extract_geo import (
    CONTOURS_JEU,
    PAYS_JEU,
    RELIEF_JEU,
    TERRES_JEU,
    dernier_geojson,
)

# Tables volumineuses que l'application ne lit pas : calculs intermédiaires, apprentissage des
# modèles d'implantation et de survie, rapport mensuel
GOLD_EXCLU = frozenset(
    {
        "fct_apprentissage_implantation",
        "fct_apprentissage_survie",
        "fct_conso_activite_commune",
        "fct_production_filiere",
        "fct_cout_horaire_profil",
        "fct_mix",
        "fct_mix_journalier",
    }
)
# Seule table silver lue par le rapport PDF (historique des prix)
SILVER_INCLUS = frozenset({"prix_entreprises"})


def _a_copier(schema: str, table: str) -> bool:
    if schema == "silver":
        return table in SILVER_INCLUS
    return schema == "etoile" or (schema == "gold" and table not in GOLD_EXCLU)


# Mêmes schémas et mêmes noms que le warehouse complet : les requêtes ne changent pas
def exporter_base(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(destination)) as connection:
        connection.execute(f"attach '{str(source).replace("'", "''")}' as source (read_only)")
        tables = connection.execute(
            "select schema_name, table_name from duckdb_tables() where database_name = 'source'"
        ).fetchall()
        for schema in ("bronze", "silver", "gold", "etoile"):
            connection.execute(f"create schema {schema}")
        for schema, table in tables:
            if _a_copier(schema, table):
                connection.execute(
                    f'create table {schema}."{table}" as from source.{schema}."{table}"'
                )
            elif schema == "bronze" and table in SOURCES_CHARGEES:
                # Du bronze, il ne reste que la date de chargement affichée par chaque sortie
                connection.execute(
                    f'create table bronze."{table}" as'
                    f' select max(ingested_at_utc) as ingested_at_utc from source.bronze."{table}"'
                )
        connection.execute("detach source")


# Fonds de la carte : le dernier contour de chaque jeu, et tout le relief déjà relevé
def exporter_fonds(settings: Settings, destination: Path) -> None:
    bronze = Path(settings.bronze_dir)
    fichiers = list((bronze / RELIEF_JEU).glob("ingest_date=*/*.parquet"))
    for jeu in (CONTOURS_JEU, TERRES_JEU, PAYS_JEU):
        if (fichier := dernier_geojson(jeu, settings)) is None:
            raise FileNotFoundError(f"fond de carte absent : {bronze / jeu}")
        fichiers.append(fichier)
    for fichier in fichiers:
        cible = destination / fichier.relative_to(bronze)
        cible.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(fichier, cible)
