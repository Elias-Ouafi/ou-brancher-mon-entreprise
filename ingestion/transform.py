from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyspark.sql import Column as SparkColumn
from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

from ingestion.datasets import (
    INGESTED_AT_COLUMN,
    SOURCE_COLUMN,
    Column,
    ColumnKind,
    DatasetSpec,
    safe_run_id,
)
from ingestion.spark import session

logger = logging.getLogger(__name__)

PARIS_TZ = ZoneInfo("Europe/Paris")
PARIS = "Europe/Paris"
ORDRE = "_ordre"
INEXISTANT = "_inexistant"
# Au-delà de 9, l'écriture ralentit beaucoup pour quelques pour cent de moins
NIVEAU_ZSTD = 9


class NonExistentLocalTimeError(ValueError):
    pass


# Valeur brute en texte : Spark reçoit une table homogène, le typage se fait ensuite
def _brut(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    return str(value)


def _texte(colonne: SparkColumn) -> SparkColumn:
    return F.when(F.trim(colonne) != "", F.trim(colonne))


# Instant ODRÉ en UTC : avec décalage il est déjà absolu ; sans, c'est l'heure de Paris
def _instant_utc(df: DataFrame, name: str, groupe: Sequence[str]) -> DataFrame:
    texte = F.regexp_replace(F.regexp_replace(F.trim(F.col(name)), " ", "T"), "[zZ]$", "+00:00")
    absolu = texte.rlike(r"[+-]\d{2}:?\d{2}$")
    local = F.when(~absolu, texte.cast("timestamp"))
    ete = F.to_utc_timestamp(local, PARIS)
    ambigu = F.from_utc_timestamp(ete + F.expr("INTERVAL 1 HOUR"), PARIS) == local
    occurrence = F.row_number().over(Window.partitionBy(*groupe, local).orderBy(ORDRE))
    return df.withColumns(
        {
            INEXISTANT: local.isNotNull() & (F.from_utc_timestamp(ete, PARIS) != local),
            name: F.when(absolu, texte.cast("timestamp"))
            .when(ambigu & (occurrence > 1), ete + F.expr("INTERVAL 1 HOUR"))
            .otherwise(ete),
        }
    )


def _typee(column: Column) -> SparkColumn:
    if column.kind is ColumnKind.MEASURE:
        return F.expr(f"try_cast(trim(`{column.name}`) as double)")
    texte = _texte(F.col(column.name))
    return F.coalesce(texte, F.lit("")) if column.vide_si_absent else texte


# Valeurs d'origine des lignes désignées, dans l'ordre de la source. Les contrôles lisent le
# résultat : chaque action Spark de plus recalculerait toute la table
def _origines(table: pa.Table, brute: pa.Table, name: str, lignes: pa.ChunkedArray) -> pa.Array:
    rangs = table[ORDRE].filter(lignes).combine_chunks()
    return brute[name].combine_chunks().take(rangs.sort())


def _verifier_instants(table: pa.Table, brute: pa.Table, name: str) -> None:
    if inexistants := _origines(table, brute, name, table[INEXISTANT]).to_pylist():
        raise NonExistentLocalTimeError(
            f"{inexistants[0]!r} n'existe pas dans le fuseau Europe/Paris (passage à l'heure d'été)"
        )
    if illisibles := _origines(table, brute, name, pc.is_null(table[name])).to_pylist():
        raise ValueError(f"horodatage illisible : {illisibles[0]!r}")


def _signaler_illisibles(table: pa.Table, brute: pa.Table, name: str) -> None:
    textes = _origines(table, brute, name, pc.is_null(table[name])).drop_null()
    for exemple in textes.filter(pc.not_equal(pc.utf8_trim(textes, " "), ""))[:3].to_pylist():
        logger.warning("valeur non numerique ignoree colonne=%s valeur=%r", name, exemple.strip())


def _table_brute(records: Sequence[dict[str, Any]], spec: DatasetSpec) -> pa.Table:
    colonnes = {
        nom: pa.array(
            [v if type(v := r.get(nom)) is str else _brut(v) for r in records], pa.string()
        )
        for nom in (c.name for c in spec.columns)
    }
    colonnes[ORDRE] = pa.array(range(len(records)), pa.int64())
    return pa.table(colonnes)


def records_to_table(
    records: Sequence[dict[str, Any]],
    *,
    spec: DatasetSpec,
    ingested_at: datetime,
) -> pa.Table:
    if ingested_at.tzinfo is None:
        raise ValueError("ingested_at doit être un datetime aware")
    if not records:
        return spec.schema.empty_table()

    technical = {INGESTED_AT_COLUMN, SOURCE_COLUMN}
    seen: set[str] = set().union(*(r.keys() for r in records))
    if missing := sorted(set(spec.schema.names) - seen - technical):
        logger.warning("colonnes absentes de la reponse API, remplies a null : %s", missing)

    brute = _table_brute(records, spec)
    requises = [c.name for c in spec.keys if not c.vide_si_absent]
    instant = spec.instant_column
    # Un seul `withColumns` : Spark relit toute la table à chaque `withColumn` enchaîné
    df = (
        session()
        .createDataFrame(brute)
        .filter(_tout([_texte(F.col(n)).isNotNull() for n in requises]))
        .withColumns(
            {c.name: _typee(c) for c in spec.columns if c.name != instant}
            | {
                INGESTED_AT_COLUMN: F.lit(ingested_at.astimezone(UTC)).cast("timestamp"),
                SOURCE_COLUMN: F.lit(spec.dataset_id),
            }
        )
    )
    if instant:
        df = _instant_utc(df, instant, [n for n in spec.key_names if n != instant])
    table = df.orderBy(*spec.key_names, ORDRE).toArrow()

    if (ecartes := len(records) - table.num_rows) > 0:
        logger.warning("%d enregistrement(s) sans cle complete %s ignore(s)", ecartes, requises)
    if instant:
        _verifier_instants(table, brute, instant)
    for column in spec.measures:
        _signaler_illisibles(table, brute, column.name)
    return _au_schema(table, spec.schema)


def _tout(conditions: list[SparkColumn]) -> SparkColumn:
    resultat = F.lit(True)
    for condition in conditions:
        resultat = resultat & condition
    return resultat


def _au_schema(table: pa.Table, schema: pa.Schema) -> pa.Table:
    return pa.Table.from_arrays([table.column(f.name).cast(f.type) for f in schema], schema=schema)


# Même contenu que le dernier fichier du jeu, date de chargement mise à part
def _deja_ecrit(table: pa.Table, dataset_dir: Path) -> Path | None:
    fichiers = dataset_dir.glob("ingest_date=*/*.parquet")
    dernier = max(fichiers, key=lambda f: (f.parent.name, f.stat().st_mtime_ns), default=None)
    if dernier is None or pq.read_metadata(dernier).num_rows != table.num_rows:
        return None
    # Lu comme fichier isolé : le dossier `ingest_date=…` ajouterait sinon une colonne
    ancien = pq.ParquetFile(dernier).read()
    if ancien.schema.names != table.schema.names:
        return None
    colonnes = [nom for nom in table.schema.names if nom != INGESTED_AT_COLUMN]
    return dernier if ancien.select(colonnes).equals(table.select(colonnes)) else None


# Bronze immuable : un fichier par contenu nouveau, partitionné par date d'ingestion. Une source
# relue sans changement rend le fichier déjà écrit
def write_parquet(
    table: pa.Table,
    *,
    dataset_dir: Path,
    run_id: str,
    ingest_date: date,
) -> Path:
    if (existant := _deja_ecrit(table, dataset_dir)) is not None:
        logger.info("contenu inchange, parquet reutilise path=%s", existant)
        return existant
    partition = dataset_dir / f"ingest_date={ingest_date.isoformat()}"
    partition.mkdir(parents=True, exist_ok=True)
    nom = f"part-{safe_run_id(run_id)}"
    path = partition / f"{nom}.parquet"
    # Même run_id le même jour (deux mois Tempo chargés à la suite) : nouveau fichier, sans écraser
    rang = 2
    while path.exists():
        path = partition / f"{nom}-{rang}.parquet"
        rang += 1
    pq.write_table(table, path, compression="zstd", compression_level=NIVEAU_ZSTD)
    logger.info("parquet ecrit rows=%d path=%s", table.num_rows, path)
    return path
