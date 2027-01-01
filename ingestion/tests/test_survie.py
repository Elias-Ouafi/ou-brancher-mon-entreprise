from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pytest_httpx import HTTPXMock

from ingestion import manifeste
from ingestion.comparaison import lignes
from ingestion.config import Settings
from ingestion.diagnostic import formater_diagnostic, formater_essentiel, lire_diagnostic, verdict
from ingestion.extract_sirene import (
    RESSOURCES,
    SireneError,
    compter_ouvertures,
    derniere_cohorte,
    telecharger_ouvertures,
)
from ingestion.pipeline import run_survie_ingestion
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")
D = date.fromisoformat


# (siret, ouverture, commune, employeur à l'ouverture, fermeture)
def _fichiers(
    dossier: Path,
    etablissements: list[tuple[str, str, str, str, str | None]],
    successions: list[tuple[str, str, str, bool]] = (),
    societes: dict[str, tuple[str, int]] | None = None,
) -> dict[str, Path]:
    societes = societes or {}
    historique = []
    for siret, ouverture, _, employeur, fermeture in etablissements:
        historique.append(
            (siret, D(ouverture), D(fermeture) if fermeture else None, "A", employeur)
        )
        if fermeture:
            historique.append((siret, D(fermeture), None, "F", employeur))
    tables: dict[str, dict[str, Any]] = {
        "etablissements": {
            "siret": [e[0] for e in etablissements],
            "siren": [e[0][:9] for e in etablissements],
            "codeCommuneEtablissement": [e[2] for e in etablissements],
            "dateCreationEtablissement": [D(e[1]) for e in etablissements],
        },
        "historique": {
            "siret": [h[0] for h in historique],
            "dateDebut": [h[1] for h in historique],
            "dateFin": [h[2] for h in historique],
            "etatAdministratifEtablissement": [h[3] for h in historique],
            "caractereEmployeurEtablissement": [h[4] for h in historique],
            "activitePrincipaleEtablissement": ["62.01Z"] * len(historique),
            "nomenclatureActivitePrincipaleEtablissement": ["NAFRev2"] * len(historique),
        },
        "unites_legales": {
            "siren": sorted({e[0][:9] for e in etablissements}),
            "dateCreationUniteLegale": [
                D(societes.get(s, ("2015-01-01", 5710))[0])
                for s in sorted({e[0][:9] for e in etablissements})
            ],
            "categorieJuridiqueUniteLegale": [
                societes.get(s, ("2015-01-01", 5710))[1]
                for s in sorted({e[0][:9] for e in etablissements})
            ],
        },
        "successions": {
            "siretEtablissementPredecesseur": pa.array([s[0] for s in successions], pa.string()),
            "siretEtablissementSuccesseur": pa.array([s[1] for s in successions], pa.string()),
            "dateLienSuccession": pa.array([D(s[2]) for s in successions], pa.date32()),
            "continuiteEconomique": pa.array([s[3] for s in successions], pa.bool_()),
        },
    }
    dossier.mkdir(parents=True, exist_ok=True)
    chemins = {}
    for nom, colonnes in tables.items():
        chemins[nom] = dossier / f"{nom}.parquet"
        pq.write_table(pa.table(colonnes), chemins[nom])
    return chemins


def _comptes(chemins: dict[str, Path]) -> dict[tuple[str, str], tuple[float, float]]:
    return {
        (ligne["code_commune"], ligne["type_ouverture"]): (
            ligne["nb_ouvertures"],
            ligne["nb_actives_3_ans"],
        )
        for ligne in compter_ouvertures(chemins, 2022)
    }


def test_une_cohorte_attend_ses_trois_ans_et_onze_mois_de_recul() -> None:
    assert derniere_cohorte(D("2026-12-01")) == 2022
    assert derniere_cohorte(D("2026-11-30")) == 2021


def test_survie_au_terme_des_trois_ans(tmp_path: Path) -> None:
    A, B, C = "100000001", "100000002", "100000003"
    chemins = _fichiers(
        tmp_path,
        [
            # Fermé la veille du terme, et le lendemain
            (f"{A}00011", "2015-01-10", "01001", "O", "2018-01-09"),
            (f"{B}00011", "2015-01-10", "01001", "O", "2018-01-11"),
            # Seconde implantation, trois ans après la société
            (f"{C}00011", "2010-01-01", "01001", "O", None),
            (f"{C}00022", "2015-06-01", "02002", "O", None),
        ],
        societes={C: ("2010-01-01", 5710)},
    )

    lignes = {
        (x["code_commune"], x["type_ouverture"], x["annee"]): (
            x["nb_ouvertures"],
            x["nb_actives_3_ans"],
        )
        for x in compter_ouvertures(chemins, 2022)
    }
    assert lignes == {
        ("01001", "entreprise", "2010"): (1, 1),
        ("01001", "entreprise", "2015"): (2, 1),
        ("02002", "antenne", "2015"): (1, 1),
    }


# Ni personne physique (1000), ni société civile (6540), ni établissement sans salarié à l'ouverture
def test_hors_champ_ecarte(tmp_path: Path) -> None:
    chemins = _fichiers(
        tmp_path,
        [
            ("20000000100011", "2015-01-10", "01001", "O", None),
            ("20000000200011", "2015-01-10", "01001", "O", None),
            ("20000000300011", "2015-01-10", "01001", "N", None),
            ("20000000400011", "2023-01-10", "01001", "O", None),
        ],
        societes={
            "200000001": ("2015-01-01", 1000),
            "200000002": ("2015-01-01", 6540),
            "200000004": ("2023-01-01", 5710),
        },
    )
    assert _comptes(chemins) == {}


# Un déménagement n'est ni une ouverture ni une mort, qu'il soit déclaré ou non ; une succession
# sans continuité est une mort, et un successeur fermé avant le terme aussi
@pytest.mark.parametrize(
    ("continuite", "fermeture_successeur", "actives"),
    [(True, None, 1), (True, "2017-06-01", 0), (False, None, 0)],
)
def test_succession_suivie_jusqu_au_terme(
    tmp_path: Path, continuite: bool, fermeture_successeur: str | None, actives: int
) -> None:
    ancien, nouveau = "30000000100011", "30000000200011"
    chemins = _fichiers(
        tmp_path,
        [
            (ancien, "2015-01-10", "01001", "O", "2016-06-01"),
            (nouveau, "2016-06-15", "02002", "O", fermeture_successeur),
        ],
        [(ancien, nouveau, "2016-06-01", continuite)],
        {"300000002": ("2016-06-10", 5710)},
    )
    assert _comptes(chemins) == {("01001", "entreprise"): (1, actives)}


def test_demenagement_non_declare_dans_le_departement(tmp_path: Path) -> None:
    chemins = _fichiers(
        tmp_path,
        [
            ("40000000100011", "2015-01-10", "01001", "O", "2016-06-01"),
            ("40000000100022", "2016-06-10", "01004", "O", None),
        ],
    )
    assert _comptes(chemins) == {("01001", "entreprise"): (1, 1)}


def test_reorganisation_en_bloc_ecartee(tmp_path: Path) -> None:
    siege = ("50000000100001", "2015-01-10", "01001", "O", None)
    bloc = [(f"500000001{k:05d}", "2018-01-01", "02002", "O", None) for k in range(100, 120)]
    assert _comptes(_fichiers(tmp_path / "a", [siege, *bloc])) == {("01001", "entreprise"): (1, 1)}
    assert ("02002", "antenne") in _comptes(_fichiers(tmp_path / "b", [siege, *bloc[:-1]]))


URL = "https://sirene.test/"


def _publier(
    httpx_mock: HTTPXMock, chemins: dict[str, Path], *, date_publication: str = "2026-12-01"
) -> None:
    httpx_mock.add_response(
        url=f"{URL}fiche",
        json={
            "resources": [
                {
                    "id": RESSOURCES[nom],
                    "url": f"{URL}{nom}",
                    "last_modified": f"{date_publication}T08:00:00",
                    "checksum": {
                        "type": "sha1",
                        "value": hashlib.sha1(chemin.read_bytes()).hexdigest(),
                    },
                }
                for nom, chemin in chemins.items()
            ]
        },
        is_reusable=True,
    )


@pytest.fixture
def reglages(settings: Settings, tmp_path: Path) -> Settings:
    return settings.model_copy(
        update={"sirene_jeu_url": f"{URL}fiche", "sirene_dir": tmp_path / "sirene"}
    )


def test_chargement_une_fois_par_cohorte_et_fichiers_effaces(
    httpx_mock: HTTPXMock, reglages: Settings, tmp_path: Path
) -> None:
    chemins = _fichiers(
        tmp_path / "source", [("60000000100011", "2022-01-10", "01001", "O", None)],
        societes={"600000001": ("2022-01-01", 5710)},
    )  # fmt: skip
    _publier(httpx_mock, chemins)
    for nom, chemin in chemins.items():
        httpx_mock.add_response(url=f"{URL}{nom}", content=chemin.read_bytes())

    premier, second = datetime(2026, 12, 5, tzinfo=UTC), datetime(2027, 1, 5, tzinfo=UTC)
    with manifeste.suivre():
        assert run_survie_ingestion(settings=reglages, now=premier) is not None
    assert list(reglages.sirene_dir.glob("*.parquet")) == []
    # Même cohorte : la fiche seule est relue, et la date avance
    assert run_survie_ingestion(settings=reglages, now=second) is None

    with duckdb.connect(str(reglages.duckdb_path), read_only=True) as connection:
        assert connection.execute(
            "select code_commune, annee, nb_ouvertures, ingested_at_utc"
            " from bronze.ouvertures_sirene_naf"
        ).fetchall() == [("01001", "2022", 1.0, second)]
        lu = manifeste.lire_manifeste(connection, "ouvertures_sirene_naf")
    # Le manifeste suit la date : les fichiers du calcul restent rattachés aux lignes
    assert lu["statut"] == "disponible"
    empreintes = {f["url"]: f["sha256"] for f in lu["fichiers"]}
    for nom, chemin in chemins.items():
        assert empreintes[f"{URL}{nom}"] == hashlib.sha256(chemin.read_bytes()).hexdigest()
    # Aucun en-tête ne nomme le projet
    assert all("brancher" not in str(r.headers).lower() for r in httpx_mock.get_requests())


# Un essai interrompu laisse le fichier : il n'est pas retéléchargé, son empreinte est relue
def test_empreinte_d_un_fichier_deja_telecharge(
    httpx_mock: HTTPXMock, reglages: Settings, tmp_path: Path
) -> None:
    chemins = _fichiers(tmp_path / "source", [("60000000100011", "2022-01-10", "01001", "O", None)])
    _publier(httpx_mock, chemins)
    reglages.sirene_dir.mkdir()
    for nom, chemin in chemins.items():
        (reglages.sirene_dir / f"{nom}.parquet").write_bytes(chemin.read_bytes())
    with manifeste.suivre():
        telecharger_ouvertures(None, settings=reglages)
        fiche, *fichiers = manifeste.prendre()
    assert fiche.url == f"{URL}fiche"
    assert [(f.url, f.sha256, f.octets) for f in fichiers] == [
        (f"{URL}{nom}", hashlib.sha256(c.read_bytes()).hexdigest(), c.stat().st_size)
        for nom, c in chemins.items()
    ]


def test_telechargement_tronque_refuse(
    httpx_mock: HTTPXMock, reglages: Settings, tmp_path: Path
) -> None:
    chemins = _fichiers(tmp_path / "source", [("60000000100011", "2022-01-10", "01001", "O", None)])
    _publier(httpx_mock, chemins)
    httpx_mock.add_response(url=f"{URL}etablissements", content=b"tronque")
    with pytest.raises(SireneError, match="incomplet"):
        telecharger_ouvertures(None, settings=reglages)


def test_fiche_sans_les_fichiers(httpx_mock: HTTPXMock, reglages: Settings) -> None:
    httpx_mock.add_response(url=f"{URL}fiche", json={"resources": []})
    with pytest.raises(SireneError, match="absents"):
        telecharger_ouvertures(None, settings=reglages)


@avec_dbt
def test_survie_du_secteur_ou_a_defaut_de_toutes_les_activites(medallion_db: Path) -> None:
    informatique = lire_diagnostic(
        territoire("69381", "Lyon"), activite="data-center", database=medallion_db
    )
    ligne = (
        "Survie à 3 ans : 90,0 % des 150 établissements ouverts de 2018 à 2022 dans la zone"
        " d'emploi Lyon (information et communication) étaient encore actifs 3 ans après,"
        " comme en France à activités égales (90,0 %)"
    )
    assert ligne in formater_essentiel(informatique)
    assert ligne in formater_diagnostic(informatique)
    tableau = {li.indicateur: li.valeurs for li in lignes([informatique, informatique])}
    assert tableau["Survie à 3 ans (Sirene)"][0].startswith("90,0 % des 150 établissements")

    industrie = lire_diagnostic(
        territoire("69123", "Lyon"), activite="industrie", database=medallion_db
    )
    texte = formater_essentiel(industrie)
    assert "des 400 établissements" in texte
    assert "faute d'assez d'ouvertures en industrie manufacturière" in texte
    # Ajaccio garde moins de restaurants : Lyon est au-dessus de la France à activités égales
    assert "étaient encore actifs 3 ans après, plus qu'en France" in texte


@avec_dbt
def test_critere_pour_information_hors_conclusion(medallion_db: Path) -> None:
    lyon = lire_diagnostic(territoire("69123", "Lyon"), database=medallion_db)
    critere = next(c for c in verdict(lyon) if c.nom == "Survie à 3 ans")
    assert (critere.etat, critere.groupe) == ("info", "departage")
    assert critere.valeur == "90,0 % encore actifs, plus qu'en France"
    assert "pas la probabilité que le projet vive" in critere.detail

    en_dessous = replace(lyon, survie=replace(lyon.survie, position_france="en dessous"))
    critere = next(c for c in verdict(en_dessous) if c.nom == "Survie à 3 ans")
    assert (critere.etat, critere.valeur) == ("info", "90,0 % encore actifs, moins qu'en France")


@avec_dbt
def test_trop_peu_d_ouvertures_non_evalue(medallion_db: Path) -> None:
    ajaccio = lire_diagnostic(territoire("2A004", "Ajaccio"), database=medallion_db)
    assert ajaccio.survie is None
    critere = next(c for c in verdict(ajaccio) if c.nom == "Survie à 3 ans")
    assert (critere.etat, critere.valeur) == ("inconnu", "non évalué")
    assert "Survie à 3 ans : non évaluée" in formater_diagnostic(ajaccio)
    sans_source = replace(ajaccio, chargements={})
    assert "Survie à 3 ans : non évaluée" not in formater_diagnostic(sans_source)


@avec_dbt
def test_communes_au_code_en_vigueur(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        communes = connection.execute(
            "select code_insee_commune, sum(nb_ouvertures) from silver.ouvertures_sirene"
            " where annee = 2022 group by 1 order by 1"
        ).fetchall()
    # Commune disparue reversée à 01001 ; arrondissements de Lyon réunis
    assert communes == [("01001", 2), ("2A004", 10), ("69123", 40), ("69290", 40)]


# Changer l'issue ou le nombre des ouvertures d'une cohorte ne doit rien changer à ce que le modèle
# savait avant elle
@avec_dbt
def test_variables_arretees_avant_l_ouverture(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        ligne = connection.execute(
            "select derniere_cohorte_connue, taux_secteur, ouvertures_zone_3_ans"
            " from intermediaire.fct_apprentissage_survie"
            " where cohorte = 2022 and code_insee_commune = '69123' and code_naf2 = '62'"
        ).fetchone()
    assert ligne is not None
    assert ligne[0] == 2018
    # Trois cohortes de 80 ouvertures dans la zone d'emploi, 2019 à 2021
    assert ligne[2] == 240
