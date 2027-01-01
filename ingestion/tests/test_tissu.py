from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.comparaison import lignes
from ingestion.diagnostic import diagnostic_en_dict, formater_diagnostic, lire_diagnostic
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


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

    absent = lire_diagnostic(territoire("01001"), database=medallion_db)
    assert "Tissu économique : non disponible pour cette commune" in formater_diagnostic(absent)
