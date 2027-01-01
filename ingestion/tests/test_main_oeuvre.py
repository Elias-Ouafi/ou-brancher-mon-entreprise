from __future__ import annotations

import io
import re
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from pytest_httpx import HTTPXMock

from ingestion.cli import main
from ingestion.comparaison import lignes
from ingestion.config import Settings
from ingestion.diagnostic import (
    completer_main_oeuvre,
    diagnostic_en_dict,
    formater_diagnostic,
    lire_diagnostic,
)
from ingestion.diagnostic.formats import nombre_fr
from ingestion.diagnostic.verdict import _critere_competences, phrase_verdict
from ingestion.extract_main_oeuvre import (
    lire_diplomes,
    lire_etudiants,
    lire_population,
    lire_recrutements,
    lire_salaries,
    telecharger_diplomes,
    telecharger_etudiants,
    telecharger_salaries,
)
from ingestion.main_oeuvre import (
    VIVIER_ATOUT,
    VIVIER_FAIBLE,
    MainOeuvre,
    MainOeuvreError,
    lire_isochrone,
    lire_zone_trajet,
)
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from reporting import carte

ISOCHRONE_URL = "https://isochrone.test/isochrone"
DIPLOMES_URL = "https://insee.test/diplomes.zip"
avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")
LYON = territoire("69123", "Lyon", latitude=45.76, longitude=4.83)
# Contient les centres de Lyon et de Colombier-Saugnieu, pas L'Abergement-Clémenciat ni Ajaccio
AUTOUR_DE_LYON = [[4.7, 45.6], [5.2, 45.6], [5.2, 45.9], [4.7, 45.9], [4.7, 45.6]]


def _archive(lignes_csv: list[str]) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        entete = '"GEO";"GEO_OBJECT";"AGE";"SEX";"EDUC";"RP_MEASURE";"FREQ";"OBS_STATUS";'
        entete += '"TIME_PERIOD";"OBS_VALUE"\n'
        archive.writestr("DS_data.csv", "﻿" + entete + "".join(lignes_csv))
        archive.writestr("DS_metadata.csv", "")
    return tampon.getvalue()


def _ligne(geo: str, objet: str, sexe: str, educ: str, annee: int, valeur: str) -> str:
    return f'"{geo}";"{objet}";"Y_GE15";"{sexe}";"{educ}";"POP";"A";"A";{annee};{valeur}\n'


def test_diplomes_communes_entieres_tous_sexes_au_dernier_millesime() -> None:
    contenu = _archive(
        [
            _ligne("91161", "COM", "_T", "500T702_RP", 2023, "5225.9"),
            _ligne("91161", "COM", "_T", "300_RP", 2023, "2816.6"),
            _ligne("91161", "COM", "_T", "350T351_RP", 2023, ""),
            _ligne("91161", "COM", "_T", "_T", 2023, "14306.8"),
            # Écartés : autre sexe, autre maille, diplôme non retenu, millésime ancien
            _ligne("91161", "COM", "F", "500T702_RP", 2023, "3000"),
            _ligne("75101", "ARM", "_T", "500T702_RP", 2023, "9000"),
            _ligne("91161", "COM", "_T", "001T100_RP", 2023, "2545"),
            _ligne("91161", "COM", "_T", "500T702_RP", 2017, "4000"),
            _ligne("01001", "COM", "_T", "500T702_RP", 2017, "70"),
        ]
    )

    assert lire_diplomes(contenu) == [
        {
            "code_commune": "91161",
            "millesime": "2023",
            "nb_cap_bep": 2816.6,
            # Valeur vide : comptée dans une autre catégorie
            "nb_bac": 0.0,
            "nb_superieur": 5225.9,
            "nb_15_ans_plus": 14306.8,
        }
    ]


def test_population_garde_tous_les_millesimes() -> None:
    contenu = _archive(
        [
            _ligne("91161", "COM", "_T", "_T", 2017, "14000"),
            _ligne("91161", "COM", "_T", "_T", 2023, "14306.8"),
            _ligne("91161", "COM", "F", "_T", 2017, "7000"),
            # Effectif total absent : pas de population inventée
            _ligne("01001", "COM", "_T", "500T702_RP", 2017, "70"),
        ]
    )

    assert lire_population(contenu) == [
        {"code_commune": "91161", "millesime": "2017", "nb_15_ans_plus": 14_000.0},
        {"code_commune": "91161", "millesime": "2023", "nb_15_ans_plus": 14_306.8},
    ]


def test_archive_illisible_ou_incomplete_refusee(httpx_mock: HTTPXMock, settings: Settings) -> None:
    with pytest.raises(MainOeuvreError, match="archive illisible"):
        lire_diplomes(b"pas un zip")
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        archive.writestr("autre.csv", "")
    with pytest.raises(MainOeuvreError, match="absent de l'archive"):
        lire_diplomes(tampon.getvalue())
    with zipfile.ZipFile(tampon := io.BytesIO(), "w") as archive:
        archive.writestr("DS_data.csv", '"GEO";"EDUC"\n')
    with pytest.raises(MainOeuvreError, match="colonnes absentes"):
        lire_diplomes(tampon.getvalue())
    httpx_mock.add_response(url=DIPLOMES_URL, content=_archive([]))
    with pytest.raises(MainOeuvreError, match="aucune commune"):
        telecharger_diplomes(settings=settings.model_copy(update={"diplomes_url": DIPLOMES_URL}))


def _classeur(lignes_bmo: list[tuple]) -> bytes:
    classeur = openpyxl.Workbook()
    classeur.active.title = "Description_des_variables"
    feuille = classeur.create_sheet("BMO_2026_open_data")
    feuille.append(["annee", "Code métier BMO", "Nom métier BMO", "Dept", "met", "xmet", "smet"])
    for ligne in lignes_bmo:
        feuille.append(list(ligne))
    tampon = io.BytesIO()
    classeur.save(tampon)
    return tampon.getvalue()


def test_recrutements_sommes_par_departement_sans_les_bassins_secrets() -> None:
    contenu = _classeur(
        [
            (2026, "G1X74", "Froid", "91", "100", "90", "0"),
            (2026, "G1X74", "Froid", "91", "53", "58", "*"),
            (2026, "G1X74", "Froid", "91", "*", "*", "*"),
            (2026, "G1X74", "Froid", 1, "4", "1", "0"),
        ]
    )

    lignes_lues = sorted(lire_recrutements(contenu), key=lambda r: r["code_departement"])
    assert [
        (r["code_departement"], r["projets"], r["nb_bassins_secrets"]) for r in lignes_lues
    ] == [
        ("01", 4.0, 0.0),
        ("91", 153.0, 1.0),
    ]
    assert lignes_lues[1] | {"libelle_metier": None} == {
        "code_departement": "91",
        "code_metier": "G1X74",
        "libelle_metier": None,
        "annee": "2026",
        "projets": 153.0,
        "projets_difficiles": 148.0,
        "nb_bassins": 3.0,
        "nb_bassins_secrets": 1.0,
    }


def test_classeur_illisible_ou_sans_donnees_refuse() -> None:
    with pytest.raises(MainOeuvreError, match="illisible"):
        lire_recrutements(b"pas un classeur")
    classeur = openpyxl.Workbook()
    tampon = io.BytesIO()
    classeur.save(tampon)
    with pytest.raises(MainOeuvreError, match="feuille"):
        lire_recrutements(tampon.getvalue())
    with pytest.raises(MainOeuvreError, match="aucun projet"):
        lire_recrutements(_classeur([]))


def test_etudiants_de_la_derniere_rentree_par_famille_et_commune_entiere(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    url = "https://etudiants.test/csv"
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(url)),
        content=(
            "\ufeffcom_code;rentree;categorie_etablissement;etudiants\n"
            "69381;2025;Universités;100\n"
            "69387;2025;Écoles d'ingénieurs;40\n"
            "69387;2025;Lycées;\n"
            "69387;2024;Universités;999\n"
            "13201;2025;Lycées;7\n"
            "75105;2025;Écoles normales supérieures;5\n"
            # Campus à l'étranger et commune inconnue
            "99216;2025;Universités;2100\n"
            ";2025;Lycées;3\n"
        ).encode(),
    )

    lignes_lues = telecharger_etudiants(settings=settings.model_copy(update={"etudiants_url": url}))

    assert lignes_lues == [
        {"code_commune": code, "rentree": "2025", "universites": u, "ecoles": e, "lycees": ly}
        for code, u, e, ly in [
            ("69123", 100.0, 40.0, 0.0),
            ("13055", 0.0, 0.0, 7.0),
            ("75056", 5.0, 0.0, 0.0),
        ]
    ]
    assert "sum(effectifhdccpge)" in httpx_mock.get_request().url.params["select"]


def test_etudiants_sans_colonne_ou_sans_commune_refuses() -> None:
    with pytest.raises(MainOeuvreError, match="colonnes absentes"):
        lire_etudiants(b"com_code;rentree\n")
    with pytest.raises(MainOeuvreError, match="aucune commune"):
        lire_etudiants(b"com_code;rentree;categorie_etablissement;etudiants\n")


def test_salaries_par_commune_annee_et_secteur(httpx_mock: HTTPXMock, settings: Settings) -> None:
    url = "https://urssaf.test/salaries"
    colonnes = ["code_commune", "effectifs_salaries_2018", "effectifs_salaries_2019"]
    httpx_mock.add_response(url=url, json={"fields": [{"name": c} for c in colonnes]})
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(f"{url}/exports/csv")),
        content=(
            "\ufeffcode_commune;code_ape;effectifs_salaries_2018;effectifs_salaries_2019\n"
            "69381;2511Z;10;12\n"
            "69387;1071C;;3\n"
            "69387;5210B;;40\n"
            # Transport de voyageurs : ni industrie ni logistique
            "69387;4939A;500;500\n"
            "01001;3320A;0;\n"
        ).encode(),
    )

    lignes_lues = telecharger_salaries(settings=settings.model_copy(update={"salaries_url": url}))

    assert lignes_lues == [
        {
            "code_commune": "69123",
            "annee": annee,
            "salaries_industrie": industrie,
            "salaries_logistique": logistique,
        }
        for annee, industrie, logistique in [("2018", 10.0, 0.0), ("2019", 15.0, 40.0)]
    ]
    demande = httpx_mock.get_requests()[-1].url.params
    assert demande["select"].endswith("effectifs_salaries_2018,effectifs_salaries_2019")
    assert 'startswith(code_ape,"5210")' in demande["where"]


def test_salaries_sans_annee_ou_sans_logistique_refuses() -> None:
    with pytest.raises(MainOeuvreError, match="colonnes absentes"):
        lire_salaries(b"code_commune;code_ape\n")
    with pytest.raises(MainOeuvreError, match="salaries_logistique"):
        lire_salaries(b"code_commune;code_ape;effectifs_salaries_2019\n01001;2511Z;4\n")


def test_isochrone_lue_en_polygones_a_deux_coordonnees() -> None:
    polygone = {"geometry": {"type": "Polygon", "coordinates": [[[1, 2, 30], [3, 4, 30]]]}}
    multi = {"geometry": {"type": "MultiPolygon", "coordinates": [[[[1, 2], [3, 4]]]]}}

    assert lire_isochrone(polygone) == [[[[1, 2], [3, 4]]]]
    assert lire_isochrone(multi) == [[[[1, 2], [3, 4]]]]
    for invalide in (
        [],
        {"geometry": {"type": "Point"}},
        {"geometry": {"type": "Polygon", "coordinates": []}},
    ):
        with pytest.raises(MainOeuvreError):
            lire_isochrone(invalide)


def test_isochrone_demandee_en_voiture_a_l_arrivee_sur_45_minutes(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    reglages = settings.model_copy(update={"isochrone_url": ISOCHRONE_URL})
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(ISOCHRONE_URL)),
        json={"geometry": {"type": "Polygon", "coordinates": [AUTOUR_DE_LYON]}},
    )

    assert lire_zone_trajet(latitude=45.76, longitude=4.83, settings=reglages) == [[AUTOUR_DE_LYON]]
    parametres = httpx_mock.get_request().url.params
    assert (parametres["point"], parametres["costValue"]) == ("4.83,45.76", "2700")
    assert (parametres["profile"], parametres["direction"]) == ("car", "arrival")


@pytest.fixture
def reglages(medallion_db: Path, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        duckdb_path=medallion_db,
        bronze_dir=tmp_path / "bronze",
        isochrone_url=ISOCHRONE_URL,
        retry_wait_seconds=0.0,
    )


@pytest.mark.parametrize(
    ("diplomes", "niveau"),
    [
        (VIVIER_FAIBLE - 1, "point faible"),
        (VIVIER_FAIBLE, "dans la moyenne"),
        (VIVIER_ATOUT - 1, "dans la moyenne"),
        (VIVIER_ATOUT, "atout"),
    ],
)
def test_niveau_du_vivier_hors_conclusion(diplomes: int, niveau: str) -> None:
    d = SimpleNamespace(
        main_oeuvre=MainOeuvre(45, 2, diplomes, 0, 2e6, "2023"),
        postes=None,
        territoire=SimpleNamespace(est_precis=True),
    )
    critere = _critere_competences(d)
    assert critere.valeur.endswith(f" min, {niveau}")
    assert "moins de 130 000" in critere.detail and "plus de 760 000" in critere.detail
    assert phrase_verdict([critere]).startswith("Poursuivre l'étude")


# Une grande tuile « Compétences » doit dire la même chose que le verdict
def test_la_carte_reprend_les_reperes_du_vivier() -> None:
    page = (Path(carte.__file__).parent / "carte.html").read_text(encoding="utf-8")
    assert f"competences: [{VIVIER_FAIBLE}, {VIVIER_ATOUT}]" in page
    assert f"{nombre_fr(VIVIER_FAIBLE)} et {nombre_fr(VIVIER_ATOUT)}" in page


@avec_dbt
def test_diplomes_sommes_dans_l_isochrone_et_recrutements_du_departement(
    httpx_mock: HTTPXMock, reglages: Settings
) -> None:
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(ISOCHRONE_URL)),
        json={"geometry": {"type": "Polygon", "coordinates": [AUTOUR_DE_LYON]}},
    )
    diagnostic = completer_main_oeuvre(lire_diagnostic(LYON, settings=reglages), settings=reglages)

    m = diagnostic.main_oeuvre
    assert (m.nb_communes, m.nb_superieur, m.nb_cap_bep_bac) == (2, 250_700.0, 101_100.0)
    texte = formater_diagnostic(diagnostic)
    assert (
        "Main-d'œuvre : 250 700 diplômés du supérieur et 101 100 titulaires d'un CAP-BEP ou d'un"
        " bac, parmi 452 500 habitants de 15 ans ou plus (2 communes à moins de 45 min en"
        " voiture, recensement 2023)" in texte
    )
    # Le métier hors seed (A0X40) n'est pas compté
    assert "400 projets de recrutement en 2026" in texte
    assert "dont 75,0 % jugés difficiles" in texte
    assert "1 des 4 croisements bassin-métier sont sous secret statistique" in texte
    sortie = diagnostic_en_dict(diagnostic)
    assert sortie["main_oeuvre"]["nb_communes"] == 2
    # Le contour sert à la carte, pas à la sortie JSON
    assert diagnostic.zone_trajet == [[AUTOUR_DE_LYON]] and "zone_trajet" not in sortie
    tableau = {ligne.indicateur: ligne.valeurs for ligne in lignes([diagnostic, diagnostic])}
    assert tableau["Main-d'œuvre à 45 min"][0] == (
        "dans la moyenne : 250 700 du supérieur, 101 100 CAP-BEP ou bac"
    )
    assert tableau["Recrutements techniques (BMO)"][0] == "400 projets, 75,0 % difficiles"


@avec_dbt
def test_diplomes_rapportes_aux_postes_du_projet(httpx_mock: HTTPXMock, reglages: Settings) -> None:
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(ISOCHRONE_URL)),
        json={"geometry": {"type": "Polygon", "coordinates": [AUTOUR_DE_LYON]}},
    )
    lu = lire_diagnostic(LYON, postes=20_000, settings=reglages)
    diagnostic = completer_main_oeuvre(lu, settings=reglages)

    attendu = "13 du supérieur, 5,1 CAP-BEP ou bac, pour 20 000 postes"
    assert f"Diplômés par poste à pourvoir : {attendu}" in formater_diagnostic(diagnostic)
    tableau = {ligne.indicateur: ligne.valeurs for ligne in lignes([diagnostic, lu])}
    assert tableau["Diplômés par poste"][0] == attendu
    # Zone à 45 min non consultée : le dire plutôt que taire l'option
    assert tableau["Diplômés par poste"][1].startswith("non disponible")
    ratio = diagnostic_en_dict(diagnostic)["diplomes_par_poste"]
    assert ratio == {"superieur": 12.535, "cap_bep_bac": 5.055}


@avec_dbt
def test_sans_postes_aucun_ratio(reglages: Settings) -> None:
    diagnostic = lire_diagnostic(LYON, settings=reglages)

    assert "par poste" not in formater_diagnostic(diagnostic)
    assert "Diplômés par poste" not in [li.indicateur for li in lignes([diagnostic, diagnostic])]


@avec_dbt
def test_aucune_commune_recensee_dans_l_isochrone_est_dite_non_disponible(
    httpx_mock: HTTPXMock, reglages: Settings
) -> None:
    httpx_mock.add_response(
        url=re.compile("^" + re.escape(ISOCHRONE_URL)),
        json={"geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}},
    )
    diagnostic = completer_main_oeuvre(lire_diagnostic(LYON, settings=reglages), settings=reglages)

    assert "Main-d'œuvre : non disponible : aucune commune recensée" in formater_diagnostic(
        diagnostic
    )
    main_oeuvre = next(
        x for x in lignes([diagnostic, diagnostic]) if x.indicateur == "Main-d'œuvre à 45 min"
    )
    assert main_oeuvre.valeurs[0] == "non disponible"
    assert replace(diagnostic, postes=80).diplomes_par_poste is None


@avec_dbt
def test_sans_diplomes_charges_l_isochrone_n_est_pas_demandee(reglages: Settings) -> None:
    diagnostic = lire_diagnostic(LYON, settings=reglages)
    sans = replace(diagnostic, chargements={})

    assert completer_main_oeuvre(sans, settings=reglages) is sans


@pytest.mark.parametrize("postes", ["0", "-5", "2,5", "beaucoup"])
def test_postes_invalides_refuses(postes: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["diagnose", "--adresse", "Lyon", f"--postes={postes}"])
    assert "postes" in capsys.readouterr().err
