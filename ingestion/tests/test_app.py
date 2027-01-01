from __future__ import annotations

import base64
import json
import re
import threading
import urllib.error
import urllib.request
from http import HTTPStatus
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from ingestion.comparaison import comparaison_en_csv
from ingestion.config import Settings
from ingestion.diagnostic import essentiel_en_dict, formater_diagnostic, formater_essentiel
from ingestion.geocode import AdresseAmbigueError, AdresseIntrouvableError
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from reporting import app, carte

pytestmark = pytest.mark.usefixtures("urbanisme_injoignable")

LYON = territoire("69123", "Lyon", latitude=45.76, longitude=4.83)


@pytest.fixture
def settings_app(medallion_db: Path, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        duckdb_path=medallion_db,
        bronze_dir=tmp_path / "bronze",
        reports_dir=tmp_path / "reports",
    )


@pytest.fixture
def sans_carte(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    appels: list[dict] = []
    monkeypatch.setattr(
        carte, "mettre_a_jour_carte", lambda **kwargs: appels.append(kwargs) or Path("c.html")
    )
    return appels


def _json(reponse: app.Reponse) -> dict:
    return json.loads(reponse.corps)


def test_projet_lu_depuis_le_formulaire() -> None:
    projet = app.lire_projet(
        {"adresse": " 1 rue A ", "puissance_mw": "12", "conso_mwh": "70 000", "va_eur": "1,5e6"}
    )
    assert projet.adresse == "1 rue A"
    assert (projet.puissance_mw, projet.conso_mwh, projet.va_eur) == (12, 70_000, 1_500_000)
    assert projet.activite is None and projet.surface_m2 is None and not projet.complet


@pytest.mark.parametrize(
    ("corps", "message"),
    [
        ({}, "adresse manquante"),
        ({"adresse": "a", "puissance_mw": "douze"}, "puissance : nombre attendu"),
        ({"adresse": "a", "conso_mwh": "-3"}, "consommation : valeur positive"),
        ({"adresse": "a", "activite": "bureaux"}, "activité inconnue"),
        ({"adresse": "a", "ca_eur": "1000"}, "demandent la consommation"),
        ({"adresse": "a", "solaire_kwc": "100"}, "la joindre"),
    ],
)
def test_projet_invalide_refuse(corps: dict, message: str) -> None:
    with pytest.raises(app.ProjetInvalideError, match=message):
        app.lire_projet(corps)


# Une clé inconnue ne passe pas ; ce qui n'est pas marqué est tenu pour saisi
def test_valeurs_proposees_distinguees_des_valeurs_saisies(
    medallion_db: Path, monkeypatch: pytest.MonkeyPatch, settings_app: Settings
) -> None:
    monkeypatch.setattr(app, "geocode", lambda _, settings: LYON)
    corps = {"adresse": "1 rue A", "puissance_mw": "3", "conso_mwh": "17000"}
    projet = app.lire_projet({**corps, "proposes": ["puissance_mw", "ca_eur"]})
    assert projet.proposes == ("puissance_mw",)
    propose = app.diagnostiquer(projet, settings_app)
    for texte in (formater_essentiel(propose), formater_diagnostic(propose)):
        assert "Proposé d'après l'activité, non saisi : puissance 3 MW." in texte
    assert essentiel_en_dict(propose)["limites"]["ordres_grandeur"]
    assert "non saisi" in carte.verdict_carte(propose)["proposes"]
    # La fiche nomme la zone d'emploi, la case la retrouve par son code
    assert {"code", "zone", "annees"} <= set(carte.verdict_carte(propose)["survie"])
    assert "non saisi : puissance 3 MW" in comparaison_en_csv([propose, propose])

    saisi = app.diagnostiquer(app.lire_projet(corps), settings_app)
    assert "non saisi" not in formater_essentiel(saisi)
    assert carte.verdict_carte(saisi)["proposes"] is None
    assert "Valeurs proposées" not in comparaison_en_csv([saisi, saisi])


def test_commande_equivalente() -> None:
    projet = app.Projet("1 rue A", puissance_mw=12.0, conso_mwh=70_000.0, activite="irve")
    assert app.commande(projet, "pdf") == (
        'python -m ingestion.cli diagnose --adresse "1 rue A" --puissance 12 --conso 70000'
        " --activite irve --sans-risques --format pdf"
    )
    complet = app.Projet("1 rue A", complet=True)
    assert app.commande(complet, "md").endswith('--adresse "1 rue A" --format md')


@pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé")
def test_analyse_epingle_le_verdict(
    settings_app: Settings,
    sans_carte: list[dict],
    monkeypatch: pytest.MonkeyPatch,
    no_network: None,
) -> None:
    monkeypatch.setattr(app, "geocode", lambda *args, **kwargs: LYON)
    corps = json.dumps({"adresse": "Lyon", "puissance_mw": 2, "conso_mwh": 15000}).encode()
    reponse = app.traiter("POST", "/api/analyse", corps, settings_app)

    assert reponse.statut == HTTPStatus.OK
    (donnees,) = _json(reponse)["adresses"]
    assert donnees["texte"].startswith("1 rue de test, Lyon")
    assert donnees["saisie"] == "Lyon"
    assert sans_carte[0]["territoire"] == LYON
    assert sans_carte[0]["verdict_adresse"]["phrase"]
    assert sans_carte[0]["autres"] == []


AJACCIO = territoire("2A004", "Ajaccio", latitude=41.92, longitude=8.74)


@pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé")
def test_deux_adresses_epinglees_et_pas_une_de_plus(
    settings_app: Settings,
    sans_carte: list[dict],
    monkeypatch: pytest.MonkeyPatch,
    no_network: None,
) -> None:
    lieux = {"Lyon": LYON, "Ajaccio": AJACCIO}
    monkeypatch.setattr(app, "geocode", lambda adresse, **_: lieux[adresse])
    corps = {"adresse": "Lyon", "autres": ["Ajaccio"], "puissance_mw": 2}
    reponse = app.traiter("POST", "/api/analyse", json.dumps(corps).encode(), settings_app)

    assert reponse.statut == HTTPStatus.OK
    assert [a["saisie"] for a in _json(reponse)["adresses"]] == ["Lyon", "Ajaccio"]
    ((territoire_autre, verdict_autre),) = sans_carte[0]["autres"]
    assert territoire_autre == AJACCIO and verdict_autre["phrase"]

    corps["autres"] = ["Ajaccio", "Lyon"]
    reponse = app.traiter("POST", "/api/analyse", json.dumps(corps).encode(), settings_app)
    assert reponse.statut == HTTPStatus.BAD_REQUEST
    assert "2 adresses au plus" in _json(reponse)["erreur"]
    assert len(sans_carte) == 1


# L'adresse en cause est désignée par son rang : la page propose les communes sous le bon champ
@pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé")
def test_seconde_adresse_ambigue_ou_introuvable(
    settings_app: Settings, sans_carte: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    def geocode(adresse: str, **_: object) -> object:
        if adresse == "rue de Paris":
            raise AdresseAmbigueError(adresse, ["Rue de Paris 93380", "Rue de Paris 97400"])
        if adresse == "nulle part":
            raise AdresseIntrouvableError("aucun résultat")
        return LYON

    monkeypatch.setattr(app, "geocode", geocode)
    corps = {"adresse": "Lyon", "autres": ["rue de Paris"]}
    reponse = app.traiter("POST", "/api/analyse", json.dumps(corps).encode(), settings_app)
    assert reponse.statut == HTTPStatus.CONFLICT
    assert _json(reponse)["rang"] == 1 and len(_json(reponse)["candidats"]) == 2

    corps["autres"] = ["nulle part"]
    reponse = app.traiter("POST", "/api/analyse", json.dumps(corps).encode(), settings_app)
    assert reponse.statut == HTTPStatus.BAD_REQUEST
    assert "« nulle part » est introuvable" in _json(reponse)["erreur"]
    assert not sans_carte


def test_adresse_ambigue_renvoie_les_candidats(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ambigue(*args: object, **kwargs: object) -> None:
        raise AdresseAmbigueError("rue de Paris", ["Rue de Paris 93380", "Rue de Paris 97400"])

    monkeypatch.setattr(app, "geocode", ambigue)
    reponse = app.traiter("POST", "/api/analyse", b'{"adresse": "rue de Paris"}', settings)
    assert reponse.statut == HTTPStatus.CONFLICT
    assert _json(reponse)["candidats"] == ["Rue de Paris 93380", "Rue de Paris 97400"]


@pytest.mark.parametrize(
    ("corps", "statut"),
    [(b"pas du json", HTTPStatus.BAD_REQUEST), (b"[1]", HTTPStatus.BAD_REQUEST)],
)
def test_corps_illisible(settings: Settings, corps: bytes, statut: HTTPStatus) -> None:
    assert app.traiter("POST", "/api/analyse", corps, settings).statut == statut


@pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé")
def test_rapport_pdf_ouvert_par_un_lien(
    settings_app: Settings, monkeypatch: pytest.MonkeyPatch, no_network: None
) -> None:
    monkeypatch.setattr(app, "geocode", lambda *args, **kwargs: LYON)
    reponse = app.traiter("POST", "/api/rapport", b'{"adresse": "Lyon"}', settings_app)
    assert reponse.statut == HTTPStatus.OK
    lien = _json(reponse)
    assert lien["fichier"] == "ou-brancher-son-entreprise.pdf"
    assert re.fullmatch(
        r"/rapports/implantation_69123_[\w-]+/ou-brancher-son-entreprise.pdf", lien["url"]
    )

    pdf = app.traiter("GET", lien["url"], b"", settings_app)
    assert pdf.type == "application/pdf" and pdf.corps.startswith(b"%PDF-")
    assert pdf.fichier == lien["fichier"]


def _tuile_png(mode: str = "RGBA") -> str:
    image = Image.new(mode, (40, 40))
    if mode == "RGBA":
        image.paste((47, 95, 143, 255), (10, 5, 30, 35))
    sortie = BytesIO()
    image.save(sortie, "PNG")
    return "data:image/png;base64," + base64.b64encode(sortie.getvalue()).decode()


def test_la_tuile_3d_est_recadree() -> None:
    png = app.lire_tuile_3d({"tuile_png": _tuile_png()})
    assert png is not None and Image.open(BytesIO(png)).size == (20, 30)


@pytest.mark.parametrize(
    "recu",
    [
        None,
        "",
        "data:image/jpeg;base64,AAAA",
        "data:image/png;base64,pas du base64",
        "data:image/png;base64,AAAA",
        _tuile_png()[:60],
    ],
)
def test_une_tuile_illisible_laisse_le_dessin(recu: str | None) -> None:
    assert app.lire_tuile_3d({"tuile_png": recu}) is None


def test_une_tuile_trop_lourde_est_ignoree(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app, "TAILLE_MAX_TUILE", 10)
    assert app.lire_tuile_3d({"tuile_png": _tuile_png()}) is None


def test_une_tuile_vide_ne_bloque_pas_le_rapport() -> None:
    vide = BytesIO()
    Image.new("RGBA", (8, 8)).save(vide, "PNG")
    recu = "data:image/png;base64," + base64.b64encode(vide.getvalue()).decode()
    assert app.lire_tuile_3d({"tuile_png": recu}) is None


# Une seule lecture des sources par analyse : le PDF dit la même chose que l'écran, sans attente
@pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé")
def test_le_pdf_reprend_l_analyse_affichee(
    settings_app: Settings,
    sans_carte: list[dict],
    monkeypatch: pytest.MonkeyPatch,
    no_network: None,
) -> None:
    lectures = []
    monkeypatch.setattr(app, "geocode", lambda adresse, **_: lectures.append(adresse) or LYON)
    app._analyses.clear()
    corps = b'{"adresse": "Lyon", "puissance_mw": 2}'
    for chemin in ("/api/analyse", "/api/rapport", "/api/rapport"):
        assert app.traiter("POST", chemin, corps, settings_app).statut == HTTPStatus.OK
    assert lectures == ["Lyon"]

    # Une nouvelle analyse, un autre projet ou une analyse trop ancienne relisent les sources
    app.traiter("POST", "/api/analyse", corps, settings_app)
    app.traiter("POST", "/api/rapport", b'{"adresse": "Lyon", "puissance_mw": 3}', settings_app)
    monkeypatch.setattr(app, "DUREE_ANALYSE_S", 0)
    app.traiter("POST", "/api/rapport", corps, settings_app)
    assert len(lectures) == 4


@pytest.mark.parametrize(
    "chemin",
    [
        "/rapports/implantation_absent.pdf",
        "/rapports/../warehouse/eco2mix.duckdb",
        "/rapports/implantation_..%2Fsecret.pdf",
        "/rapports/carte.html",
        "/rapports/../ou-brancher-son-entreprise.pdf",
        "/rapports/implantation_../ou-brancher-son-entreprise.pdf",
        "/rapports/implantation_absent/ou-brancher-son-entreprise.pdf",
    ],
)
def test_seuls_les_rapports_se_lisent(settings: Settings, chemin: str) -> None:
    assert app.traiter("GET", chemin, b"", settings).statut == HTTPStatus.NOT_FOUND


def test_page_servie_en_mode_application(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = settings.model_copy(update={"reports_dir": tmp_path / "reports"})
    page = settings.reports_dir / "carte.html"
    page.parent.mkdir()
    epingle = json.dumps(
        {"libelle": "Lyon", "commune": "Lyon", "departement": "69", "case": None, "verdict": None}
    )
    ancienne = f"const APP = {app.MARQUEUR_APP};\nDATA.adresse = /*__ADRESSE__*/{epingle};\n"
    page.write_text(ancienne, encoding="utf-8")
    monkeypatch.setattr(carte, "carte_a_jour", lambda *args: True)
    reponse = app.traiter("GET", "/", b"", settings)
    assert b"const APP = true;" in reponse.corps

    # Carte périmée : refaite, l'épingle de la dernière analyse reprise
    def refaire(*, settings: Settings, output: Path) -> Path:
        output.write_text("DATA.adresse = /*__ADRESSE__*/null;\nconst APP = /*__APP__*/false;")
        return output

    monkeypatch.setattr(carte, "carte_a_jour", lambda *args: False)
    monkeypatch.setattr(carte, "generer_carte", refaire)
    corps = app.traiter("GET", "/", b"", settings).corps.decode()
    assert f"DATA.adresse = /*__ADRESSE__*/{epingle};" in corps
    assert "const APP = true;" in corps

    # Une épingle que la page ne sait plus lire est retirée
    page.write_text(ancienne.replace('"commune"', '"ville"'), encoding="utf-8")
    corps = app.traiter("GET", "/", b"", settings).corps.decode()
    assert "DATA.adresse = /*__ADRESSE__*/null;" in corps


def test_serveur_local(settings: Settings) -> None:
    serveur = app.creer_serveur(settings, port=0)
    assert serveur.server_address[0] == "127.0.0.1"
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as erreur:
            urllib.request.urlopen(app.url(serveur) + "inconnu", timeout=5)
        assert erreur.value.code == HTTPStatus.NOT_FOUND
        assert "inconnu" in json.loads(erreur.value.read())["erreur"]
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_gabarit_porte_les_marqueurs_de_l_application() -> None:
    gabarit = carte.GABARIT.read_text(encoding="utf-8")
    assert app.MARQUEUR_APP in gabarit
    assert "connect-src 'self'" in gabarit
    # Fenêtre d'accueil : une adresse, une seconde à la demande, jamais une troisième
    assert all(f'id="{champ}"' in gabarit for champ in ("accueil", "q", "q2", "ajouter2"))
    assert 'id="q3"' not in gabarit
    # Le PDF, le détail à l'écran et le tableau CSV suffisent : ni Markdown ni JSON à télécharger
    assert 'data-format="md"' not in gabarit and 'data-format="json"' not in gabarit


def test_adresses_suivantes_dans_la_ligne_de_la_premiere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(carte, "reperer", lambda *args: [0, 1, 2])
    suivantes = [(AJACCIO, {"phrase": "b"}), (LYON, {"phrase": "c"})]
    adresse = carte.construire_adresse([], LYON, {"phrase": "a"}, suivantes)
    assert adresse["libelle"] == LYON.adresse and adresse["verdict"] == {"phrase": "a"}
    deuxieme, troisieme = adresse["autres"]
    assert deuxieme["libelle"] == AJACCIO.adresse and deuxieme["verdict"] == {"phrase": "b"}
    assert troisieme["verdict"] == {"phrase": "c"}
    assert "autres" not in deuxieme and "autres" not in carte.construire_adresse([], LYON)


COURBE = "Horodate;Valeur\n2026-09-01T00:30:00+02:00;12000000\n2026-09-01T01:00:00+02:00;6000000\n"


def test_courbe_lue_depuis_le_formulaire() -> None:
    projet = app.lire_projet(
        {"adresse": "a", "va_eur": "1e6", "courbe_csv": COURBE, "courbe_nom": "site.csv"}
    )
    assert projet.courbe is not None and projet.courbe.pas_minutes == 30
    assert app.commande(projet, "pdf").endswith(
        '--va 1e+06 --courbe "site.csv" --sans-risques --format pdf'
    )
    with pytest.raises(app.ProjetInvalideError, match="courbe de charge illisible"):
        app.lire_projet({"adresse": "a", "courbe_csv": "Horodate;Valeur\nhier;beaucoup\n"})


@pytest.mark.parametrize("autres", [[], [" "], ["b", "c"], "b"])
def test_comparaison_refusee_hors_de_deux_adresses(settings: Settings, autres: object) -> None:
    corps = json.dumps({"adresse": "a", "autres": autres}).encode()
    reponse = app.traiter("POST", "/api/compare", corps, settings)
    assert reponse.statut == HTTPStatus.BAD_REQUEST


@pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé")
def test_comparaison_rend_le_tableau_et_ses_fichiers(
    settings_app: Settings, monkeypatch: pytest.MonkeyPatch, no_network: None
) -> None:
    def geocoder(adresse: str, **kwargs: object) -> object:
        if adresse == "nulle part":
            raise AdresseAmbigueError(adresse, ["Nulle Part 01000", "Nulle Part 02000"])
        return LYON

    monkeypatch.setattr(app, "geocode", geocoder)
    corps = {"adresse": "Lyon", "autres": ["Lyon bis", ""], "puissance_mw": 2}
    reponse = app.traiter("POST", "/api/compare", json.dumps(corps).encode(), settings_app)

    assert reponse.statut == HTTPStatus.OK
    donnees = _json(reponse)
    tableau = donnees["comparaison"]
    assert len(tableau["adresses"]) == 2
    assert tableau["tableau"][0]["indicateur"] == "Brancher ici ?"
    assert donnees["csv"].startswith("indicateur;")

    corps["autres"] = ["nulle part"]
    reponse = app.traiter("POST", "/api/compare", json.dumps(corps).encode(), settings_app)
    assert reponse.statut == HTTPStatus.BAD_REQUEST
    assert "« nulle part » est ambiguë" in _json(reponse)["erreur"]
