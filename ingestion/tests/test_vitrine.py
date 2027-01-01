from __future__ import annotations

import json
import re
from dataclasses import fields, replace
from pathlib import Path

import httpx
import pytest
from PIL import Image
from pytest_httpx import HTTPXMock

from ingestion import cli
from ingestion.config import Settings
from ingestion.diagnostic import Diagnostic, Friche
from ingestion.extract_geo import PAYS_JEU
from ingestion.tests.test_carte import (  # noqa: F401
    contours,
    pays,
    settings_alti,
    settings_carte,
    terres,
    territoire,
)
from reporting import carte, vitrine

ADRESSE_LOCALE = "3 impasse du Secret 69002 Lyon"
FRICHES = [
    Friche(nom, nom, "", None, None, 32_000, None, None, km, 45.5, 5.5)
    for nom, km in (("Garage de Jean Dupont", 2.5), ("Atelier de Jeanne Martin", 3.5))
]


@pytest.fixture
def base(
    settings_carte: Settings,  # noqa: F811
    pays: Path,  # noqa: F811
    httpx_mock: HTTPXMock,
    monkeypatch: pytest.MonkeyPatch,
) -> Settings:
    httpx_mock.add_exception(httpx.ConnectError("hors ligne"), is_reusable=True, is_optional=True)
    fond = settings_carte.bronze_dir / PAYS_JEU / "ingest_date=2026-10-18" / "pays.geojson"
    fond.parent.mkdir(parents=True)
    fond.write_bytes(pays.read_bytes())
    monkeypatch.setattr(
        carte, "completer_altitudes", lambda points, **_: dict.fromkeys(points, 300.0)
    )
    settings_carte.reports_dir.mkdir(parents=True, exist_ok=True)
    (settings_carte.reports_dir / "carte.html").write_text(
        f'DATA.adresse = /*__ADRESSE__*/{{"libelle": "{ADRESSE_LOCALE}"}};', "utf-8"
    )
    exemples = tuple(
        vitrine.Exemple(id, nom, f"{nom} 69002 Lyon", mw)
        for id, nom, mw in (("premier", "Place <A>", 12), ("second", "Quai B", 45))
    )
    monkeypatch.setattr(vitrine, "EXEMPLES", exemples)
    monkeypatch.setattr(vitrine, "SOURCES_CHARGEES", {"gaspar_plans": "plans"})
    monkeypatch.setattr(
        vitrine, "geocode", lambda adresse, settings: replace(territoire(), adresse=adresse)
    )
    repondre(monkeypatch)
    return settings_carte


# Les sources à la demande ont toutes répondu, sauf celles nommées dans `echecs`
def repondre(monkeypatch: pytest.MonkeyPatch, **echecs: str) -> None:
    monkeypatch.setattr(
        vitrine,
        "completer_en_ligne",
        lambda d, settings: replace(d, friches=FRICHES, nb_friches=2, **echecs),
    )


def exemples_de(page: str) -> dict:
    return json.loads(page.split('id="vitrine">', 1)[1].split("</script>", 1)[0])


def test_dossier_publiable(base: Settings, tmp_path: Path) -> None:
    dossier, analyses = vitrine.construire(base, tmp_path / "vitrine")
    contenu = {p.relative_to(dossier).as_posix(): p.read_bytes() for p in dossier.rglob("*.*")}
    assert set(contenu) == {
        *("index.html", "carte.glb.gz", "sons.json", "donnees-odbl.json", "partage.jpg"),
        *("licences/LICENSE-projet.txt", "licences/LICENSE-three.txt"),
        *("licences/OFL-Inter.txt", "licences/OFL-Spectral.txt"),
    }
    # Ni l'adresse épinglée dans la carte locale, ni un nom de friche
    for nom, octets in contenu.items():
        for interdit in ("Secret", "Jean Dupont", "Jeanne Martin"):
            assert interdit.encode() not in octets, nom
    sons = json.loads(contenu["sons.json"])
    assert "grave" not in sons and len(sons) == 11

    page = contenu["index.html"].decode()
    assert '<meta name="robots" content="noindex">' in page
    assert 'id="glb"' not in page and 'id="sons">' not in page
    assert "const APP = /*__APP__*/false;" in page
    assert "DATA.adresse = /*__ADRESSE__*/null;" in page
    assert "<!--__" not in page and not re.search(r"\{(depot|dates|options|\w*riode)\}", page)
    assert vitrine.DEPOT in page and "Place &lt;A&gt; · 12 MW" in page
    for credit in ("Licence Ouverte", "ODbL 1.0", "CC BY 4.0", "Eurostat n'est pas responsable"):
        assert credit in page
    assert "Supported by" in page and "« rien trouvé »" in page
    # Chaque lien local mène à un fichier du dossier ; rien ne se charge ailleurs
    corps = page.split('<script type="text/plain"', 1)[0]
    for lien in re.findall(r'href="([^"]+)"', corps):
        assert lien.startswith(("https://", "data:")) or lien in contenu, lien
    assert not re.search(r'(?:src|action)="?https?:', page.split("<style>", 1)[0] + corps)

    lus = exemples_de(page)
    assert lus["poids"] == len(contenu["carte.glb.gz"]) + len(contenu["sons.json"])
    assert [e["adresse"]["libelle"] for e in lus["exemples"]] == [
        "Place <A> 69002 Lyon",
        "Quai B 69002 Lyon",
    ]
    assert all(e["manques"] == [] for e in lus["exemples"])
    friches = lus["exemples"][0]["adresse"]["verdict"]["couches"]["friches"]
    assert [(f["n"], f["ha"]) for f in friches] == [("", 3.2), ("", 3.2)]
    assert vitrine.resumer(dossier, analyses).endswith(f"Dossier à publier : {dossier}")


def test_donnees_odbl_offertes(base: Settings, tmp_path: Path) -> None:
    dossier, _ = vitrine.construire(base, tmp_path)
    donnees = json.loads((dossier / "donnees-odbl.json").read_text(encoding="utf-8"))
    assert donnees["licence"].startswith("ODbL 1.0")
    assert {c["departement"] for c in donnees["cases"]} == {"01", "69", "75", "971"}


# Un aperçu ne suit pas une adresse relative, et son lecteur ne lit que le début de la page
def test_apercu_de_partage(base: Settings, tmp_path: Path) -> None:
    dossier, _ = vitrine.construire(base, tmp_path)
    page = (dossier / "index.html").read_text(encoding="utf-8")
    balises = dict(
        re.findall(r'<meta (?:property|name)="((?:og|twitter):[^"]+)" content="([^"]+)">', page)
    )
    assert balises["og:url"] == vitrine.URL and vitrine.URL.startswith("https://")
    assert balises["twitter:card"] == "summary_large_image"
    assert page.index("twitter:card") < 3_000
    textes = balises["og:title"] + balises["og:description"]
    assert not re.search(r"\d", textes.replace("3D", ""))
    image = Image.open(dossier / balises["og:image"].removeprefix(vitrine.URL))
    assert image.format == "JPEG"
    assert image.size == (int(balises["og:image:width"]), int(balises["og:image:height"]))
    assert exemples_de(page)["credit"][-1].endswith(vitrine.URL)


# Une source en panne : rien d'écrit sans l'option, et la page dit « non consulté »
def test_source_en_panne(
    base: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repondre(monkeypatch, voisinage_erreur="JSONDecodeError")
    monkeypatch.setattr(cli, "get_settings", lambda: base)
    dossier = tmp_path / "vitrine"
    assert cli.main(["vitrine", "--output", str(dossier)]) == 1
    assert not dossier.exists()
    assert "sites Seveso et sols pollués (Géorisques)" in caplog.text
    assert "aucun dossier publiable" in caplog.text

    assert cli.main(["vitrine", "--output", str(dossier), "--brouillon"]) == 0
    assert "BROUILLON, à ne pas publier" in capsys.readouterr().out
    page = (dossier / "index.html").read_text(encoding="utf-8")
    for exemple in exemples_de(page)["exemples"]:
        assert exemple["manques"] == ["sites Seveso et sols pollués (Géorisques)"]
    assert "Toutes ont répondu" not in page


def test_fond_manquant() -> None:
    donnees = {"cases": [[0, 1, 1], [0, 1, 2, "69", None, None, 45.5, 5.5, None]], "monde": None}
    assert vitrine.fonds_manquants(donnees) == ["relief (IGN)", "pays (Natural Earth)"]


# Un échec ajouté au diagnostic doit bloquer la publication lui aussi ; les aires ne concernent que
# la recharge, le solaire sur la courbe qu'un projet avec courbe
def test_chaque_echec_du_diagnostic_est_connu() -> None:
    echecs = {f.name for f in fields(Diagnostic) if f.name.endswith("_erreur")}
    assert echecs - vitrine.SOURCES_A_LA_DEMANDE.keys() == {"aires_erreur", "solaire_courbe_erreur"}


# Les exemples de la démo : une puissance, jamais de surface (ventes voisines de DVF)
def test_exemples() -> None:
    assert len(vitrine.EXEMPLES) == 5
    assert len({e.id for e in vitrine.EXEMPLES}) == 5
    source = Path(vitrine.__file__).read_text(encoding="utf-8")
    assert "surface_m2" not in source and "reports_dir /" not in source


# La carte locale ne porte rien de la démo
def test_carte_locale_sans_la_demo() -> None:
    page = carte.gabarit()
    assert "__TETE__" not in page and "__CORPS__" not in page and "__BARRE__" not in page
    assert "__PARTAGE__" not in page and 'property="og:' not in page
    for fragment in ('id="exemple"', 'id="chargement"', "noindex", "fetch(nom)", "copierLien"):
        assert fragment not in page


# Le lien ne porte que des nombres, le nom d'une vue et l'identifiant d'un exemple ; la carte
# locale, qui connaît l'adresse saisie, n'écrit ni ne lit aucun fragment
def test_lien_vers_une_vue_sans_adresse_saisie() -> None:
    locale = carte.gabarit()
    for acces in ("location.hash", "location.href", "replaceState", "pushState", "clipboard"):
        assert acces not in locale
    fin = (vitrine.PAGE / "fin.js").read_text(encoding="utf-8")
    ecrire = fin.split("function ecrireLien()", 1)[1].split("let lienEcrit", 1)[0]
    assert "`#a=${window.EXEMPLE}&v=${lens}&c=${c}" in ecrire
    assert "libelle" not in fin and "adresse.commune" not in fin
    chargement = (vitrine.PAGE / "chargement.js").read_text(encoding="utf-8")
    assert "window.EXEMPLE = exemple.id;" in chargement
    # Rien de ce que porte le fragment n'entre dans la page en HTML
    assert "innerHTML" not in fin and "innerHTML" not in chargement
    assert "insertAdjacentHTML" not in fin and "insertAdjacentHTML" not in chargement


# Une classe commune ferait passer un style de la démo dans la fiche de la carte
def test_styles_de_la_demo_sans_effet_sur_la_carte() -> None:
    styles = (vitrine.PAGE / "tete.html").read_text("utf-8").split("<style>", 1)[1]
    classes = set(re.findall(r"^\.([a-z][\w-]*)", styles, re.MULTILINE))
    modules = "".join(
        p.read_text("utf-8") for p in (vitrine.PAGE.parent / "page_carte").glob("*.js")
    )
    employees = {c for liste in re.findall(r'class="([^"$]*)', modules) for c in liste.split()}
    assert "vitrine" in classes and "annexe" in employees
    assert not classes & employees
