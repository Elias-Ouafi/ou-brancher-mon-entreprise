from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from ingestion import (
    eau,
    extract_diplomes_ue,
    extract_omi,
    extract_production,
    extract_sismique,
    extract_sitadel,
)
from ingestion import extract_enedis as enedis
from ingestion import extract_main_oeuvre as main_oeuvre
from ingestion import extract_voisins as voisins
from ingestion.config import Settings
from ingestion.datasets import BRONZE_SPECS
from ingestion.extract_dvf import telecharger_ventes_locaux
from ingestion.extract_edf_sei import lire_csv as lire_edf_sei
from ingestion.extract_fret import lire_ports, telecharger_aeroports
from ingestion.extract_friches import lire_friches, telecharger_friches
from ingestion.extract_gaspar import lire_export, lire_plans
from ingestion.extract_mobilite import lire_bornes
from ingestion.extract_odre import ExtractionError
from ingestion.extract_omi import lire_quotations, telecharger_quotations
from ingestion.extract_reseaux_chaleur import lire_reseaux
from ingestion.extract_sismique import telecharger_zonage
from ingestion.extract_tissu import lire_tissu, lire_zones_emploi
from ingestion.extract_zre import lire_zones, telecharger_zones
from ingestion.tests import echantillons as e

# Lus par le client ODRÉ (`test_extract_odre`), par Eurostat et Ember (`test_europe`,
# `test_prix_entreprise`) ou comptés depuis les fichiers Sirene (`test_survie`)
TESTES_AILLEURS = {
    "eco2mix-national-tr",
    "eco2mix-national-cons-def",
    "consommation-annuelle-par-iris",
    "equilibre-regional-mensuel-prod-conso-brute",
    "energies-et-puissances-regionales-liees-au-contraintes",
    "contraintes-region",
    "postes-electriques-rte",
    "eurostat-nrg-pc-205",
    "eurostat-nrg-pc-205-ue",
    "eurostat-bd-hgnace-r",
    "ember-intensite-carbone",
    "ouvertures-sirene-naf",
}


def _bornes(mesure: str) -> tuple[float, float]:
    if mesure.startswith(("longitude", "lon_")):
        return -180, 180
    if mesure.startswith(("latitude", "lat_")):
        return -90, 90
    if mesure.endswith("_pct"):
        return 0, 100
    return (0, 1) if mesure == "part_active" else (0, math.inf)


def _correspond(ligne: dict[str, Any], attendu: dict[str, Any]) -> bool:
    return all(
        ligne[cle] == (pytest.approx(v, abs=1e-6) if isinstance(v, int | float) else v)
        for cle, v in attendu.items()
    )


@pytest.mark.parametrize("source", e.SOURCES, ids=lambda s: s.nom)
def test_source_lue_sans_trou_ni_doublon(
    source: e.Source, httpx_mock: HTTPXMock, settings: Settings
) -> None:
    lignes = source.lire(httpx_mock, settings)
    spec = source.spec

    assert lignes
    cles = [tuple(ligne[nom] for nom in spec.key_names) for ligne in lignes]
    assert len(set(cles)) == len(cles)
    for ligne in lignes:
        for colonne in spec.keys:
            assert ligne[colonne.name] or colonne.vide_si_absent, colonne.name
        for colonne in spec.measures:
            if (valeur := ligne.get(colonne.name)) is not None:
                mini, maxi = _bornes(colonne.name)
                assert mini <= float(valeur) <= maxi, colonne.name

    assert len(lignes) == len(source.attendu)
    # L'ordre des lignes n'a pas de sens : chacune prend l'attendu qui lui correspond
    restants = list(source.attendu)
    for ligne in lignes:
        trouve = next((a for a in restants if _correspond(ligne, a)), None)
        assert trouve is not None, ligne
        restants.remove(trouve)


def test_chaque_jeu_du_bronze_a_son_echantillon() -> None:
    avec_echantillon = {source.spec.dataset_id for source in e.SOURCES}
    assert avec_echantillon.isdisjoint(TESTES_AILLEURS)
    assert {spec.dataset_id for spec in BRONZE_SPECS} == avec_echantillon | TESTES_AILLEURS


# Une colonne renommée ou un fichier vide arrête la source : sinon, ses chiffres passeraient pour
# des zéros
@pytest.mark.parametrize(
    ("lire", "contenu"),
    [
        pytest.param(lire, contenu, id=nom)
        for nom, lire, contenu in [
            ("edf-sei", lire_edf_sei, b"territoire;date\nCorse;2024\n"),
            ("enedis-entreprises", enedis.lire_page, b"annee,code_commune\n2025,69123\n"),
            ("enedis-secteurs", enedis.lire_page_secteurs, b"a,b\n1,2\n"),
            ("enedis-continuite", enedis.colonnes_annees, [{"key": "ndeg_departement"}]),
            ("risques", lire_export, e.zippe(**{"ddrm_risq_gaspar_2026-10-05.csv": "a;b\n"})),
            ("plans", lire_plans, e.zippe(**{"pprt_gaspar_2026-10-05.csv": "a;b\n"})),
            ("plans-absents", lire_plans, e.zippe(**{"ddrm_risq_gaspar_2026-10-05.csv": "a\n"})),
            (
                "zonage-sismique",
                extract_sismique.lire_page,
                {"features": [e.zone_sismique("1", "zone inconnue")]},
            ),
            (
                "zones-repartition-eaux",
                lire_zones,
                {"features": [e.zone_repartition(1, "Albien", "Nappe")]},
            ),
            ("restrictions-eau", eau.lire_zones, [{"niveauGravite": "inconnu"}]),
            ("chaleur", lire_reseaux, e.zippe(**{"reseaux_de_chaleur.geojson": "{}"})),
            ("ports", lire_ports, b'"LOCODE_PORT";"PORT";"STATUT";"ANNEE";"TONNAGE_TOT"\n'),
            ("bornes", lire_bornes, b"a,b\n1,2\n"),
            ("friches", lire_friches, b'"a";"b"\n1;2\n'),
            ("omi", partial(lire_quotations, semestre="2026-S1"), e.archive_omi("autre.csv")),
            ("diplomes", main_oeuvre.lire_diplomes, e.zippe(**{"DS_data.csv": '"GEO"\n'})),
            ("diplomes-vides", main_oeuvre.lire_diplomes, e._insee()),
            ("etudiants", main_oeuvre.lire_etudiants, b"com_code;rentree\n"),
            (
                "etudiants-vides",
                main_oeuvre.lire_etudiants,
                b"com_code;rentree;categorie_etablissement;etudiants\n",
            ),
            (
                "recrutements",
                main_oeuvre.lire_recrutements,
                e.classeur(BMO_2026_open_data=[["annee", "Dept"]]),
            ),
            (
                "recrutements-vides",
                main_oeuvre.lire_recrutements,
                e.classeur(
                    BMO_2026_open_data=[
                        [
                            "annee",
                            "Code métier BMO",
                            "Nom métier BMO",
                            "Dept",
                            "met",
                            "xmet",
                            "smet",
                        ]
                    ]
                ),
            ),
            (
                "salaries-sans-logistique",
                main_oeuvre.lire_salaries,
                b"code_commune;code_ape;effectifs_salaries_2019\n01001;2511Z;4\n",
            ),
            ("tissu", lire_tissu, e.zippe(**{"x_data.csv": '"GEO"\n'})),
            ("tissu-vide", lire_tissu, e.flores()),
            ("zones-emploi", lire_zones_emploi, e.zippe(**{"x.xlsx": b"pas un classeur"})),
            ("portugal", voisins.lire_diplomes_portugal, {"erreur": 1}),
            ("allemagne", voisins.lire_diplomes_allemagne, e.classeur(Autre=[[1]])),
            ("belgique", voisins.lire_diplomes_belgique, e.classeur(Autre=[[1]])),
            ("survie-uk", voisins.lire_survie_royaume_uni, e.classeur(Table=[[1]])),
            ("loyers-uk", voisins.lire_loyers_royaume_uni, e.zippe()),
        ]
    ],
)
def test_contenu_inattendu_refuse(lire: Callable, contenu: object) -> None:
    with pytest.raises(ExtractionError):
        lire(contenu)


@pytest.mark.parametrize(
    ("telecharger", "reponses"),
    [
        pytest.param(telecharger, reponses, id=nom)
        for nom, telecharger, reponses in [
            (
                "zones-repartition-eaux",
                telecharger_zones,
                [
                    b'<wfs:FeatureCollection numberMatched="3" />',
                    {"features": [e.zone_repartition(1, "Albien", "ZRESout")]},
                ],
            ),
            ("omi", telecharger_quotations, e.REPONSES_OMI),
            (
                "diplomes-ue",
                extract_diplomes_ue.telecharger_diplomes_ue,
                # Deux pages pour les Pays-Bas
                [
                    e.ESPAGNE,
                    e.ITALIE,
                    {"TemporalCoverage": "2024"},
                    {"value": e.PAYS_BAS[:4], "@odata.nextLink": "https://cbs.test/p2"},
                    {"value": e.PAYS_BAS[4:]},
                ],
            ),
            (
                "prix-suisse",
                partial(voisins.telecharger_voisin, "prix-suisse"),
                [e.tarifs_suisses(20), e.CHANGE],
            ),
            (
                "voisin-inattendu",
                partial(voisins.telecharger_voisin, "prix-suisse"),
                [{"a": 1}, {"a": 1}],
            ),
            (
                "postes-ssen",
                partial(voisins.telecharger_voisin, "postes-ssen"),
                [{"result": {"resources": []}}],
            ),
            ("registre", extract_production.telecharger_sites, [{"error": "quota"}]),
            ("aeroports", telecharger_aeroports, [{"resources": []}]),
            ("friches", telecharger_friches, [e.ENTETE_FRICHES.encode()]),
            ("permis", extract_sitadel.telecharger_permis, [e._texte(e.ENTETE_PERMIS)] * 2),
            (
                "surfaces",
                extract_sitadel.telecharger_surfaces,
                [b'"ANNEE";"COMM";"DESTINATION";"SDP_AUT";"SDP_COM"\n'],
            ),
        ]
    ],
)
def test_telechargement_incomplet_refuse(
    telecharger: Callable, reponses: list, httpx_mock: HTTPXMock, settings: Settings
) -> None:
    e.repondre(httpx_mock, *reponses)
    with pytest.raises(ExtractionError):
        telecharger(settings=settings.model_copy(update={"omi_pause_seconds": 0.0}))


# Un polygone servi deux fois (ordre instable) en cache un autre, alors que le compte y est
def test_page_servie_deux_fois_refusee(
    httpx_mock: HTTPXMock, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(extract_sismique, "TAILLE_PAGE", 2)
    un, deux, trois = (e.zone_sismique(gid, "2 - FAIBLE") for gid in "123")
    annonce = b'<wfs:FeatureCollection numberMatched="4" numberReturned="0"/>'
    e.repondre(httpx_mock, annonce, {"features": [un, deux]}, {"features": [deux, trois]})
    with pytest.raises(ExtractionError, match="3 sur 4"):
        telecharger_zonage(settings=settings)


# Le fichier des permis nomme des demandeurs : leurs colonnes ne sont jamais demandées
def test_demandeur_d_un_permis_jamais_demande(httpx_mock: HTTPXMock, settings: Settings) -> None:
    permis = e._texte(e.ENTETE_PERMIS, e.PERMIS_MIXTE)
    e.repondre(httpx_mock, permis, permis)
    extract_sitadel.telecharger_permis(settings=settings)
    for requete in httpx_mock.get_requests():
        assert "DEM" not in requete.url.params["columns"]


def test_millesime_annonce_mais_pas_encore_public_repli_sur_le_precedent(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    httpx_mock.add_response(status_code=400, json={"message": "pas disponible avant"})
    precedent = {"next_millesime_href": "https://sdes.test/catalogue?datafileMillesime=2026-11"}
    e.repondre(httpx_mock, precedent, e.SURFACES)

    assert len(extract_sitadel.telecharger_surfaces(settings=settings)) == 2
    assert httpx_mock.get_requests()[-1].url.params["millesime"] == "2026-11"


# Les classes préparatoires d'un lycée sont aussi inscrites à l'université
def test_etudiants_comptes_une_seule_fois(httpx_mock: HTTPXMock, settings: Settings) -> None:
    csv = b"com_code;rentree;categorie_etablissement;etudiants\n01053;2025;x;4\n"
    e.repondre(httpx_mock, csv)
    main_oeuvre.telecharger_etudiants(settings=settings)
    assert "sum(effectifhdccpge)" in httpx_mock.get_request().url.params["select"]


# Sans ce filtre, l'export dépasse le million de lignes, tous secteurs mêlés
def test_salaries_industrie_et_logistique_seulement(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    fiche = {"fields": [{"name": "code_ape"}, {"name": "effectifs_salaries_2024"}]}
    csv = b"code_commune;code_ape;effectifs_salaries_2024\n01001;2511Z;4\n01001;5210B;2\n"
    e.repondre(httpx_mock, fiche, csv)

    main_oeuvre.telecharger_salaries(settings=settings)

    demande = httpx_mock.get_requests()[-1].url.params
    assert demande["select"] == "code_commune,code_ape,effectifs_salaries_2024"
    assert 'startswith(secteur_na17,"C")' in demande["where"]
    assert 'startswith(code_ape,"52' in demande["where"]


def test_enedis_derniere_annee_page_par_page(httpx_mock: HTTPXMock, settings: Settings) -> None:
    def page(*lignes: str) -> bytes:
        return e._texte(e.ENTETE_ENTREPRISES, *lignes)

    httpx_mock.add_response(json={"aggs": [{"value": "2024"}, {"value": "2025"}]})
    suivante = "https://enedis.test/lines?format=csv&after=2"
    httpx_mock.add_response(
        content=page("2025,69123,1,1,9 Rue A,2,300,INDUSTRIE,24", "2025,69123,2,1,,1,50,X,47"),
        headers={"Link": f'<{suivante}>; rel="next"'},
    )
    httpx_mock.add_response(url=suivante, content=page("2025,69266,1,1,1 Rue B,4,1000,X,20"))

    lignes = enedis.telecharger_conso_entreprises(settings=settings)

    assert [(x["code_commune"], x["tri_des_adresses"]) for x in lignes] == [
        ("69123", "1"),
        ("69123", "2"),
        ("69266", "1"),
    ]
    assert "annee:2025" in httpx_mock.get_requests()[1].url.params["qs"]


def test_profils_des_douze_mois_avant_la_derniere_courbe(
    httpx_mock: HTTPXMock, settings: Settings
) -> None:
    page = e._texte(e.ENTETE_PROFILS, "2026-06-30T23:30:00+02:00,11,ENT3,S2: Industrie,3,100,98")
    e.repondre(httpx_mock, {"results": [{"horodate": "2026-06-30T23:30:00+02:00"}]}, page)

    assert len(enedis.telecharger_profils_charge(settings=settings)) == 1
    assert "2025-06-30 TO 2026-06-30" in httpx_mock.get_requests()[1].url.params["qs"]


def test_dvf_annee_non_publiee_sautee(httpx_mock: HTTPXMock, settings: Settings) -> None:
    httpx_mock.add_response(url=e.URL_DVF.format(annee=2026), status_code=404)
    for annee in (2025, 2024):
        contenu = e.ventes_dvf(f"{annee}-1,{annee}-02-01")
        httpx_mock.add_response(url=e.URL_DVF.format(annee=annee), content=contenu)

    ventes = telecharger_ventes_locaux(
        settings=settings.model_copy(update={"dvf_url": e.URL_DVF, "dvf_nb_annees": 2}),
        aujourd_hui=datetime(2026, 10, 28, tzinfo=UTC),
    )

    assert sorted(v["id_mutation"] for v in ventes) == ["2024-1", "2025-1"]


# L'administration prépare le fichier : il se demande, s'attend, puis se télécharge
def test_omi_fichier_attendu_puis_telecharge(
    httpx_mock: HTTPXMock, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(extract_omi, "COMMUNES_ATTENDUES", 1)
    demande, accuse, pret, fichier = e.REPONSES_OMI
    en_attente = [{"progrRich": 77, "statoDettRich": 0}]
    e.repondre(httpx_mock, demande, accuse, en_attente, {"result": pret}, fichier)

    lignes = telecharger_quotations(settings=settings.model_copy(update={"omi_pause_seconds": 0.0}))

    assert {ligne["semestre"] for ligne in lignes} == {"2026-S1"}
    corps = json.loads(httpx_mock.get_requests()[1].content)["request"]
    assert (corps["periodo"], corps["perimetriZona"]) == ("20261", False)
