from __future__ import annotations

import json
import math
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pytest_httpx import HTTPXMock

from ingestion import cli, manifeste
from ingestion.acces_routier import Acces
from ingestion.config import Settings
from ingestion.diagnostic import Friche
from ingestion.extract_geo import (
    CONTOURS_JEU,
    PAYS_JEU,
    RELIEF_JEU,
    TERRES_JEU,
    AltimetrieClient,
    completer_altitudes,
    lire_altitudes,
)
from ingestion.geocode import AdresseIntrouvableError
from ingestion.georisques import Installation
from ingestion.hexagones import (
    PAYS_ETUDIES,
    RAYON_SCENE,
    construire_grilles,
    construire_monde,
    lire_contours,
    lire_pays,
    lire_terres,
    points_terrestres,
)
from ingestion.main_oeuvre import MainOeuvre
from ingestion.manifeste import Fichier
from ingestion.tests.test_diagnostic import territoire as _territoire
from ingestion.zones_activite import ZoneActivite
from reporting import carte, contrat_carte


def territoire():
    return _territoire("69381", "Lyon", latitude=45.5, longitude=5.5)


ELEVATION_URL = "https://alti.test/1.0/calcul/alti/rest/elevation.json"


def _carre(lon: float, lat: float, cote: float) -> list[list[list[float]]]:
    sommets = [(lon, lat), (lon + cote, lat), (lon + cote, lat + cote), (lon, lat + cote)]
    return [[list(p) for p in [*sommets, sommets[0]]]]


def _feature(code: str, nom: str, region: str, anneaux: list) -> dict:
    return {
        "type": "Feature",
        "properties": {"code": code, "nom": nom, "region": region},
        "geometry": {"type": "Polygon", "coordinates": anneaux},
    }


# Deux départements voisins d'un degré, un département minuscule, une île d'outre-mer
CONTOURS = {
    "type": "FeatureCollection",
    "features": [
        _feature("01", "Ain", "84", _carre(4.0, 45.0, 1.0)),
        _feature("69", "Rhône", "84", _carre(5.0, 45.0, 1.0)),
        _feature("75", "Paris", "11", _carre(5.48, 45.48, 0.04)),
        _feature("971", "Guadeloupe", "01", _carre(-61.6, 16.0, 0.4)),
        _feature("977", "Saint-Barthélemy", "", _carre(-62.9, 17.9, 0.05)),
    ],
}
# Terre voisine à l'est des deux départements
TERRES = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {},
            "geometry": {"type": "Polygon", "coordinates": _carre(6.0, 44.5, 2.0)},
        }
    ],
}


@pytest.fixture
def contours(tmp_path: Path) -> Path:
    path = tmp_path / "departements.geojson"
    path.write_text(json.dumps(CONTOURS), encoding="utf-8")
    return path


@pytest.fixture
def terres(tmp_path: Path) -> Path:
    path = tmp_path / "terres.geojson"
    path.write_text(json.dumps(TERRES), encoding="utf-8")
    return path


@pytest.fixture
def grilles(contours: Path, terres: Path) -> list:
    return construire_grilles(lire_contours(contours), terres=lire_terres(terres), rayon_km=10)


def test_chaque_departement_a_au_moins_une_case(grilles: list) -> None:
    metropole, guadeloupe = grilles
    codes = {case.departement for case in metropole.cases if case.departement}
    assert codes == {"01", "69", "75"}
    assert {case.departement for case in guadeloupe.cases if case.departement} == {"971"}


def test_collectivites_hors_carte_et_une_carte_par_territoire(grilles: list) -> None:
    metropole, guadeloupe = grilles
    assert [g.code for g in grilles] == [None, "971"]
    largeur = math.sqrt(3) * RAYON_SCENE
    # À sa place sur le monde : la Guadeloupe à l'ouest et au sud de la métropole
    assert guadeloupe.scene_x0 + guadeloupe.colonnes * largeur < metropole.scene_x0
    assert guadeloupe.scene_z0 > metropole.scene_z0


def _pays(code: str, nom: str, anneaux: list) -> dict:
    return {
        "type": "Feature",
        "properties": {"ADM0_A3": code, "NAME_FR": nom, "NAME": nom},
        "geometry": {"type": "Polygon", "coordinates": anneaux},
    }


@pytest.fixture
def pays(tmp_path: Path) -> Path:
    path = tmp_path / "pays.geojson"
    features = [
        _pays("FRA", "France", _carre(4.0, 45.0, 1.0)),
        _pays("BRA", "Brésil", _carre(-60.0, -20.0, 15.0)),
        _pays("ESP", "Espagne", _carre(-6.0, 38.0, 5.0)),
        _pays("CHE", "Suisse", _carre(6.0, 45.0, 1.5)),
        _pays("SGP", "Singapour", _carre(103.8, 1.2, 0.2)),
        _pays("ATA", "Antarctique", _carre(-60.0, -80.0, 20.0)),
    ]
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}), "utf-8")
    return path


def test_monde_en_tuiles_ternes_sauf_pays_etudies(pays: Path, grilles: list) -> None:
    monde = construire_monde(lire_pays(pays), grilles)
    codes = {t.pays for t in monde.tuiles}
    # Pas d'Antarctique ; un micro-État garde sa tuile ; la France est couverte par sa grille fine
    assert codes >= {"BRA", "SGP", "ESP"} and not codes & {"ATA", "FRA"}
    assert monde.rayon_scene > RAYON_SCENE
    donnees = carte._monde_en_donnees(monde)
    assert "FRA" in PAYS_ETUDIES
    assert {p["n"]: p["e"] for p in donnees["pays"]} == {
        "Brésil": 0,
        "Espagne": 0,
        "France": 3,
        "Singapour": 0,
        "Suisse": 0,
    }
    bresil = next(i for i, p in enumerate(donnees["pays"]) if p["n"] == "Brésil")
    assert all(t[0] < grilles[0].scene_x0 for t in donnees["cases"] if t[2] == bresil)


# Recouvert par la grille de la métropole, un pays n'a pas de tuile : ses cases portent son rang
def test_pays_voisins_et_leurs_chiffres(
    settings_carte: Settings, pays: Path, grilles: list
) -> None:
    gold = carte.lire_donnees_gold(settings_carte.duckdb_path)
    monde = construire_monde(lire_pays(pays), grilles)
    donnees = carte.construire_donnees(grilles, {}, gold, monde=monde)
    fiches = {p["n"]: p for p in donnees["monde"]["pays"]}
    rangs = {c[3] for c in donnees["cases"] if len(c) == 4}
    assert [p["n"] for p in donnees["monde"]["pays"]].index("Suisse") in rangs
    assert fiches["Brésil"] == {"n": "Brésil", "e": 0}
    espagne = fiches["Espagne"]
    assert espagne["e"] == 2
    assert len(espagne["locaux"]) == 4
    assert all(m["k"] and m["v"] and m["d"] for m in espagne["locaux"])
    # Une puissance que personne ne publie reste non disponible
    assert espagne["locaux"][3]["v"] == "n.d."


# Un warehouse antérieur aux pays voisins donne une carte où ils n'ont que leur nom
def test_chiffres_pays_absents() -> None:
    assert carte._chiffres_pays({}) == {}


def test_mesures_d_un_pays() -> None:
    electricite = {
        "pays": "PL", "iso3": "POL", "co2": 600.0, "annee_carbone": 2025,
        "prix_bas": 0.1, "prix_haut": 0.3,
    }  # fmt: skip
    pologne = carte._chiffres_pays({"monde_pays": [electricite]})["POL"]
    assert pologne == {"co2": 600.0, "an": 2025, "prix": [0.1, 0.3], "locaux": []}
    survie = {
        "nb": 1, "creation": 2021, "constat": 2024, "bas": 0.7, "haut": 0.7,
        "region_bas": "Luxembourg", "region_haut": "Luxembourg",
    }  # fmt: skip
    seule = carte._survie_pays(survie, None)
    assert seule["v"] == "70 %" and "ne départage aucune adresse" in seule["d"]
    arrets = carte._survie_pays(None, {"nb": 3, "periode": "2025", "bas": 0.084, "haut": 0.091})
    assert arrets["k"] == "Arrêts sur un an" and "Ne se compare pas" in arrets["d"]
    assert carte._survie_pays(None, None)["v"] == "n.d."
    vide = {"italie": {}, "loyers": {}, "reperes": {}}
    assert carte._locaux_pays("PT", vide)["v"] == "n.d."
    italie = {"IT": {"valeur": 950.0, "periode": "2026-S1", "nb": 5391}}
    assert carte._locaux_pays("IT", vide | {"italie": italie})["v"] == "950 €/m²"
    loyers = {"UK": {"nb": 354, "debut": 2021, "fin": 2021}}
    assert "estimée en 2021" in carte._locaux_pays("UK", vide | {"loyers": loyers})["d"]
    postes = carte._puissance_pays({"nb": 397, "gestionnaires": "E-REDES"})
    assert postes["v"] == "397 postes"


def test_encarts_voisins_sans_chevauchement(tmp_path: Path) -> None:
    path = tmp_path / "antilles.geojson"
    antilles = {
        "type": "FeatureCollection",
        "features": [
            _feature("01", "Ain", "84", _carre(4.0, 45.0, 1.0)),
            _feature("971", "Guadeloupe", "01", _carre(-61.6, 16.0, 0.4)),
            _feature("972", "Martinique", "02", _carre(-61.2, 14.4, 0.4)),
        ],
    }
    path.write_text(json.dumps(antilles), encoding="utf-8")
    _, guadeloupe, martinique = construire_grilles(lire_contours(path), rayon_km=10)
    hauteur = 1.5 * RAYON_SCENE
    assert martinique.scene_z0 >= guadeloupe.scene_z0 + guadeloupe.lignes * hauteur


def test_un_encart_compte_environ_70_cases(grilles: list) -> None:
    terrestres = [case for case in grilles[1].cases if case.departement]
    assert 40 <= len(terrestres) <= 110
    assert grilles[1].rayon_km < grilles[0].rayon_km


def test_terre_voisine_en_brouillard_et_mer_ailleurs(grilles: list) -> None:
    metropole = grilles[0]
    hors_france = [case for case in metropole.cases if not case.departement]
    assert {case.etranger for case in hors_france if case.lon > 6.2} == {True}
    assert {case.etranger for case in hors_france if case.lon < 3.8} == {False}


def test_echantillons_terrestres_dedoublonnes(grilles: list) -> None:
    points = points_terrestres(grilles)
    assert len(points) == len(set(points))
    assert all(4.0 <= lon <= 6.0 or lon < -60 for lon, _ in points)


@pytest.fixture
def settings_alti(settings: Settings) -> Settings:
    return settings.model_copy(update={"altimetrie_base_url": "https://alti.test"})


def test_altitudes_mises_en_cache_puis_relues(
    httpx_mock: HTTPXMock, settings_alti: Settings
) -> None:
    # En mer, et au ras du rivage où le service interpole avec sa valeur « hors couverture »
    httpx_mock.add_response(
        method="POST", url=ELEVATION_URL, json={"elevations": [-99999, -13406.3, 812.4]}
    )
    points = [(5.123456, 45.5), (4.0, 45.1), (4.5, 45.1)]

    altitudes = completer_altitudes(points, settings=settings_alti)
    assert altitudes == {(5.12346, 45.5): 812.4, (4.0, 45.1): None, (4.5, 45.1): None}
    corps = json.loads(httpx_mock.get_requests()[0].content)
    assert corps["zonly"] == "true" and corps["lon"] == "4.00000|4.50000|5.12346"

    # Deuxième passage : tout est en bronze, aucune requête
    assert completer_altitudes(points, settings=settings_alti) == altitudes
    assert len(httpx_mock.get_requests()) == 1
    fichiers = list((settings_alti.bronze_dir / RELIEF_JEU).glob("ingest_date=*/*.parquet"))
    assert len(fichiers) == 1 and pq.read_table(fichiers[0]).num_rows == 3

    # Un bronze écrit avant ce tri garde la valeur interpolée : elle est écartée à la lecture
    table = pq.read_table(fichiers[0])
    brutes = pa.array([-99999.0, -13406.3, 812.4])
    rang = table.schema.get_field_index("altitude_m")
    pq.write_table(table.set_column(rang, "altitude_m", brutes), fichiers[0])
    assert lire_altitudes(settings_alti) == altitudes


def test_altitudes_par_lots_de_5000(httpx_mock: HTTPXMock, settings_alti: Settings) -> None:
    httpx_mock.add_response(method="POST", json={"elevations": [1.0] * 5000})
    httpx_mock.add_response(method="POST", json={"elevations": [2.0]})
    points = [(i / 1000, 45.0) for i in range(5001)]
    with AltimetrieClient(settings_alti) as client:
        altitudes = client.altitudes(points)
    assert len(altitudes) == 5001 and altitudes[-1] == 2.0 and client.calls == 2


@pytest.fixture
def settings_carte(
    settings_alti: Settings, medallion_db: Path, contours: Path, terres: Path
) -> Settings:
    for jeu, source in ((CONTOURS_JEU, contours), (TERRES_JEU, terres)):
        cible = settings_alti.bronze_dir / jeu / "ingest_date=2026-10-18" / f"{jeu}.geojson"
        cible.parent.mkdir(parents=True)
        cible.write_bytes(source.read_bytes())
    return settings_alti.model_copy(
        update={"duckdb_path": medallion_db, "reports_dir": settings_alti.bronze_dir.parent}
    )


def test_donnees_de_la_carte(settings_carte: Settings, grilles: list) -> None:
    gold = carte.lire_donnees_gold(settings_carte.duckdb_path)
    altitudes = {point: 300.0 for point in points_terrestres(grilles)}
    donnees = carte.construire_donnees(grilles, altitudes, gold, territoire=territoire())

    longueurs = {len(case) for case in donnees["cases"]}
    assert longueurs == {3, 4, 9}
    francaises = [case for case in donnees["cases"] if len(case) == 9]
    assert {case[4] for case in francaises} == {300}
    assert donnees["grilles"][0]["code"] is None and donnees["grilles"][1]["code"] == "971"
    assert donnees["departements"] and donnees["zones"]
    # Zone d'emploi de chaque case : un rang dans la liste, ou rien
    assert donnees["survie"] and {"code", "n", "p", "pos"} <= set(donnees["survie"][0])
    assert {case[8] for case in francaises} <= {None, *range(len(donnees["survie"]))}
    assert any(case[8] is not None for case in francaises)
    assert {o["a"] for o in donnees["ordres"]} >= {"irve", "industrie"}
    assert all(site["case"] for site in donnees["sites"])
    # Pôles de production du gold, rattachés à une case de leur département
    nucleaire = next(p for p in donnees["production"] if p["f"] == "Nucléaire")
    assert nucleaire["mw"] == 3600 and nucleaire["case"][0] == 0
    # Pôles de fret du gold : port, aéroport et chantier rail-route, chacun sur une case
    assert {p["m"] for p in donnees["fret"]} == {"port", "aeroport", "rail"}
    assert all(p["case"] for p in donnees["fret"])
    # Pôles de formation : dernière rentrée, au-dessus du seuil, la plus grande commune d'abord
    lyon = donnees["formation"][0]
    assert "Saint-Priest" not in {p["n"] for p in donnees["formation"]}
    assert (lyon["n"], lyon["nc"], lyon["a"], lyon["e"]) == ("Lyon", 1, 2025, 141_100)
    assert (lyon["u"], lyon["ec"], lyon["ly"]) == (91_000, 41_000, 9_100) and lyon["case"]
    # Prix moyen par tranche pour l'encart de la vue Territoire, de la plus petite à la plus grosse
    assert donnees["prix"] and donnees["prix"][0]["mn"] == 0 and donnees["prix"][0]["e"] > 0
    # Un anneau par domaine de tension du persona : la basse tension reste hors de la carte
    assert [s["d"] for s in donnees["seuils"]] == ["HTA", "HTA – zone grise", "HTB"]
    # Carbone heure par heure : une région n'entre que si ses 24 heures sont là
    assert donnees["horaire"]
    assert all(len(heures) == 24 for heures in donnees["horaire"].values())
    assert donnees["adresse"]["departement"] == territoire().code_departement
    # Villes nommées sur la carte : celle de l'adresse et les 18 chefs-lieux de région
    assert donnees["adresse"]["commune"] == territoire().commune
    assert len(donnees["villes"]) == 18
    assert donnees["donnees"].startswith("Données chargées le 01/07/2026")


FICHIER = {
    "url": "https://exemple.fr/a.csv?x=1&y=2",
    "sha256": "ab" * 32,
    "octets": 1200,
    "telecharge_le": datetime(2026, 7, 1, 9, 30, tzinfo=UTC),
}


# Une base chargée avant le manifeste dit « non disponible », jeu par jeu
def test_fichiers_sources_des_donnees(settings_carte: Settings, donnees: dict) -> None:
    assert [s["n"] for s in donnees["sources"]] == list(carte.JEUX_CARTE.values())
    assert {(s["s"], len(s["f"])) for s in donnees["sources"]} == {("non disponible", 0)}
    with duckdb.connect(str(settings_carte.duckdb_path)) as connection:
        manifeste.creer_table(connection)
        manifeste.enregistrer(
            connection, CONTOURS_JEU, Path("a.geojson"), datetime.now(UTC), [Fichier(**FICHIER)]
        )
    lues = {s["n"]: s for s in carte.lire_donnees_gold(settings_carte.duckdb_path)["sources"]}
    contours = lues[carte.JEUX_CARTE[CONTOURS_JEU]]
    assert contours["s"] == "disponible"
    assert contours["f"] == [
        {"u": FICHIER["url"], "h": "ab" * 32, "o": 1200, "d": "2026-07-01T09:30:00+00:00"}
    ]
    # Un lien de la page ne mène qu'à une adresse web
    donnees["sources"] = [contours | {"f": [contours["f"][0] | {"u": "javascript:alert(1)"}]}]
    with pytest.raises(contrat_carte.ContratCarteError, match=r"DATA\.sources\.0\.f\.0\.u"):
        carte.rendre_html(donnees)


# Un jeu ajouté à un modèle que lit la carte doit paraître parmi ses sources. Les profils de charge
# et Tempo ne servent qu'au coût mois par mois, absent de la fiche
def test_aucun_jeu_de_la_carte_sans_nom() -> None:
    racine = Path(carte.__file__).parents[1]
    modeles = {
        f.stem: f.read_text(encoding="utf-8") for f in (racine / "dbt/models").rglob("*.sql")
    }
    requetes = "".join(
        f.read_text(encoding="utf-8")
        for f in (Path(carte.__file__), *(racine / "ingestion/diagnostic").glob("*.py"))
    )
    a_lire = set(re.findall(r"(?:gold|silver)\.(\w+)", requetes)) & modeles.keys()
    lus: set[str] = set()
    jeux: set[str] = set()
    while a_lire:
        modele = a_lire.pop()
        lus.add(modele)
        a_lire |= set(re.findall(r"ref\('(\w+)'\)", modeles[modele])) & modeles.keys() - lus
        jeux |= set(re.findall(r"source\('bronze', '(\w+)'\)", modeles[modele]))
    assert len(jeux) > 30
    assert jeux - carte.JEUX_CARTE.keys() == {"enedis_profils_charge_sup36", "rte_tempo"}
    assert carte.JEUX_CARTE.keys() - jeux == {CONTOURS_JEU, TERRES_JEU, PAYS_JEU, RELIEF_JEU}


# Friches, zones d'activité, Seveso et pôles de fret : seuls ceux qui ont une position tombant sur
# une case voyagent, avec leur case à la place de leurs coordonnées
def test_couches_rangees_par_case(monkeypatch: pytest.MonkeyPatch) -> None:
    diagnostic = SimpleNamespace(
        friches=[
            Friche("f1", "Friche A", "t", None, None, 25_000.0, None, None, 1.5, 45.3, 5.3),
            Friche("f2", "Sans position", "t", None, None, 12_000.0, None, None, 2.0),
        ],
        zones_activite=[ZoneActivite("Zone B", 0.8, 12.0, False, 45.31, 5.31)],
        voisinage=SimpleNamespace(
            seveso=[Installation("Usine", "Lyon", "Autorisation", "seuil haut", 3.0, 45.3, 5.3)]
        ),
        acces_routier=[
            Acces("autoroute", "A46", 1.4, 3.2, 6.4, 45.32, 5.32),
            # Autoroute trouvée sans itinéraire : aucune entrée à placer
            Acces("autoroute", "A7", 1.4, None, None),
            Acces("port", "Port X", 10.0, 14.0, 20.0),
        ],
        poles_proches=[("port", "Port X", 45.2, 5.2), ("rail", "Gare", 45.25, 5.25)],
    )

    couches = carte.couches_carte(diagnostic)
    assert [f["n"] for f in couches["friches"]] == ["Friche A"]
    assert couches["friches"][0]["ha"] == 2.5
    assert couches["acces"][0]["min"] == 20.0 and "min" not in couches["acces"][1]
    assert [(a["t"], a["n"], a["min"]) for a in couches["acces"][2:]] == [("autoroute", "A46", 6.4)]

    # Le port est hors des cases de la carte : il tombe ; le reste prend sa case
    monkeypatch.setattr(
        carte, "reperer", lambda g, lon, lat, dep, borne: [0, 1, 2] if lon > 5.22 else None
    )
    verdict = carte._verdict_sur_cases([], {"phrase": "a", "couches": couches}, "69")
    assert verdict["phrase"] == "a"
    assert verdict["couches"]["friches"][0]["case"] == [0, 1, 2]
    assert "lat" not in verdict["couches"]["friches"][0]
    assert [a["n"] for a in verdict["couches"]["acces"]] == ["Gare", "A46"]
    assert "bassin" not in verdict
    assert carte._verdict_sur_cases([], None, "69") is None


def test_communes_d_une_meme_case_additionnees(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        carte, "reperer", lambda g, lon, lat, dep: [0, int(lon), 0] if lon else None
    )
    pole = {"c": "59", "a": 2025, "la": 50.6}
    poles = [
        pole | {"n": "Lille", "lo": 3.1, "e": 60, "u": 40, "ec": 15, "ly": 5},
        pole | {"n": "Villeneuve-d'Ascq", "lo": 3.2, "e": 39, "u": 39, "ec": 0, "ly": 0},
        pole | {"n": "Dunkerque", "lo": 2.4, "e": 5, "u": 4, "ec": 0, "ly": 1},
        pole | {"n": "Hors carte", "lo": 0, "e": 5, "u": 4, "ec": 0, "ly": 1},
    ]
    lille, dunkerque = carte._formation_par_case([], poles)
    assert (lille["n"], lille["nc"], lille["e"], lille["u"], lille["ly"]) == ("Lille", 2, 99, 79, 5)
    assert dunkerque["n"] == "Dunkerque" and dunkerque["case"] == [0, 2, 0]


# Le contour suit la grille : un point au centre d'une case tombe au centre de cette case en scène
def test_zone_de_recrutement_posee_en_coordonnees_de_scene(grilles: list) -> None:
    metropole = grilles[0]
    case = next(c for c in metropole.cases if c.departement == "69")
    carre = [[case.lon, case.lat], [case.lon + 0.001, case.lat], [case.lon + 0.1, case.lat]]
    carre += [[case.lon + 0.1, case.lat + 0.1], [case.lon, case.lat]]
    diagnostic = SimpleNamespace(
        main_oeuvre=MainOeuvre(45, 2, 250_749.0, 101_100.0, 452_500.0, "2023"),
        zone_trajet=[[carre, [[0.0, 0.0]]], [[[case.lon, case.lat]]]],
    )

    bassin = carte.bassin_carte(diagnostic)
    assert (bassin["sup"], bassin["min"], bassin["an"]) == (250_700, 45, "2023")
    verdict = carte._verdict_sur_cases(grilles, {"couches": {}, "bassin": bassin}, "69")
    # Enclave et éclat d'un seul point écartés, point à moins d'un kilomètre du précédent aussi
    [contour] = verdict["bassin"]["contour"]
    assert len(contour) == 4
    x_km, z_km = metropole.centre_km(case.c, case.r)
    assert contour[0] == pytest.approx(
        [
            metropole.scene_x0 + (x_km - metropole.x0_km) * metropole.echelle,
            metropole.scene_z0 + (z_km - metropole.z0_km) * metropole.echelle,
        ],
        abs=0.01,
    )
    # Sans diagnostic complet, rien à tracer
    assert carte.bassin_carte(SimpleNamespace(main_oeuvre=None, zone_trajet=None)) is None


@pytest.fixture
def donnees(settings_carte: Settings, pays: Path, grilles: list) -> dict:
    gold = carte.lire_donnees_gold(settings_carte.duckdb_path)
    altitudes = {point: 300.0 for point in points_terrestres(grilles)}
    monde = construire_monde(lire_pays(pays), grilles)
    return carte.construire_donnees(grilles, altitudes, gold, monde=monde)


def _casser(donnees: dict, chemin: tuple, valeur: object) -> None:
    *parents, cle = chemin
    for parent in parents:
        donnees = donnees[parent]
    donnees[cle] = valeur


# Le message nomme la clé fautive, et la page n'est pas écrite
@pytest.mark.parametrize(
    ("chemin", "valeur", "cle"),
    [
        (("production", 0, "mw"), 0, "DATA.production.0.mw"),
        (("production", 0, "mw"), "3600", "DATA.production.0.mw"),
        (("departements", 0, "co2"), math.nan, "DATA.departements.0.co2"),
        (("prix", 0, "prix_ttc"), 0.2, "DATA.prix.0.prix_ttc"),
        (("fret", 0, "m"), "fluvial", "DATA.fret.0.m"),
        (("horaire", "94"), [500] * 23, "DATA.horaire.94"),
        (("genereLe",), None, "DATA.genereLe"),
    ],
)
def test_contrat_nomme_la_cle_fautive(
    donnees: dict, chemin: tuple, valeur: object, cle: str
) -> None:
    carte.rendre_html(donnees)
    _casser(donnees, chemin, valeur)
    with pytest.raises(contrat_carte.ContratCarteError, match=re.escape(f"{cle} : ")):
        carte.rendre_html(donnees)


def test_contrat_cle_absente_et_cases(donnees: dict) -> None:
    rang, case = next((i, c) for i, c in enumerate(donnees["cases"]) if len(c) == 9)
    for place, valeur in ((4, -13115), (8, len(donnees["survie"])), (0, 9)):
        fautive = [*case]
        fautive[place] = valeur
        donnees["cases"][rang] = fautive
        with pytest.raises(contrat_carte.ContratCarteError, match=rf"cases\.{rang}"):
            carte.rendre_html(donnees)
    donnees["cases"][rang] = case
    del donnees["departements"][0]["gwh"]
    with pytest.raises(contrat_carte.ContratCarteError, match=r"DATA\.departements\.0\.gwh"):
        carte.rendre_html(donnees)


def test_contrat_bloque_la_construction(
    settings_carte: Settings, httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    httpx_mock.add_exception(httpx.ConnectError("hors ligne"), is_reusable=True)
    gold = carte.lire_donnees_gold(settings_carte.duckdb_path)
    gold["prix"][0]["e"] = 0
    monkeypatch.setattr(carte, "lire_donnees_gold", lambda _: gold)
    with pytest.raises(carte.DiagnosticIndisponibleError, match=r"DATA\.prix\.0\.e"):
        carte.generer_carte(settings=settings_carte)
    assert not carte.chemin(settings_carte, None).exists()


# Une valeur inconnue voyage en null : la page dit « n.d. » ou se tait, jamais 0
def test_inconnu_jamais_zero(settings_carte: Settings, grilles: list) -> None:
    gold = carte.lire_donnees_gold(settings_carte.duckdb_path)
    gold["production"][0]["gwh"] = 0.0
    donnees = carte.construire_donnees(grilles, {}, gold)
    assert donnees["production"][0]["gwh"] is None
    assert {(c[4], c[5]) for c in donnees["cases"] if len(c) == 9} == {(None, None)}
    insulaires = [d for d in donnees["departements"] if d["z"]]
    assert insulaires and {(d["gwh"], d["s"]) for d in insulaires} == {(None, None)}


# Un fichier oublié dans la liste manquerait à la page sans autre signe ; un module ne fait pas
# d'import, impossible en file://
def test_page_assemblee_de_tous_ses_fichiers() -> None:
    page = carte.gabarit()
    attendus = {*(f"{nom}.js" for nom in carte.MODULES_PAGE), "amorce.js", "styles.css"}
    assert {fichier.name for fichier in carte.PAGE.iterdir()} == attendus
    for fichier in carte.PAGE.iterdir():
        texte = fichier.read_text(encoding="utf-8")
        assert texte in page, fichier.name
        assert not re.search(r"^(import|export) ", texte, re.MULTILINE), fichier.name
    for marqueur in (carte.MARQUEUR_STYLES, carte.MARQUEUR_MODULES, carte.MARQUEUR_AMORCE):
        assert marqueur not in page


# L'application Windows embarque chaque fichier que lit `carte.py`
def test_application_windows_embarque_la_page() -> None:
    script = Path(carte.__file__).parents[1] / "infra" / "construire_windows.py"
    texte = script.read_text(encoding="utf-8")
    for chemin in (carte.GABARIT, carte.PAGE, carte.VENDOR, carte.MODELES.parent, carte.SONS):
        assert f'"{chemin.name}"' in texte


def test_page_autonome_et_echappee(settings_carte: Settings, grilles: list) -> None:
    gold = carte.lire_donnees_gold(settings_carte.duckdb_path)
    gold["departements"][0]["n"] = "</script><b>"
    html = carte.rendre_html(carte.construire_donnees(grilles, {}, gold))

    assert carte.MARQUEUR_DONNEES not in html and carte.MARQUEUR_SCRIPTS not in html
    assert "Three.js Authors" in html
    assert "<\\/script><b>" in html and "</script><b>" not in html
    assert "cdnjs" not in html and "jsdelivr" not in html


# Chaque son de la carte est embarqué, avec sa source et une licence sans condition
def test_sons_embarques_et_sources(settings_carte: Settings, grilles: list) -> None:
    gold = carte.lire_donnees_gold(settings_carte.duckdb_path)
    html = carte.rendre_html(carte.construire_donnees(grilles, {}, gold))
    ligne = html.split('id="sons">', 1)[1].split("</script>", 1)[0]
    sources = json.loads((carte.SONS / "sources.json").read_text(encoding="utf-8"))
    assert set(json.loads(ligne)) == set(sources)
    assert {s["licence"] for s in sources.values()} == {"CC0 1.0"}
    joues = set(
        re.findall(r'"(\w+)"', html.split("const SON_FILIERE", 1)[1].split("const son =")[0])
    )
    assert set(sources) <= joues


# Une ambiance par conclusion possible, en fichier assez long pour la boucle de la page
def test_ambiance_par_conclusion() -> None:
    page = carte.gabarit()
    ambiances = dict(re.findall(r'(\w+): "(\w+)"', page.split("AMBIANCE = {")[1].split("}")[0]))
    assert set(ambiances) == {"ok", "attention", "inconnu", "obstacle"}
    assert len({ambiances[e] for e in ("ok", "attention", "obstacle")}) == 3
    boucle = int(re.search(r"BOUCLE = (\d+)", page)[1])
    for nom in ambiances.values():
        # MP3 à 64 kbit/s, soit 8 000 octets par seconde
        assert (carte.SONS / f"{nom}.mp3").stat().st_size / 8000 > boucle + 0.5


# Seul texte de la scène : les villes des adresses et les chefs-lieux de région
def test_seules_les_villes_sont_nommees_sur_la_carte() -> None:
    page = carte.gabarit()
    assert 'id="labels"' not in page
    assert "LineDashedMaterial" not in page
    assert page.count("new THREE.Sprite(") == 1
    assert re.findall(r"(?<!function) nommer\((.+?), t,", page) == ['[...noms].join(" · ")', "v.n"]


# Ce que la carte attend du fichier de Blender : textures par matière, instances, étalonnage
def test_modeles_blender_textures_instances_etalonnage() -> None:
    glb = carte.MODELES.read_bytes()
    doc = json.loads(glb[20 : 20 + int.from_bytes(glb[12:16], "little")])
    matieres = {m["name"]: m for m in doc["materials"]}
    planche = {n.removeprefix("matiere_") for n in matieres if n.startswith("matiere_")}
    assert {n.split("@")[1] for n in matieres if "@" in n} <= planche
    for nom in planche:
        m = matieres[f"matiere_{nom}"]
        assert "normalTexture" in m and m["extras"]["pas"] > 0
        assert {"baseColorTexture", "metallicRoughnessTexture"} <= set(m["pbrMetallicRoughness"])
    assert any("EXT_mesh_gpu_instancing" in n.get("extensions", {}) for n in doc["nodes"])
    assert {"etalonnage_pente", "etalonnage_saturation"} <= set(doc["scenes"][0]["extras"])


def test_carte_hors_ligne_a_plat(
    settings_carte: Settings, httpx_mock: HTTPXMock, caplog: pytest.LogCaptureFixture
) -> None:
    httpx_mock.add_exception(httpx.ConnectError("hors ligne"), is_reusable=True)
    path = carte.generer_carte(settings=settings_carte)

    assert path == settings_carte.reports_dir / "carte.html"
    assert "<title>Où brancher mon entreprise</title>" in path.read_text(encoding="utf-8")
    assert "relief incomplet" in caplog.text
    assert lire_altitudes(settings_carte) == {}


def test_carte_sans_warehouse(settings: Settings) -> None:
    with pytest.raises(carte.DiagnosticIndisponibleError, match="warehouse introuvable"):
        carte.generer_carte(settings=settings)


def _libelle_epingle(path: Path) -> str | None:
    ligne = next(
        ligne
        for ligne in path.read_text(encoding="utf-8").splitlines()
        if ligne.startswith("DATA.adresse = ")
    )
    adresse = json.loads(ligne.removeprefix("DATA.adresse = /*__ADRESSE__*/").removesuffix(";"))
    return adresse and adresse["libelle"]


def test_carte_a_jour_seule_l_epingle_bouge(
    settings_carte: Settings, httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    httpx_mock.add_exception(httpx.ConnectError("hors ligne"), is_reusable=True)
    path = carte.mettre_a_jour_carte(settings=settings_carte, territoire=territoire())
    assert _libelle_epingle(path) == territoire().adresse

    def interdit(**kwargs: object) -> None:
        raise AssertionError("carte reconstruite alors qu'elle est à jour")

    monkeypatch.setattr(carte, "generer_carte", interdit)
    ailleurs = _territoire("01053", "Bourg-en-Bresse", latitude=45.5, longitude=4.5)
    carte.mettre_a_jour_carte(settings=settings_carte, territoire=ailleurs)
    assert _libelle_epingle(path) == ailleurs.adresse
    assert path.read_text(encoding="utf-8").count(carte.MARQUEUR_ADRESSE) == 1

    carte.mettre_a_jour_carte(settings=settings_carte)
    assert _libelle_epingle(path) is None


def test_grilles_gardees_tant_que_les_fonds_ne_changent_pas(settings_carte: Settings) -> None:
    premieres = carte._grilles(settings_carte)
    assert carte._grilles(settings_carte) is premieres

    contours = carte.dernier_geojson(carte.CONTOURS_JEU, settings_carte)
    plus_tard = contours.stat().st_mtime + 60
    os.utime(contours, (plus_tard, plus_tard))
    refaites = carte._grilles(settings_carte)
    assert refaites is not premieres
    assert refaites == premieres


def test_carte_refaite_quand_le_warehouse_change(
    settings_carte: Settings, httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    httpx_mock.add_exception(httpx.ConnectError("hors ligne"), is_reusable=True)
    path = carte.generer_carte(settings=settings_carte)
    plus_tard = path.stat().st_mtime + 60
    os.utime(settings_carte.duckdb_path, (plus_tard, plus_tard))

    appels: list[dict] = []
    monkeypatch.setattr(carte, "generer_carte", lambda **kwargs: appels.append(kwargs) or path)
    carte.mettre_a_jour_carte(settings=settings_carte, territoire=territoire())
    assert appels and appels[0]["territoire"] == territoire()


def test_essentiel_place_l_adresse_sur_la_carte(
    settings_carte: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    urbanisme_injoignable: None,
) -> None:
    appels: list[dict] = []
    monkeypatch.setattr(cli, "get_settings", lambda: settings_carte)
    monkeypatch.setattr(cli, "geocode", lambda *args, **kwargs: territoire())
    monkeypatch.setattr(
        carte, "mettre_a_jour_carte", lambda **kwargs: appels.append(kwargs) or Path("c.html")
    )
    assert cli.main(["essentiel", "--adresse", "Lyon", "--puissance", "100"]) == 0
    assert appels[0]["territoire"] == territoire()
    verdict_adresse = appels[0]["verdict_adresse"]
    assert verdict_adresse["criteres"][0]["etat"] == "attention"
    # Les jauges de l'encart lisent des nombres ; sans donnée, elles affichent « n.d. »
    assert {"carbone", "prix"} <= set(verdict_adresse)
    # L'anneau teinté de la carte : domaine et gestionnaire du projet, lus du diagnostic
    assert verdict_adresse["raccordement"] == {"mw": 100, "domaine": "HTB", "gestionnaire": "RTE"}
    assert verdict_adresse["phrase"].startswith("À lever d'abord : raccordement")
    grilles = carte._grilles(settings_carte)
    epingle = carte.construire_adresse(grilles, territoire(), verdict_adresse)
    contrat_carte.verifier_adresse(carte._json(epingle))
    epingle["verdict"]["carbone"]["g"] = 0
    with pytest.raises(contrat_carte.ContratCarteError, match=r"adresse\.verdict\.carbone\.g"):
        contrat_carte.verifier_adresse(carte._json(epingle))
    assert cli.main(["essentiel", "--adresse", "Lyon", "--sans-carte"]) == 0
    assert len(appels) == 1

    def en_panne(**kwargs: object) -> None:
        raise carte.DiagnosticIndisponibleError("contours introuvables")

    monkeypatch.setattr(carte, "mettre_a_jour_carte", en_panne)
    assert cli.main(["essentiel", "--adresse", "Lyon"]) == 0
    assert "carte non mise a jour : contours introuvables" in caplog.text


def test_commande_carte(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    appels: list[dict] = []
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(
        carte, "mettre_a_jour_carte", lambda **kwargs: appels.append(kwargs) or Path("carte.html")
    )
    monkeypatch.setattr(carte, "generer_carte", lambda **kwargs: Path("refaite.html"))
    assert cli.main(["carte", "--sans-ouvrir", "--output", "x.html"]) == 0
    assert appels[0]["territoire"] is None and appels[0]["output"] == Path("x.html")
    assert cli.main(["carte", "--sans-ouvrir", "--reconstruire"]) == 0
    assert len(appels) == 1

    def introuvable(*args: object, **kwargs: object) -> None:
        raise AdresseIntrouvableError("rien")

    monkeypatch.setattr(cli, "geocode", introuvable)
    assert cli.main(["carte", "--adresse", "nulle part", "--sans-ouvrir"]) == 1


# Un pôle de fret d'un autre département garde sa vraie case : borné au département de l'adresse,
# il glisserait vers elle
def test_reperer_hors_du_departement() -> None:
    demandes = []

    def case_terrestre(lon: float, lat: float, departement: str | None = None) -> SimpleNamespace:
        demandes.append(departement)
        return SimpleNamespace(c=1 if departement else 2, r=0)

    grilles = [SimpleNamespace(code=None, case_terrestre=case_terrestre)]
    assert carte.reperer(grilles, 2.5, 49.0, "59") == [0, 1, 0]
    assert carte.reperer(grilles, 2.5, 49.0, "59", borne=False) == [0, 2, 0]
    assert demandes == ["59", None]


def _facteurs(monkeypatch: pytest.MonkeyPatch, etats: dict[str, str], **mesures: object) -> dict:
    criteres = [SimpleNamespace(nom=n, etat=e, valeur=f"mot {n}") for n, e in etats.items()]
    monkeypatch.setattr(carte, "verdict", lambda _: criteres)
    vide = dict.fromkeys(
        ("seuil", "urbanisme", "plans_prevention", "main_oeuvre", "prix_locaux", "tissu")
    )
    d = SimpleNamespace(**{**vide, "trafic": None, "eau": None, **mesures})
    return {f["t"]: (f["v"], f["mot"]) for f in carte.facteurs_carte(d)}


# La plus proche dans le département, à la latitude près ; sans commune connue, la case reste grise
def test_zone_d_emploi_d_une_case() -> None:
    communes = carte._zones_emploi(
        [
            {"lo": 4.0, "la": 45.0, "c": "69", "z": "8421"},
            {"lo": 5.0, "la": 45.0, "c": "69", "z": "8422"},
            {"lo": 4.1, "la": 45.0, "c": "01", "z": "8401"},
        ]
    )
    assert carte._zone_proche(communes["69"], 4.4, 45.2) == "8421"
    assert carte._zone_proche(communes["69"], 4.6, 45.2) == "8422"
    assert carte._zone_proche(communes.get("75", []), 4.4, 45.2) is None


def test_gabarit_sans_sources_ni_fleches_et_avec_les_memes_tuiles_dans_les_deux_vues() -> None:
    gabarit = carte.gabarit()
    for absent in ("Sources et limites", "Raccorder »", "fleche", 'data-lens="raccordement"'):
        assert absent not in gabarit
    assert gabarit.count("...TUILES_DECISION") == 2


def test_facteurs_non_evalues_absents(monkeypatch: pytest.MonkeyPatch) -> None:
    prix = SimpleNamespace(prix_m2_median=976, avis="point faible")
    lus = {"Prix des locaux": "ok", "Raccordement": "ok"}
    seuil = SimpleNamespace(domaine_tension="HTA")
    facteurs = _facteurs(monkeypatch, lus, prix_locaux=prix, seuil=seuil)
    assert facteurs == {
        "locaux": (3, "mot Prix des locaux"),
        "reseau": (1, "mot Raccordement"),
    }
    assert _facteurs(monkeypatch, {"Prix des locaux": "inconnu"}, prix_locaux=prix) == {}


@pytest.mark.parametrize(
    ("distance", "niveau"),
    [(0, 3), (120, 2)],
)
def test_facteur_risques_selon_le_perimetre(
    monkeypatch: pytest.MonkeyPatch, distance: int, niveau: int
) -> None:
    plan = SimpleNamespace(touches=[SimpleNamespace(distance_m=distance)])
    facteurs = _facteurs(monkeypatch, {"Risques": "attention"}, urbanisme=plan)
    assert facteurs["risques"][0] == niveau


def test_facteur_eau_seulement_si_restriction(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _facteurs(monkeypatch, {}, eau=SimpleNamespace(niveau_max=None)) == {}
    crise = carte.NIVEAUX[-1]
    facteurs = _facteurs(monkeypatch, {}, eau=SimpleNamespace(niveau_max=crise))
    assert facteurs["eau"][0] == 3
