from __future__ import annotations

import io
import zipfile
from dataclasses import replace
from pathlib import Path

import duckdb
import openpyxl
import pytest
from pytest_httpx import HTTPXMock

from ingestion.comparaison import lignes
from ingestion.config import Settings
from ingestion.diagnostic import diagnostic_en_dict, formater_diagnostic, lire_diagnostic
from ingestion.extract_tissu import TissuError, lire_tissu, lire_zones_emploi
from ingestion.pipeline import run_tissu_ingestion
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")
ENTETE = (
    '"GEO";"GEO_OBJECT";"FREQ";"ACTIVITY";"NUMBER_EMPL";"LEGAL_FORM_WITH_PUBLIC";'
    '"FLORES_MEASURE";"OBS_STATUS";"TIME_PERIOD";"OBS_VALUE"\n'
)


def _zip(nom: str, contenu: str | bytes) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        archive.writestr(nom, contenu)
    return tampon.getvalue()


def _flores(*valeurs: tuple[str, str, str, str, str, str]) -> bytes:
    corps = "".join(
        f'"{geo}";"{objet}";"A";"{secteur}";"{taille}";"1T9X7";"{mesure}";"A";"2024";{valeur}\n'
        for geo, objet, secteur, taille, mesure, valeur in valeurs
    )
    return _zip("DS_FLORES_A17_2024_data.csv", "\ufeff" + ENTETE + corps)


# Reproduit les deux défauts du classeur de l'Insee : couleur invalide et dimension « A1 »
def _classeur(entete: tuple[str, ...] = ("CODGEO", "LIBGEO", "ZE2020", "LIBZE2020")) -> bytes:
    classeur = openpyxl.Workbook()
    feuille = classeur.active
    feuille.title = "Composition_communale"
    feuille.append(["Zones d'emploi 2020"])
    feuille.append(["Code géographique communal"])
    feuille.append(list(entete))
    feuille.append(["01001", "L'Abergement-Clémenciat", "0051", "Alençon"])
    tampon = io.BytesIO()
    classeur.save(tampon)
    abime = io.BytesIO()
    with zipfile.ZipFile(tampon) as source, zipfile.ZipFile(abime, "w") as cible:
        for nom in source.namelist():
            contenu = source.read(nom)
            if nom == "xl/styles.xml":
                contenu = contenu.replace(b"<fonts", b'<fonts x="1"', 1).replace(
                    b"<color theme=", b'<color rgb="zz" theme='
                )
            if nom == "xl/worksheets/sheet1.xml":
                contenu = contenu.replace(b'ref="A1:D4"', b'ref="A1"')
            cible.writestr(nom, contenu)
    return _zip("ZE2020.xlsx", abime.getvalue())


def test_flores_garde_les_zones_utiles_toutes_tailles_confondues() -> None:
    lues = lire_tissu(
        _flores(
            ("59183", "COM", "JZ", "_T", "UNIT_LOC", "34.0"),
            ("59183", "COM", "JZ", "_T", "EMPL3112", "224.0"),
            ("F", "FRANCE", "_T", "_T", "UNIT_LOC", "9.0"),
            # Écartés : tranche d'effectif, autre maille, métropole seule, secteur vide
            ("59183", "COM", "JZ", "E10T19", "UNIT_LOC", "3.0"),
            ("59", "DEP", "JZ", "_T", "UNIT_LOC", "900.0"),
            ("FM", "FRANCE", "_T", "_T", "UNIT_LOC", "8.0"),
            ("59183", "COM", "C2", "_T", "UNIT_LOC", "0.0"),
        )
    )

    assert lues == [
        {
            "maille": "commune",
            "code_zone": "59183",
            "code_secteur": "JZ",
            "millesime": "2024",
            "nb_etablissements": 34.0,
            "nb_salaries": 224.0,
        },
        {
            "maille": "france",
            "code_zone": "F",
            "code_secteur": "_T",
            "millesime": "2024",
            "nb_etablissements": 9.0,
            "nb_salaries": 0.0,
        },
    ]


def test_secret_statistique_ne_garde_que_le_total() -> None:
    lues = lire_tissu(
        _flores(
            ("15031", "COM", "_T", "_T", "UNIT_LOC", "12.0"),
            ("15031", "COM", "GZ", "_T", "UNIT_LOC", "12.0"),
            ("15031", "COM", "C1", "_T", "UNIT_LOC", ""),
        )
    )

    assert [ligne["code_secteur"] for ligne in lues] == ["_T"]


def test_zones_emploi_lues_malgre_un_classeur_abime() -> None:
    assert lire_zones_emploi(_classeur()) == [
        {"code_commune": "01001", "code_zone_emploi": "0051", "libelle_zone_emploi": "Alençon"}
    ]


@pytest.mark.parametrize(
    ("lire", "contenu", "message"),
    [
        (lire_tissu, b"pas un zip", "archive illisible"),
        (lire_tissu, _zip("autre.csv", ""), "absent de l'archive"),
        (lire_tissu, _zip("x_data.csv", '"GEO"\n'), "colonnes absentes"),
        (lire_tissu, _flores(), "aucune zone"),
        (lire_zones_emploi, _zip("autre.csv", ""), "classeur absent"),
        (lire_zones_emploi, _zip("x.xlsx", b"pas un classeur"), "classeur illisible"),
        (lire_zones_emploi, _classeur(("CODGEO", "a", "b", "c")), "colonnes absentes"),
    ],
)
def test_fichier_inattendu_refuse(lire, contenu: bytes, message: str) -> None:
    with pytest.raises(TissuError, match=message):
        lire(contenu)


def test_chargement_des_deux_fichiers(httpx_mock: HTTPXMock, settings: Settings) -> None:
    reglages = settings.model_copy(
        update={"flores_url": "https://insee.test/f", "zones_emploi_url": "https://insee.test/z"}
    )
    httpx_mock.add_response(url="https://insee.test/z", content=_classeur())
    httpx_mock.add_response(
        url="https://insee.test/f",
        content=_flores(("01001", "COM", "_T", "_T", "UNIT_LOC", "4.0")),
    )
    run_tissu_ingestion(settings=reglages)

    with duckdb.connect(str(reglages.duckdb_path), read_only=True) as connection:
        assert connection.execute(
            "select code_zone_emploi, nb_etablissements from bronze.zones_emploi"
            " join bronze.tissu_economique on code_zone = code_commune"
        ).fetchall() == [("0051", 4.0)]


@avec_dbt
def test_tissu_de_la_commune_et_de_sa_zone_d_emploi(medallion_db: Path) -> None:
    diagnostic = lire_diagnostic(
        territoire("69381", "Lyon"), activite="data-center", database=medallion_db
    )
    texte = formater_diagnostic(diagnostic)

    assert (
        "Tissu économique : zone d'emploi Lyon, 400 établissements et 4 000 salariés fin 2024,"
        " dont 90 établissements et 1 000 salariés dans la commune ; premiers secteurs de la zone :"
        " commerce (40,0 %), information et communication (30,0 %), industrie agroalimentaire"
        " (20,0 %)"
    ) in texte
    assert (
        "Même secteur que le projet : information et communication, 60 établissements et"
        " 1 200 salariés dans la zone d'emploi, soit 30,0 % de ses salariés (5,0 % en France),"
        " dont 30 établissements et 400 salariés dans la commune"
    ) in texte
    assert diagnostic_en_dict(diagnostic)["tissu"]["zone"]["nb_salaries"] == 4_000
    tableau = {li.indicateur: li.valeurs for li in lignes([diagnostic, diagnostic])}
    assert tableau["Même secteur que le projet"][0].startswith("information et communication, 60")


# L'industrie somme cinq secteurs ; le raffinage, absent de la zone, compte dans la part française
@avec_dbt
@pytest.mark.parametrize(
    ("activite", "attendu"),
    [
        (
            "industrie",
            "20,0 % de ses salariés (10,0 % en France), dont aucun établissement dans",
        ),
        ("logistique", "soit 10,0 % de ses salariés (45,0 % en France)"),
        ("irve", "aucun des 17 secteurs de l'Insee n'isole cette activité"),
    ],
)
def test_meme_secteur_selon_l_activite(medallion_db: Path, activite: str, attendu: str) -> None:
    diagnostic = lire_diagnostic(territoire("69123"), activite=activite, database=medallion_db)

    assert attendu in formater_diagnostic(diagnostic)


@avec_dbt
def test_commune_sans_detail_ou_sans_etablissement(medallion_db: Path) -> None:
    secret = lire_diagnostic(territoire("69290"), activite="data-center", database=medallion_db)
    assert secret.tissu is not None and secret.tissu.commune is not None
    assert secret.tissu.commune.secteurs == []
    assert "(5,0 % en France)\n" in formater_diagnostic(secret)

    vide = lire_diagnostic(territoire("69299"), database=medallion_db)
    assert "aucun établissement employeur dans la commune" in formater_diagnostic(vide)


@avec_dbt
def test_tissu_non_disponible_est_dit(medallion_db: Path) -> None:
    diagnostic = lire_diagnostic(territoire("01001"), database=medallion_db)

    assert "Tissu économique : non disponible pour cette commune" in formater_diagnostic(diagnostic)
    sans_source = replace(diagnostic, chargements={})
    assert "Tissu économique :" not in formater_diagnostic(sans_source)
