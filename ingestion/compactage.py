from __future__ import annotations

import logging
import re
from pathlib import Path

import duckdb

logger = logging.getLogger(__name__)

_CLE_PRIMAIRE = re.compile(r",\s*PRIMARY KEY\s*\(([^)]*)\)")


# Chaque fusion laisse des lignes mortes et DuckDB ne rend jamais la place libérée : on recopie les
# lignes vivantes dans une base neuve, qui prend la place de l'ancienne une fois vérifiée
def compacter(base: Path) -> tuple[int, int]:
    base = Path(base)
    if not base.is_file():
        raise FileNotFoundError(f"warehouse absent : {base}")
    # Même nom de fichier dans un dossier voisin : les vues citent la base par son nom
    neuve = base.parent / "compactage" / base.name
    neuve.parent.mkdir(exist_ok=True)
    neuve.unlink(missing_ok=True)
    avant = base.stat().st_size
    try:
        # Vide le journal : laissé à côté de la base neuve, il y serait rejoué
        with duckdb.connect(str(base)) as connection:
            connection.execute("checkpoint")
        _recopier(base, neuve)
        neuve.replace(base)
    finally:
        neuve.unlink(missing_ok=True)
        neuve.parent.rmdir()
    apres = base.stat().st_size
    logger.info("compactage : %.0f Mo -> %.0f Mo", avant / 1e6, apres / 1e6)
    return avant, apres


def _recopier(base: Path, neuve: Path) -> None:
    with duckdb.connect(str(neuve)) as connection:
        connection.execute(f"attach '{str(base).replace("'", "''")}' as source (read_only)")
        tables = connection.execute(
            "select schema_name, table_name, sql from duckdb_tables()"
            " where database_name = 'source'"
        ).fetchall()
        vues = connection.execute(
            "select schema_name, view_name, sql from duckdb_views()"
            " where database_name = 'source' and not internal"
        ).fetchall()
        for schema in {schema for schema, *_ in tables + vues}:
            connection.execute(f'create schema if not exists "{schema}"')
        for schema, table, sql in tables:
            nom = f'"{schema}"."{table}"'
            connection.execute(_CLE_PRIMAIRE.sub("", sql))
            # Une clé primaire perd ici son index, pas l'interdiction des valeurs nulles
            if cle := _CLE_PRIMAIRE.search(sql):
                for colonne in cle[1].split(","):
                    connection.execute(f"alter table {nom} alter {colonne} set not null")
            connection.execute(f"insert into {nom} from source.{nom}")
            (copiees, attendues) = connection.execute(
                f"select (select count(*) from {nom}), (select count(*) from source.{nom})"
            ).fetchone()
            if copiees != attendues:
                raise RuntimeError(f"compactage de {nom} : {copiees} lignes sur {attendues}")
        _recreer_vues(connection, [sql for *_, sql in vues])
        connection.execute("detach source")


# Une vue peut en lire une autre : on repasse tant qu'un tour en crée au moins une
def _recreer_vues(connection: duckdb.DuckDBPyConnection, vues: list[str]) -> None:
    while vues:
        reste = []
        for sql in vues:
            try:
                connection.execute(sql)
            except duckdb.CatalogException:
                reste.append(sql)
        if len(reste) == len(vues):
            raise RuntimeError(f"vues impossibles a recreer : {reste}")
        vues = reste
