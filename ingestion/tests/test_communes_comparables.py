from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from ingestion.datasets import (
    COMMUNES_CENTRES,
    DIPLOMES_COMMUNE,
    OUVERTURES_SIRENE,
    TISSU_ECONOMIQUE,
    ZONES_EMPLOI,
)
from ingestion.diagnostic import (
    diagnostic_en_dict,
    formater_diagnostic,
    formater_essentiel,
    lire_diagnostic,
    verdict,
)
from ingestion.tests.medallion import DBT_BIN, dbt, load_bronze
from ingestion.tests.test_diagnostic import territoire
from reporting.carte import comparables_carte
from reporting.contrat_carte import Comparables

pytestmark = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")

LYON = territoire(
    "69123",
    "Lyon",
    departement="Rhône",
    code_insee_region="84",
    region="Auvergne-Rhône-Alpes",
    latitude=45.7578,
    longitude=4.832,
)

# Face à Lyon : 450 000 habitants, 1 000 salariés, 60 % de commerce et 40 % d'informatique.
# (nom, zone d'emploi, habitants, salariés, part du commerce) ; l'écart d'activités est |0,6 - part|
VILLES = {
    # Neuf villes semblables, la dernière lue étant la moins proche
    "10001": ("Ville I", "9001", 450_000, 1_000, 0.60),
    "10002": ("Ville H", "9002", 300_000, 600, 0.61),
    "10003": ("Ville G", "9003", 800_000, 1_900, 0.62),
    "10004": ("Ville F", "9004", 450_000, 1_000, 0.63),
    "10005": ("Ville E", "9005", 450_000, 1_000, 0.64),
    "10006": ("Ville D", "9006", 450_000, 1_000, 0.65),
    "10007": ("Ville C", "9007", 450_000, 1_000, 0.66),
    "10008": ("Évian", "9008", 450_000, 1_000, 0.67),
    "10009": ("Ville A", "9009", 450_000, 1_000, 0.80),
    # Même zone que « Ville I », et moins proche
    "10010": ("Jumelle", "9001", 450_000, 1_000, 0.605),
    # Même zone d'emploi que Lyon
    "10011": ("Voisine", "8421", 450_000, 1_000, 0.60),
    # Trop d'habitants, trop peu de salariés, autres activités, zone sans survie
    "10012": ("Métropole", "9012", 2_000_000, 1_000, 0.60),
    "10013": ("Dortoir", "9013", 450_000, 400, 0.60),
    "10014": ("Spécialisée", "9014", 450_000, 1_000, 0.0),
    "10015": ("Sans survie", "9015", 450_000, 1_000, 0.60),
    "10016": ("Hameau", "9016", 500, 20, 0.60),
}


@pytest.fixture(scope="module")
def base(medallion_db: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    dossier = tmp_path_factory.mktemp("comparables")
    database = Path(shutil.copy(medallion_db, dossier / "eco2mix.duckdb"))
    tables = {
        # À plus de 30 km les unes des autres
        COMMUNES_CENTRES: [
            {
                "code_commune": code,
                "nom": nom,
                "code_departement": "10",
                "longitude": 0.5 * (rang % 4),
                "latitude": 47.0 + 0.5 * (rang // 4),
            }
            for rang, (code, (nom, *_)) in enumerate(VILLES.items())
        ],
        DIPLOMES_COMMUNE: [
            {
                "code_commune": code,
                "millesime": "2023",
                "nb_cap_bep": 1.0,
                "nb_bac": 1.0,
                "nb_superieur": 1.0,
                "nb_15_ans_plus": float(habitants),
            }
            for code, (_, _, habitants, _, _) in VILLES.items()
        ],
        TISSU_ECONOMIQUE: [
            {
                "maille": "commune",
                "code_zone": code,
                "code_secteur": secteur,
                "millesime": "2024",
                "nb_etablissements": 1.0,
                "nb_salaries": salaries * part,
            }
            for code, (_, _, _, salaries, commerce) in VILLES.items()
            for secteur, part in {"_T": 1, "GZ": commerce, "JZ": 1 - commerce}.items()
        ],
        ZONES_EMPLOI: [
            {"code_commune": code, "code_zone_emploi": zone, "libelle_zone_emploi": f"Zone {zone}"}
            for code, (_, zone, *_) in VILLES.items()
        ],
        OUVERTURES_SIRENE: [
            {
                "code_commune": code,
                "code_naf": "62.01Z",
                "type_ouverture": "entreprise",
                "annee": str(annee),
                "nb_ouvertures": 10.0 if code == "10015" else 40.0,
                "nb_actives_3_ans": 9.0 if code == "10015" else 36.0,
            }
            for code in VILLES
            for annee in range(2018, 2023)
        ],
    }
    for spec, lignes in tables.items():
        load_bronze(database, dossier, spec, lignes)
    dbt("run", database, dossier, "--select", "+fct_communes_comparables", "dim_commune")
    dbt("test", database, dossier, "--select", "fct_communes_comparables", "fct_profil_commune")
    return database


def test_huit_communes_au_plus_une_par_zone_et_sans_classement(base: Path) -> None:
    diagnostic = lire_diagnostic(LYON, database=base)
    comparables = diagnostic.communes_comparables

    # La neuvième, la moins proche, est écartée ; l'ordre est alphabétique, accents compris
    assert [c.commune for c in comparables.communes] == ["Évian"] + [
        f"Ville {lettre}" for lettre in "CDEFGHI"
    ]
    assert comparables.motif_absence is None
    evian = comparables.communes[0]
    assert evian.ecart_activites == pytest.approx(0.07)
    assert (evian.nb_habitants, evian.nb_salaries) == (450_000, 1_000)
    assert evian.nb_habitants_30_km == pytest.approx(450_000)
    assert evian.secteurs[0] == {"secteur": "commerce", "part_salaries": pytest.approx(0.67)}
    assert (evian.part_active, evian.nb_ouvertures) == (pytest.approx(0.9), 200)
    assert comparables.adresse.ecart_activites is None
    # Lyon et Colombier-Saugnieu, à 21 km
    assert comparables.adresse.nb_habitants_30_km == pytest.approx(452_500)


def test_sorties_sans_effet_sur_la_conclusion(base: Path) -> None:
    diagnostic = lire_diagnostic(LYON, database=base)
    texte = formater_diagnostic(diagnostic)

    assert "Communes comparables, par ordre alphabétique, sans classement." in texte
    assert (
        "- Évian (10) : 450 000 habitants de 15 ans et plus ; 1 000 salariés, d'abord commerce"
        " (67,0 %) et information et communication (33,0 %) ; 450 000 habitants à 30 km ; écart"
        " d'activités de 7,0 % ; zone d'emploi Zone 9008, toutes activités : 90,0 % encore actifs"
        " 3 ans après," in texte
    )
    assert diagnostic.limites["communes_comparables"] in texte
    assert "omparables" not in formater_essentiel(diagnostic)
    assert all("omparable" not in c.nom for c in verdict(diagnostic))
    contenu = diagnostic_en_dict(diagnostic)["communes_comparables"]
    assert contenu["adresse"]["commune"] == "Lyon"
    assert contenu["communes"][0]["zone_emploi"] == "Zone 9008"
    # Sur la carte : la commune de l'adresse, puis le même ordre
    carte = comparables_carte(diagnostic)
    Comparables.model_validate(carte)
    assert [p["commune"] for p in carte["communes"][:3]] == ["Lyon", "Évian", "Ville C"]
    assert carte["motif"] is None and carte["limite"]


@pytest.mark.parametrize(
    ("code", "motif"),
    [
        ("10012", "moins de cinq communes assez proches"),
        ("10016", "moins de 100 salariés"),
        ("01001", "données incomplètes"),
    ],
)
def test_rien_plutot_qu_une_ressemblance_forcee(base: Path, code: str, motif: str) -> None:
    lieu = territoire(code, departement="Aube", code_insee_region="44", region="Grand Est")
    comparables = lire_diagnostic(lieu, database=base).communes_comparables
    assert comparables.communes == []
    assert motif in comparables.motif_absence
    carte = comparables_carte(lire_diagnostic(lieu, database=base))
    assert carte["communes"] == [] and motif in carte["motif"]


def test_corse_non_disponible(base: Path) -> None:
    ajaccio = territoire(
        "2A004", "Ajaccio", departement="Corse-du-Sud", code_insee_region="94", region="Corse"
    )
    diagnostic = lire_diagnostic(ajaccio, database=base)
    assert diagnostic.communes_comparables.adresse is None
    assert "Communes comparables : non disponible, aucune donnée en base ne mesure l'accès" in (
        formater_diagnostic(diagnostic)
    )
