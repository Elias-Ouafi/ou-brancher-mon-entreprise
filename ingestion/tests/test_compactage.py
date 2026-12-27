from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from ingestion import cli, compactage
from ingestion.compactage import compacter


# Base d'avant : clé primaire, lignes mortes, et une vue qui en lit une autre créée après elle
@pytest.fixture
def base(tmp_path: Path) -> Path:
    chemin = tmp_path / "eco2mix.duckdb"
    with duckdb.connect(str(chemin)) as connection:
        connection.execute("create schema bronze")
        connection.execute("create schema silver")
        connection.execute(
            "create table bronze.mesures (cle bigint not null, valeur varchar, primary key (cle))"
        )
        for _ in range(3):
            connection.execute("delete from bronze.mesures")
            connection.execute(
                "insert into bronze.mesures select i, md5(i::varchar) from range(60000) t(i)"
            )
            connection.execute("checkpoint")
        connection.execute("create view silver.b as select * from bronze.mesures")
        connection.execute("create view silver.a as select * from eco2mix.silver.b where cle < 10")
        connection.execute("create or replace view silver.b as select * from bronze.mesures")
    return chemin


def test_compacter_allege_sans_perdre_une_ligne(base: Path) -> None:
    with duckdb.connect(str(base), read_only=True) as connection:
        contenu = connection.execute("select * from bronze.mesures order by cle").fetchall()

    avant, apres = compacter(base)

    assert apres < avant
    assert [f.name for f in base.parent.iterdir()] == ["eco2mix.duckdb"]
    with duckdb.connect(str(base), read_only=True) as connection:
        assert connection.execute("select * from bronze.mesures order by cle").fetchall() == contenu
        assert connection.execute("select count(*) from silver.a").fetchone() == (10,)
        contraintes = connection.execute(
            "select constraint_type from duckdb_constraints() where table_name = 'mesures'"
        ).fetchall()
        assert contraintes == [("NOT NULL",)]


def test_compactage_rate_laisse_la_base_intacte(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def panne(*_: object) -> None:
        raise RuntimeError("disque plein")

    monkeypatch.setattr(compactage, "_recreer_vues", panne)
    contenu = base.read_bytes()

    with pytest.raises(RuntimeError, match="disque plein"):
        compacter(base)

    assert base.read_bytes() == contenu
    assert [f.name for f in base.parent.iterdir()] == ["eco2mix.duckdb"]


@pytest.mark.parametrize("chemin", ["eco2mix.duckdb", ""])
def test_compacter_refuse_une_base_absente(tmp_path: Path, chemin: str) -> None:
    with pytest.raises(FileNotFoundError, match="warehouse absent"):
        compacter(tmp_path / chemin)


def test_vue_impossible_a_recreer_signalee() -> None:
    with duckdb.connect() as connection, pytest.raises(RuntimeError, match="impossibles"):
        compactage._recreer_vues(connection, ["create view v as select * from absente"])


def test_commande_compacter(base: Path, monkeypatch: pytest.MonkeyPatch, settings: object) -> None:
    vues: list[Path] = []
    monkeypatch.setattr(compactage, "compacter", vues.append)

    assert cli.main(["compacter"]) == 0
    assert len(vues) == 1
