from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from ingestion.datasets import NATIONAL_TR
from ingestion.transform import records_to_table, write_parquet
from ingestion.warehouse import DuckDBLoader

T0 = "2026-09-07T03:00:00+00:00"


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


@pytest.fixture
def make_parquet(tmp_path: Path):
    counter = 0

    def _make(*batches: tuple[list[dict[str, Any]], datetime]) -> Path:
        nonlocal counter
        counter += 1
        tables = [
            records_to_table(records, spec=NATIONAL_TR, ingested_at=ingested_at)
            for records, ingested_at in batches
        ]
        return write_parquet(
            pa.concat_tables(tables),
            dataset_dir=tmp_path / "eco2mix_national_tr",
            run_id=f"test-{counter}",
            ingest_date=date(2026, 9, 7),
        )

    return _make


@pytest.fixture
def loader() -> DuckDBLoader:
    with DuckDBLoader(":memory:") as instance:
        yield instance


# Contenu inchangé : le Parquet est l'ancien, mais la source a bien été relue aujourd'hui
def test_merge_can_date_the_load_later_than_the_file(loader: DuckDBLoader, make_parquet) -> None:
    parquet = make_parquet(([{"date_heure": T0, "consommation": 42000}], utc(2026, 9, 7, 6, 0)))

    loader.merge_parquet(parquet, ingested_at=utc(2026, 10, 1, 6, 0))

    assert loader.connection.execute(
        "SELECT ingested_at_utc FROM bronze.national_tr"
    ).fetchone() == (utc(2026, 10, 1, 6, 0),)


# Les données temps réel sont révisées : la dernière version gagne
def test_merge_overwrites_revised_values(loader: DuckDBLoader, make_parquet) -> None:
    initial = make_parquet(([{"date_heure": T0, "consommation": 42000}], utc(2026, 9, 7, 6, 0)))
    revised = make_parquet(([{"date_heure": T0, "consommation": 42500}], utc(2026, 9, 7, 7, 0)))

    loader.merge_parquet(initial)
    result = loader.merge_parquet(revised)

    assert loader.row_count() == 1
    assert result.rows_updated == 1
    row = loader.connection.execute(
        "SELECT consommation, ingested_at_utc FROM bronze.national_tr"
    ).fetchone()
    assert row == (42500.0, utc(2026, 9, 7, 7, 0))


# Un même `date_heure` deux fois dans le fichier : une seule ligne insérée
def test_merge_keeps_the_latest_revision_within_a_single_batch(
    loader: DuckDBLoader, make_parquet
) -> None:
    parquet = make_parquet(
        ([{"date_heure": T0, "consommation": 42000}], utc(2026, 9, 7, 6, 0)),
        ([{"date_heure": T0, "consommation": 42500}], utc(2026, 9, 7, 7, 0)),
    )

    result = loader.merge_parquet(parquet)

    assert result.rows_in_file == 2
    assert result.rows_merged == 1
    assert result.rows_in_file - result.rows_merged == 1
    assert loader.row_count() == 1
    assert loader.connection.execute("SELECT consommation FROM bronze.national_tr").fetchone() == (
        42500.0,
    )
