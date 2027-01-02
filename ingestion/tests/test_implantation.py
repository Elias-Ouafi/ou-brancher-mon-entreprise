from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest
from reportlab.graphics import renderPDF

from ingestion.config import Settings
from ingestion.diagnostic import CoutProfil, Diagnostic, lire_diagnostic, verdict
from ingestion.eau import SituationEau
from ingestion.georisques import Voisinage, lire_rapport
from ingestion.image_site import ImageSite
from ingestion.main_oeuvre import MainOeuvre
from ingestion.solaire import Productible
from ingestion.tests.conftest import FIXTURES_DIR, courbe_annuelle
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from ingestion.urbanisme import Urbanisme
from reporting.carte import resume_adresse
from reporting.implantation import generer_rapport_implantation
from reporting.tuile import MAQUETTES, Piece, Tuile, dessin_tuile

pytestmark = [
    pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)"),
    pytest.mark.usefixtures("urbanisme_injoignable"),
]

MAINTENANT = datetime(2026, 10, 10, 9, 0)

COUT = CoutProfil(
    mois=date(2026, 9, 1),
    libelle="Bureau tertiaire, 36 kVA",
    conso_kwh=9_600.0,
    part_hc=0.15,
    cout_htva_eur=1_586.0,
    prix_moyen_htva_eur_kwh=0.1652,
    intensite_moyenne_g_kwh=22.0,
    kwh_decales=528.0,
    gain_decalage_eur=22.0,
    co2_evite_kg=-1.4,
)


@pytest.fixture
def reglages(settings: Settings, medallion_db: Path, tmp_path: Path) -> Settings:
    return settings.model_copy(
        update={
            "ban_base_url": "https://ban.test/geocodage",
            "duckdb_path": medallion_db,
            "reports_dir": tmp_path / "rapports",
        }
    )


def _lyon(medallion_db: Path, puissance_mw: float = 12) -> Diagnostic:
    diagnostic = lire_diagnostic(
        territoire("69383", "Lyon"),
        puissance_mw=puissance_mw,
        conso_mwh=350,
        ca_eur=5_000_000,
        va_eur=1_000_000,
        marge_mensuelle_eur=100_000,
        courbe=courbe_annuelle(12000, 12000),
        activite="industrie",
        database=medallion_db,
    )
    rapport = json.loads(
        (FIXTURES_DIR / "georisques_rapport_lyon.json").read_text(encoding="utf-8")
    )
    return replace(
        diagnostic,
        cout=COUT,
        risques=lire_rapport(rapport),
        eau=SituationEau([]),
        voisinage=Voisinage(None, 0, [], 0, 0, [], 0, 0, 0),
        nb_zones_activite=0,
        aires=[],
        acces_routier=[],
        productible=Productible(1100.0, None, None),
        solaire_consulte=True,
        image_site=ImageSite(date(2024, 8, 22), date(2024, 8, 27), 400, "https://wms.test/"),
        main_oeuvre=MainOeuvre(45, 2, 250_700.0, 101_100.0, 452_500.0, "2023"),
    )


def test_markdown_report_carries_every_limit_and_its_charts(
    medallion_db: Path, reglages: Settings
) -> None:
    # À 30 MW, Enedis ou RTE : les limites des deux s'affichent
    diagnostic = replace(
        _lyon(medallion_db, 30),
        urbanisme=Urbanisme([], [], ()),
        proposes=("puissance_mw",),
    )
    chemin = generer_rapport_implantation(
        diagnostic, format="md", settings=reglages, now=MAINTENANT
    )

    texte = chemin.read_text(encoding="utf-8")
    assert chemin.parent == reglages.reports_dir
    assert texte.startswith("# Diagnostic d'implantation — 1 rue de test, Lyon")
    assert "Établi le 10/10/2026" in texte
    for limite in diagnostic.limites.values():
        assert f"> **Limite.** {limite}" in texte
    # Alignement du terminal retiré, et une limite ne colle jamais à une liste
    assert "Commune     :" not in texte
    assert "\n- " in texte
    assert "\n\n\n" not in texte
    graphiques = chemin.with_name(f"{chemin.stem}_graphiques")
    for nom in ("pression_departements", "couverture_regions", "prix_tranche", "profil_journalier"):
        assert f"]({graphiques.name}/{nom}.png)" in texte
        assert (graphiques / f"{nom}.png").read_bytes().startswith(b"\x89PNG")


# Outre-mer sans équilibre régional, Corse, commune sans site, aucun coût : rien ne casse
@pytest.mark.parametrize("code", ["97411", "2A004", "69029"])
def test_reports_hold_for_territories_with_missing_data(
    medallion_db: Path, reglages: Settings, tmp_path: Path, code: str
) -> None:
    diagnostic = lire_diagnostic(territoire(code), database=medallion_db)
    assert diagnostic.cout is None
    for format in ("md", "pdf"):
        chemin = generer_rapport_implantation(
            diagnostic, format=format, settings=reglages, output=tmp_path / f"{code}.{format}"
        )
        assert chemin.stat().st_size > 0
    # Sans coût, pas de courbe de profil
    assert not (tmp_path / f"{code}_graphiques" / "profil_journalier.png").exists()


CENTRALE = Tuile(
    "01", 45.8, 5.3, 12.0, 200, 300, pieces=[Piece("Nucléaire", "Saint-Vulbas", 3580.0)]
)


def test_chaque_maquette_se_dessine() -> None:
    nue = len(dessin_tuile(Tuile("01", 45.8, 5.3, 12.0, 200, 300, zone_rte="Zone")).contents)
    for nature in MAQUETTES:
        seule = replace(CENTRALE, pieces=[Piece(nature, nature, 2400.0)], zone_rte="Zone")
        assert len(dessin_tuile(seule).contents) != nue, nature
    toutes = replace(CENTRALE, pieces=[Piece(nature, nature) for nature in MAQUETTES])
    assert renderPDF.drawToString(dessin_tuile(toutes)).startswith(b"%PDF")


def test_resume_de_l_adresse_court_et_sans_chiffre_invente(medallion_db: Path) -> None:
    diagnostic = _lyon(medallion_db)
    lignes = {ligne["nom"]: ligne for ligne in resume_adresse(diagnostic)}
    assert list(lignes) == [c.nom for c in verdict(diagnostic)]
    assert lignes["Terrain"]["groupe"] == "condition"
    sans = resume_adresse(replace(diagnostic, prix_locaux=None, carbone=None))
    valeurs = {ligne["nom"]: ligne["valeur"] for ligne in sans}
    assert valeurs["Prix des locaux"] == valeurs["Carbone"] == "non disponible"
