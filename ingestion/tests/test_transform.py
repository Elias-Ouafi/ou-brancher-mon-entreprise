from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from ingestion.datasets import KEY_COLUMN, NATIONAL_TR
from ingestion.transform import (
    NonExistentLocalTimeError,
    records_to_table,
    write_parquet,
)

SCHEMA = NATIONAL_TR.schema
INGESTED_AT = datetime(2026, 9, 7, 6, 30, tzinfo=UTC)


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def normalize_datetimes(valeurs: list[str]) -> list[datetime]:
    lignes = [{"date_heure": v, "perimetre": "France", "consommation": 1} for v in valeurs]
    table = records_to_table(lignes, spec=NATIONAL_TR, ingested_at=INGESTED_AT)
    return table.column(KEY_COLUMN).to_pylist()


def to_utc(valeur: str) -> datetime:
    return normalize_datetimes([valeur])[0]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-09-07T03:00:00+00:00", utc(2026, 9, 7, 3, 0)),
        ("2026-09-07T03:00:00Z", utc(2026, 9, 7, 3, 0)),
        # Décalage explicite : l'instant est déjà non ambigu
        ("2026-09-07T05:00:00+02:00", utc(2026, 9, 7, 3, 0)),
        # Heure locale naïve, en heure d'été (UTC+2)
        ("2026-09-07 05:00:00", utc(2026, 9, 7, 3, 0)),
        # Heure locale naïve, en heure d'hiver (UTC+1)
        ("2026-01-15 05:00:00", utc(2026, 1, 15, 4, 0)),
        # Le saut 01:45 -> 03:00 en local reste continu en UTC
        ("2026-03-29 01:45:00", utc(2026, 3, 29, 0, 45)),
        ("2026-03-29 03:00:00", utc(2026, 3, 29, 1, 0)),
        # Heure répétée d'octobre, isolée : la première occurrence (heure d'été)
        ("2026-10-25 02:30:00", utc(2026, 10, 25, 0, 30)),
    ],
)
def test_to_utc_en_heure_d_ete_et_d_hiver(raw: str, expected: datetime) -> None:
    assert to_utc(raw) == expected


# 02:30 n'existe pas le 29 mars 2026 : on refuse de deviner
def test_march_nonexistent_local_time_is_rejected() -> None:
    with pytest.raises(NonExistentLocalTimeError, match="heure d'été"):
        to_utc("2026-03-29 02:30:00")


# L'heure locale 02:00-02:45 apparaît deux fois : deux instants distincts
def test_october_repeated_hour_is_disambiguated_by_sequence() -> None:
    instants = normalize_datetimes(
        [
            "2026-10-25 01:45:00",
            "2026-10-25 02:00:00",
            "2026-10-25 02:15:00",
            "2026-10-25 02:30:00",
            "2026-10-25 02:45:00",
            "2026-10-25 02:00:00",
            "2026-10-25 02:15:00",
            "2026-10-25 02:30:00",
            "2026-10-25 02:45:00",
            "2026-10-25 03:00:00",
        ]
    )

    assert instants[0] == utc(2026, 10, 24, 23, 45)
    assert instants[1] == utc(2026, 10, 25, 0, 0)
    assert instants[5] == utc(2026, 10, 25, 1, 0)
    assert instants[-1] == utc(2026, 10, 25, 2, 0)

    # Aucun doublon, aucun retour en arrière : la clé de MERGE reste unique
    assert len(set(instants)) == len(instants)
    assert instants == sorted(instants)
    steps = {b - a for a, b in pairwise(instants)}
    assert steps == {timedelta(minutes=15)}


def test_records_to_table_applies_schema_and_metadata() -> None:
    records = [
        {"date_heure": "2026-09-07T03:15:00+00:00", "consommation": 41800, "perimetre": "France"},
        {"date_heure": "2026-09-07T03:00:00+00:00", "consommation": 42000, "perimetre": "France"},
    ]

    table = records_to_table(records, spec=NATIONAL_TR, ingested_at=INGESTED_AT)

    assert table.schema == SCHEMA
    # La table est triée par clé, quel que soit l'ordre d'arrivée
    assert table.column(KEY_COLUMN).to_pylist() == [utc(2026, 9, 7, 3, 0), utc(2026, 9, 7, 3, 15)]
    assert table.column("consommation").to_pylist() == [42000.0, 41800.0]
    # Colonne du schéma absente de la réponse : présente et nulle
    assert table.column("nucleaire").to_pylist() == [None, None]
    assert table.column("source_dataset").to_pylist() == ["eco2mix-national-tr"] * 2
    assert table.column("ingested_at_utc").to_pylist() == [INGESTED_AT] * 2


# Trois exemples au plus par colonne, dans l'ordre de la source et non dans celui de la clé
def test_records_to_table_reports_unreadable_measures(caplog: pytest.LogCaptureFixture) -> None:
    valeurs = ["ND", " x ", "", "12", "1,5", "abc"]
    records = [
        {"date_heure": f"2026-09-07T{9 - i:02d}:00:00Z", "consommation": v}
        for i, v in enumerate(valeurs)
    ]

    with caplog.at_level("WARNING", logger="ingestion.transform"):
        table = records_to_table(
            [*records, {"consommation": "zz"}], spec=NATIONAL_TR, ingested_at=INGESTED_AT
        )

    assert table.column("consommation").to_pylist() == [None, None, 12.0, None, None, None]
    assert [r.args for r in caplog.records if "valeur non" in r.msg] == [
        ("consommation", "ND"),
        ("consommation", "x"),
        ("consommation", "1,5"),
    ]
    assert [r.args for r in caplog.records if "sans cle" in r.msg] == [(1, ["date_heure"])]


# Le bronze garde chaque extraction : un même run_id le même jour n'écrase pas la précédente
def test_write_parquet_never_overwrites_an_earlier_run(tmp_path) -> None:
    chemins = [
        write_parquet(
            _lot(consommation, 7),
            dataset_dir=tmp_path / "rte_tempo",
            # `:` est interdit dans un nom de fichier Windows
            run_id="manual:1",
            ingest_date=date(2026, 9, 7),
        )
        for consommation in (42000, 42100, 42200)
    ]

    assert [c.name for c in chemins] == [
        "part-manual-1.parquet",
        "part-manual-1-2.parquet",
        "part-manual-1-3.parquet",
    ]
    assert all(pq.read_table(c).num_rows == 1 for c in chemins)


def _lot(consommation: int, jour: int) -> pa.Table:
    return records_to_table(
        [{"date_heure": "2026-09-07T03:00:00+00:00", "consommation": consommation}],
        spec=NATIONAL_TR,
        ingested_at=datetime(2026, 9, jour, 6, 30, tzinfo=UTC),
    )


# Relire une source inchangée ne stocke pas une copie de plus ; une révision, elle, s'écrit
def test_write_parquet_reuses_the_file_of_an_unchanged_source(tmp_path) -> None:
    chemins = [
        write_parquet(
            _lot(consommation, jour),
            dataset_dir=tmp_path,
            run_id="refresh",
            ingest_date=date(2026, 9, jour),
        )
        for consommation, jour in [(42000, 7), (42000, 8), (42500, 9), (42000, 10)]
    ]

    assert chemins[1] == chemins[0]
    assert len(set(chemins)) == 3
    assert len(list(tmp_path.rglob("*.parquet"))) == 3
