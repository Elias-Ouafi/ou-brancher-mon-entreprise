from __future__ import annotations

import shutil
from pathlib import Path

import duckdb

from ingestion import manifeste
from ingestion.config import Settings
from ingestion.extract_geo import (
    CONTOURS_JEU,
    PAYS_JEU,
    RELIEF_JEU,
    TERRES_JEU,
    dernier_geojson,
)

# Tables silver lues par l'application : l'étoile garde le reste, au grain le plus fin, pour gold
SILVER_INCLUS = frozenset(
    {
        "prix_entreprises",
        "dim_commune",
        "dim_departement_region",
        "dim_naf2",
        "dim_risque",
        "fct_conso_entreprises",
        "fct_diplomes_commune",
        "fct_plans_prevention_commune",
        "fct_risques_commune",
        "fct_ventes_locaux",
    }
)


def _a_copier(schema: str, table: str) -> bool:
    return (
        schema == "gold"
        or (schema == "silver" and table in SILVER_INCLUS)
        or (schema == "bronze" and table == manifeste.TABLE)
    )


# Mêmes schémas et mêmes noms que le warehouse complet : les requêtes ne changent pas
def exporter_base(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(destination)) as connection:
        connection.execute(f"attach '{str(source).replace("'", "''")}' as source (read_only)")
        tables = connection.execute(
            "select schema_name, table_name from duckdb_tables() where database_name = 'source'"
        ).fetchall()
        for schema in ("bronze", "silver", "gold"):
            connection.execute(f"create schema {schema}")
        for schema, table in tables:
            if _a_copier(schema, table):
                connection.execute(
                    f'create table {schema}."{table}" as from source.{schema}."{table}"'
                )
            elif schema == "bronze":
                # Du bronze, il ne reste que les dates de chargement : chaque sortie affiche la
                # dernière, et elles relient chaque jeu à son manifeste
                connection.execute(
                    f'create table bronze."{table}" as'
                    f' select distinct ingested_at_utc from source.bronze."{table}"'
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
