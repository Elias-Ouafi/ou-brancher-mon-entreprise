from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import httpx
import pyarrow.parquet as pq
import pytest
from pytest_httpx import HTTPXMock

from ingestion import extract_geo, manifeste, pipeline
from ingestion.config import Settings
from ingestion.export_app import exporter_base
from ingestion.extract_gaspar import telecharger_archive
from ingestion.extract_omi import telecharger_quotations
from ingestion.tests import test_dvf, test_gaspar, test_omi
from ingestion.tests.test_mobilite import ENTETE, IRVE

RECENT = (ENTETE + "A0001;700000;6600000;701000;6600000;9000;2024;C;10\n").encode()
ANCIEN = (ENTETE + "N0007;652000;6862000;653000;6862000;5000;2019;N;8\n").encode()


def _sha(contenu: bytes) -> str:
    return hashlib.sha256(contenu).hexdigest()


def _lire(settings: Settings, jeu: str, base: Path | None = None) -> dict:
    with duckdb.connect(str(base or settings.duckdb_path), read_only=True) as connection:
        return manifeste.lire_manifeste(connection, jeu)


# Comme `refresh` : un relevé par étape
def _etape(executer, settings: Settings) -> None:
    with manifeste.suivre():
        executer(settings=settings)


@pytest.mark.parametrize(
    ("url", "attendue"),
    [
        ("https://a.test/f.csv?annee=2025&$filter=x%20eq%201", None),
        ("https://moi:motdepasse@a.test/f.csv", "https://a.test/f.csv"),
        ("https://a.test/f?token=s&annee=2025&api_key=s&apikey=s", "https://a.test/f?annee=2025"),
        ("https://a.test/f?X-Amz-Signature=s&X-Amz-Credential=s&sig=s", "https://a.test/f"),
        ("https://a.test/f?access%5Ftoken=s&client_id=s&codiceFiscale=s", "https://a.test/f"),
        ("https://a.test/f?a=1#access_token=s", "https://a.test/f?a=1"),
        ("https://a.test/api/rf/77", "https://a.test/api/rf"),
    ],
)
def test_url_sans_identifiant_ni_jeton(url: str, attendue: str | None) -> None:
    assert manifeste.nettoyer_url(url) == (attendue or url)


def test_jeu_de_plusieurs_fichiers_et_url_a_jeton(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    reglages = settings.model_copy(
        update={
            "trafic_concede_url": "https://a.test/recent.csv?token=SECRET&annee=2024",
            "trafic_national_url": "https://a.test/ancien.csv",
        }
    )
    httpx_mock.add_response(url=reglages.trafic_concede_url, content=RECENT)
    httpx_mock.add_response(url=reglages.trafic_national_url, content=ANCIEN)

    avant = datetime.now(UTC).replace(microsecond=0)
    _etape(pipeline.run_trafic_ingestion, reglages)

    lu = _lire(reglages, "trafic_routier")
    assert lu["statut"] == "disponible"
    assert [(f["url"], f["sha256"], f["octets"]) for f in lu["fichiers"]] == [
        ("https://a.test/recent.csv?annee=2024", _sha(RECENT), len(RECENT)),
        ("https://a.test/ancien.csv", _sha(ANCIEN), len(ANCIEN)),
    ]
    for fichier in lu["fichiers"]:
        assert avant <= datetime.fromisoformat(fichier["telecharge_le"]) <= datetime.now(UTC)
        assert (reglages.bronze_dir / fichier["parquet"]).is_file()
    assert b"SECRET" not in reglages.duckdb_path.read_bytes()


# Les données typées sont les mêmes, pas le fichier : le Parquet est réutilisé, l'empreinte non
def test_parquet_reutilise_garde_l_empreinte_du_dernier_fichier(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    autre_ordre = IRVE.replace(b"45.75,4.85,22,", b"45.750,4.850,22,")
    httpx_mock.add_response(content=IRVE)
    httpx_mock.add_response(content=autre_ordre)

    _etape(pipeline.run_bornes_ingestion, settings)
    [premier] = _lire(settings, "bornes_recharge")["fichiers"]
    _etape(pipeline.run_bornes_ingestion, settings)
    lu = _lire(settings, "bornes_recharge")

    assert len(list(settings.bronze_dir.rglob("*.parquet"))) == 1
    [second] = lu["fichiers"]
    assert lu["statut"] == "disponible"
    assert second["parquet"] == premier["parquet"]
    assert (premier["sha256"], second["sha256"]) == (_sha(IRVE), _sha(autre_ordre))


def test_base_chargee_avant_le_manifeste(httpx_mock: HTTPXMock, settings: Settings) -> None:
    absent = {"jeu": "bornes_recharge", "statut": "non disponible", "fichiers": []}
    with duckdb.connect() as vide:
        assert manifeste.lire_manifeste(vide, "bornes_recharge") == absent

    # Hors d'un relevé, aucune empreinte : l'état d'une base chargée avant cette table
    httpx_mock.add_response(content=IRVE)
    pipeline.run_bornes_ingestion(settings=settings)
    assert _lire(settings, "bornes_recharge") == absent
    with duckdb.connect(str(settings.duckdb_path)) as connection:
        connection.execute(f"drop table bronze.{manifeste.TABLE}")
    assert _lire(settings, "bornes_recharge") == absent


def _gaspar(commune: str) -> bytes:
    plan = f"PPRN-I;PPRI;Inondation;{commune};11;Inondation;;;;;2001-01-01;2002-01-01;Approuvé;"
    return test_gaspar.archive(
        **{
            "ddrm_risq_gaspar_2026-10-05.csv": f"{test_gaspar.ENTETE}\n{commune};Ain;Séisme;13\n",
            "pprn_gaspar_2026-10-05.csv": f"{test_gaspar.ENTETE_PLANS}\n{plan}\n",
        }
    )


# Une ligne chargée sans empreinte et absente du fichier suivant reste dans le bronze
def test_lignes_anciennes_sans_empreinte(httpx_mock: HTTPXMock, settings: Settings) -> None:
    httpx_mock.add_response(content=_gaspar("01001"))
    httpx_mock.add_response(content=_gaspar("01002"))
    pipeline.run_gaspar_ingestion(settings=settings)
    _etape(pipeline.run_gaspar_ingestion, settings)
    lu = _lire(settings, "gaspar_risques")
    assert (lu["statut"], len(lu["fichiers"])) == ("partiel", 1)


def test_silver_qui_ne_lit_que_le_dernier_chargement(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    silver = Path(__file__).parents[2] / "dbt/models/silver"
    modeles = [m.read_text(encoding="utf-8") for m in silver.rglob("*.sql")]
    assert {
        jeu
        for modele in modeles
        if "max(ingested_at_utc) over ()" in modele
        for jeu in re.findall(r"source\('bronze', '(\w+)'\)", modele)
    } == manifeste.JEUX_DERNIER_CHARGEMENT

    httpx_mock.add_response(content=IRVE)
    httpx_mock.add_response(content=IRVE.replace(b"45.75,4.85", b"46.75,4.85"))
    pipeline.run_bornes_ingestion(settings=settings)
    _etape(pipeline.run_bornes_ingestion, settings)
    lu = _lire(settings, "bornes_recharge")
    assert (lu["statut"], len(lu["fichiers"])) == ("disponible", 1)


def test_une_archive_pour_deux_tables(httpx_mock: HTTPXMock, settings: Settings) -> None:
    contenu = _gaspar("01001")
    httpx_mock.add_response(url=settings.gaspar_url, content=contenu)
    _etape(pipeline.run_gaspar_ingestion, settings)
    for jeu in ("gaspar_plans", "gaspar_risques"):
        assert [f["sha256"] for f in _lire(settings, jeu)["fichiers"]] == [_sha(contenu)]


# Fichier lu au fil de l'eau : l'empreinte porte sur le .gz reçu, pas sur le CSV décompressé
def test_fichier_lu_au_fil_de_l_eau(httpx_mock: HTTPXMock, settings: Settings) -> None:
    reglages = settings.model_copy(update={"dvf_url": test_dvf.URL, "dvf_nb_annees": 1})
    annee = datetime.now(UTC).year
    contenu = test_dvf._csv(
        f"1,{annee}-02-01,000001,Vente,100000,01053,01,{test_dvf.ACTIVITE},50,5.2,46.2\n"
    )
    httpx_mock.add_response(url=test_dvf.URL.format(annee=annee), content=contenu)
    _etape(pipeline.run_locaux_ingestion, reglages)
    [fichier] = _lire(reglages, "ventes_locaux")["fichiers"]
    assert (fichier["sha256"], fichier["octets"]) == (_sha(contenu), len(contenu))


def test_redirection_et_reponses_en_erreur(httpx_mock: HTTPXMock, settings: Settings) -> None:
    demandee = "https://a.test/stable"
    signee = "https://stockage.test/f?X-Amz-Signature=s"
    reglages = settings.model_copy(update={"gaspar_url": demandee})
    httpx_mock.add_response(url=demandee, status_code=503)
    httpx_mock.add_response(url=demandee, status_code=302, headers={"Location": signee})
    httpx_mock.add_response(url=signee, content=b"contenu")
    with manifeste.suivre():
        telecharger_archive(settings=reglages)
        [fichier] = manifeste.prendre()
        assert manifeste.prendre() == []
    assert (fichier.url, fichier.sha256) == (demandee, _sha(b"contenu"))


# Un fichier reçu par une étape en échec ne se rattache pas au jeu suivant
def test_releve_neuf_a_chaque_etape(settings: Settings) -> None:
    requete = httpx.Request("GET", "https://a.test/f")
    with pytest.raises(ValueError, match="illisible"), manifeste.suivre():
        manifeste.noter(httpx.Response(200, content=b"x", request=requete))
        raise ValueError("illisible")
    with manifeste.suivre():
        assert manifeste.prendre() == []
    manifeste.noter(httpx.Response(200, content=b"x", request=requete))
    assert manifeste.prendre() == []


def test_omi_ne_garde_que_le_fichier(
    httpx_mock: HTTPXMock, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("ingestion.extract_omi.COMMUNES_ATTENDUES", 1)
    test_omi.demander(httpx_mock)
    httpx_mock.add_response(json=test_omi.suivi(2))
    contenu = test_omi.archive()
    httpx_mock.add_response(url="https://omi.test/api/rf/77", content=contenu)
    reglages = settings.model_copy(
        update={"omi_url": "https://omi.test/api", "omi_pause_seconds": 0.0}
    )
    with manifeste.suivre():
        telecharger_quotations(settings=reglages)
        [fichier] = manifeste.prendre()
    assert (fichier.url, fichier.sha256) == ("https://omi.test/api/rf", _sha(contenu))


def test_fonds_de_carte_et_relief(
    httpx_mock: HTTPXMock, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    for nom in ("construire_grilles", "lire_contours", "lire_terres"):
        monkeypatch.setattr(extract_geo, nom, lambda *a, **k: None)
    monkeypatch.setattr(extract_geo, "points_terrestres", lambda _: [(2.0, 48.0)])
    for url in (settings.contours_url, settings.terres_url, settings.pays_url):
        httpx_mock.add_response(url=url, content=url.encode(), is_reusable=True)
    httpx_mock.add_response(method="POST", json={"elevations": [35.0]})

    _etape(extract_geo.run_geo_ingestion, settings)
    _etape(extract_geo.run_geo_ingestion, settings)

    for jeu, url in (
        (extract_geo.CONTOURS_JEU, settings.contours_url),
        (extract_geo.TERRES_JEU, settings.terres_url),
        (extract_geo.PAYS_JEU, settings.pays_url),
    ):
        lu = _lire(settings, jeu)
        assert lu["statut"] == "disponible"
        # Deux téléchargements, un seul affiché : le dernier
        [fichier] = lu["fichiers"]
        assert fichier["sha256"] == _sha((settings.bronze_dir / fichier["parquet"]).read_bytes())
        assert fichier["url"] == url
    relief = _lire(settings, extract_geo.RELIEF_JEU)
    assert (relief["statut"], len(relief["fichiers"])) == ("partiel", 1)
    assert pq.read_metadata(settings.bronze_dir / relief["fichiers"][0]["parquet"]).num_rows == 1


def test_application_windows_lit_le_meme_manifeste(
    httpx_mock: HTTPXMock, settings: Settings, tmp_path: Path
) -> None:
    httpx_mock.add_response(content=IRVE)
    _etape(pipeline.run_bornes_ingestion, settings)
    exporter_base(settings.duckdb_path, tmp_path / "paquet.duckdb")
    lu = _lire(settings, "bornes_recharge")
    assert lu["fichiers"]
    assert _lire(settings, "bornes_recharge", tmp_path / "paquet.duckdb") == lu
