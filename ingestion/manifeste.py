from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

import duckdb
import httpx

TABLE = "manifeste_sources"
# Le relief s'ajoute case par case, et la carte en demande aussi hors de `refresh`
JEUX_CUMULES = frozenset({"relief_ign"})
# Silver n'en lit que le dernier chargement : les lignes plus anciennes ne donnent aucun chiffre
JEUX_DERNIER_CHARGEMENT = frozenset(
    {
        "bornes_recharge",
        "enedis_conso_secteurs_commune",
        "ouvertures_sirene_naf",
        "permis_activite",
        "reseaux_chaleur",
        "salaries_activite_commune",
        "surfaces_activite_commune",
        "trafic_routier",
    }
)

_PARAMETRE_SECRET = re.compile(
    r"token|jeton|secret|passw|pwd|signature|credential|session|auth(?!or)|key(id)?$|^cle|^sig$"
    r"|client_?id|^(user|login|e?mail)|^codicefiscale$",
    re.IGNORECASE,
)
# OMI : le numéro de la demande termine le chemin et ne sert qu'une fois
_DEMANDE_OMI = re.compile(r"(/rf)/\d+$")


@dataclass(frozen=True, slots=True)
class Fichier:
    url: str
    sha256: str
    octets: int
    telecharge_le: datetime


_releve: ContextVar[list[Fichier] | None] = ContextVar("releve", default=None)


# Relevé neuf à chaque étape : les fichiers d'une étape en échec ne passent pas à la suivante.
# Hors d'un relevé (appels à la demande d'une analyse), rien n'est retenu
@contextmanager
def suivre() -> Iterator[None]:
    jeton = _releve.set([])
    try:
        yield
    finally:
        _releve.reset(jeton)


# Fichiers reçus depuis le chargement précédent : chaque jeu se charge juste après sa lecture
def prendre() -> list[Fichier]:
    releve = _releve.get()
    if releve is None:
        return []
    fichiers = list(releve)
    releve.clear()
    return fichiers


def nettoyer_url(url: str) -> str:
    parties = urlsplit(url)
    requete = "&".join(
        parametre
        for parametre in parties.query.split("&")
        if not _PARAMETRE_SECRET.search(unquote(parametre.partition("=")[0]))
    )
    hote = parties.netloc.rpartition("@")[2]
    chemin = _DEMANDE_OMI.sub(r"\1", parties.path)
    return urlunsplit((parties.scheme, hote, chemin, requete, ""))


# L'adresse demandée, pas celle d'une redirection, souvent signée et de courte durée
def _url_demandee(reponse: httpx.Response) -> str:
    premiere = reponse.history[0] if reponse.history else reponse
    return nettoyer_url(str(premiere.request.url))


# Octets du fichier, compression de transport (Content-Encoding) défaite : ceux qu'enregistre un
# navigateur. Une réponse lue au fil de l'eau n'est retenue qu'une fois reçue jusqu'au bout
def noter(reponse: httpx.Response) -> None:
    releve = _releve.get()
    if releve is None:
        return
    url = _url_demandee(reponse)
    condense = hashlib.sha256()
    if reponse.is_closed:
        condense.update(reponse.content)
        releve.append(Fichier(url, condense.hexdigest(), len(reponse.content), datetime.now(UTC)))
        return
    lire = reponse.iter_bytes

    def lire_et_noter(taille: int | None = None) -> Iterator[bytes]:
        octets = 0
        for bloc in lire(taille):
            condense.update(bloc)
            octets += len(bloc)
            yield bloc
        releve.append(Fichier(url, condense.hexdigest(), octets, datetime.now(UTC)))

    reponse.iter_bytes = lire_et_noter


# Fichier gardé d'un essai interrompu : sa date est celle du téléchargement
def noter_fichier(url: str, chemin: Path) -> None:
    if (releve := _releve.get()) is None:
        return
    with chemin.open("rb") as flux:
        empreinte = hashlib.file_digest(flux, "sha256").hexdigest()
    infos = chemin.stat()
    releve.append(
        Fichier(
            nettoyer_url(url), empreinte, infos.st_size, datetime.fromtimestamp(infos.st_mtime, UTC)
        )
    )


def creer_table(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS bronze.{TABLE} (
            jeu VARCHAR NOT NULL,
            parquet VARCHAR NOT NULL,
            charge_le TIMESTAMPTZ NOT NULL,
            url VARCHAR NOT NULL,
            sha256 VARCHAR NOT NULL,
            octets BIGINT NOT NULL,
            telecharge_le TIMESTAMPTZ NOT NULL
        )
        """
    )


# `charge_le` est l'`ingested_at_utc` des lignes du bronze : il relie chaque ligne à ses fichiers,
# même quand un contenu identique fait réutiliser un Parquet plus ancien
def enregistrer(
    connection: duckdb.DuckDBPyConnection,
    jeu: str,
    parquet: Path | str,
    charge_le: datetime,
    fichiers: list[Fichier],
) -> None:
    # Chemin relatif au bronze : la base part avec l'application, sans les dossiers du poste
    relatif = "/".join(Path(parquet).parts[-3:])
    for f in fichiers:
        connection.execute(
            f"INSERT INTO bronze.{TABLE} VALUES (?, ?, ?, ?, ?, ?, ?)",
            [jeu, relatif, charge_le, f.url, f.sha256, f.octets, f.telecharge_le],
        )


# `jeu` : nom de la table bronze, ou du dossier bronze pour les fonds de la carte
def lire_manifeste(connection: duckdb.DuckDBPyConnection, jeu: str) -> dict[str, Any]:
    tables = {
        nom
        for (nom,) in connection.execute(
            "SELECT table_name FROM duckdb_tables()"
            " WHERE database_name = current_database() AND schema_name = 'bronze'"
        ).fetchall()
    }
    lignes: list[tuple] = []
    if TABLE in tables:
        lignes = connection.execute(
            "SELECT charge_le, url, sha256, octets, telecharge_le, parquet"
            f" FROM bronze.{TABLE} WHERE jeu = ? ORDER BY telecharge_le, rowid",
            [jeu],
        ).fetchall()
    connus = {ligne[0] for ligne in lignes}
    if jeu in tables:
        # Seuls comptent les chargements dont il reste des lignes
        vivants = {
            date
            for (date,) in connection.execute(
                f'SELECT DISTINCT ingested_at_utc FROM bronze."{jeu}"'
            ).fetchall()
        }
        if jeu in JEUX_DERNIER_CHARGEMENT and vivants:
            vivants = {max(vivants)}
        complet = vivants <= connus
    elif jeu in JEUX_CUMULES:
        vivants, complet = connus, False
    else:
        vivants, complet = ({max(connus)} if connus else set()), True
    fichiers = [
        {
            "url": url,
            "sha256": sha256,
            "octets": octets,
            "telecharge_le": telecharge_le.astimezone(UTC).isoformat(timespec="seconds"),
            "parquet": parquet,
        }
        for charge_le, url, sha256, octets, telecharge_le, parquet in lignes
        if charge_le in vivants
    ]
    statut = ("disponible" if complet else "partiel") if fichiers else "non disponible"
    return {"jeu": jeu, "statut": statut, "fichiers": fichiers}
