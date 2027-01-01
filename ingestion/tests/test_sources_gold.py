from __future__ import annotations

from pathlib import Path

import duckdb
import pytest


def test_gold_garde_les_poles_au_dessus_de_leur_seuil(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        poles = connection.execute(
            "select mode, nom, code_departement, annee, volume_t, longueur_voies_m"
            " from gold.fct_poles_fret order by mode, nom"
        ).fetchall()

    # Écartés : Sète sous 5 Mt, Nantes sous 20 000 t, Cognac sous 2 km, l'année 2026 incomplète
    assert poles == [
        ("aeroport", "Ajaccio-Napoléon Bonaparte", "2A", 2025, 6_793.0, None),
        ("aeroport", "Lyon-Saint-Exupéry", "69", 2025, 52_523.0, None),
        ("port", "Ajaccio", "2A", 2025, 600_000.0, None),
        ("port", "HAROPA (Le Havre)", "76", 2025, 78_000_000.0, None),
        ("rail", "Lyon Venissieux", "69", None, None, 2_630.0),
        ("rail", "Noisy-le-Sec", "93", None, None, 3_595.0),
    ]


def test_gold_garde_les_poles_au_dessus_du_seuil_de_leur_reseau(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        poles = connection.execute(
            "select code_insee_commune, filiere, puissance_mw, latitude"
            " from gold.fct_sites_production order by code_insee_commune, filiere"
        ).fetchall()

    # Arrondissement rattaché à Lyon, hydraulique additionnée, Corse dès 20 MW ; écartés :
    # éolien sous 200 MW, stockage, commune inconnue, collectivité hors carte
    assert [(c, f, mw) for c, f, mw, _ in poles] == [
        ("2A004", "Thermique non renouvelable", 120.0),
        ("69123", "Hydraulique", 270.0),
        ("69123", "Nucléaire", 3600.0),
    ]
    assert all(latitude for *_, latitude in poles)


def test_gold_ne_garde_que_les_friches_d_un_hectare_non_reconverties(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        ids = connection.execute("select site_id from gold.fct_friches order by 1").fetchall()

    assert ids == [("F1",), ("F2",), ("F3",)]


def test_gold_par_commune_en_vigueur_sans_permis_annules(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        lignes = connection.execute(
            "select code_insee_commune, annee, nb_permis, nb_grands_permis,"
            " nb_grands_permis_commences, surface_industrie_m2, surface_entrepot_m2,"
            " est_annee_complete from gold.fct_permis_activite_commune order by 1, 2"
        ).fetchall()

    assert lignes == [
        ("01001", 2015, 1, 1, 0, 0.0, 12_000.0, True),
        ("01001", 2026, 1, 0, 0, 600.0, 0.0, False),
        ("69123", 2024, 2, 1, 1, 1_800.0, 4_000.0, True),
        ("69290", 2019, 1, 1, 0, 0.0, 8_000.0, True),
        ("69290", 2020, 1, 0, 0, 700.0, 0.0, True),
    ]


def test_gold_median_par_commune_avec_repli_departement(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        lignes = connection.execute(
            "select niveau, code_zone, nb_ventes, prix_m2_median, fiable"
            " from gold.fct_prix_locaux order by niveau, code_zone"
        ).fetchall()

    # Lyon : arrondissement ramené à la commune ; écartés : logement, deux dispositions, prix
    # aberrant et vente de plus de cinq ans ; Bourg n'a que deux ventes, donc non fiable
    assert lignes == [
        ("commune", "01053", 2, 1750.0, False),
        ("commune", "69123", 6, 3250.0, True),
        ("departement", "01", 2, 1750.0, False),
        ("departement", "69", 6, 3250.0, True),
    ]


# Rhône : dernière année 2,5 %, moyenne 2020-2024 de 2,2 %, une année au-delà de 3 % ;
# l'Isère, sans 2024, n'entre pas dans la médiane de 2024 (0,5 ; 2,5 ; 4,0)
def test_gold_compares_each_department_to_the_threshold(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        lignes = connection.execute(
            "select code_departement, derniere_annee, part_mal_alimentes_pct,"
            " moyenne_5_ans_pct, annees_au_dela_seuil_5_ans, mediane_nationale_pct,"
            " depasse_seuil from gold.fct_continuite_departement order by code_departement"
        ).fetchall()
    par_code = {ligne[0]: ligne[1:] for ligne in lignes}
    assert par_code["69"] == (2024, 2.5, pytest.approx(2.2), 1, 2.5, False)
    assert par_code["01"][-1] is True
    assert par_code["38"][0] == 2023


def test_seul_le_dernier_chargement_et_un_fait_par_departement(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        rangs = connection.execute(
            "select rang from gold.fct_reseaux_chaleur where reseau_id = '6901C' order by 1"
        ).fetchall()
        departements = connection.execute(
            "select code_departement from silver.fct_reseaux_chaleur_departement"
            " where reseau_id = '6902C' order by 1"
        ).fetchall()

    assert rangs == [(1,), (2,)]
    assert departements == [("01",), ("69",)]


def test_communes_au_code_en_vigueur(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        communes = connection.execute(
            "select code_insee_commune, sum(nb_ouvertures) from silver.ouvertures_sirene"
            " where annee = 2022 group by 1 order by 1"
        ).fetchall()
    # Commune disparue reversée à 01001 ; arrondissements de Lyon réunis
    assert communes == [("01001", 2), ("2A004", 10), ("69123", 40), ("69290", 40)]


# Le MERGE garde ce que la source ne publie plus : silver l'écarte
def test_figures_from_a_past_release_do_not_reach_gold(medallion_db: Path) -> None:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        perimes = connection.execute(
            "select code_commune from gold.fct_diplomes_commune_ue where code_commune = '01001'"
            " union all select code_zone from gold.fct_reperes_ue where code_zone = '01001'"
            " union all select poste from gold.fct_puissance_postes_ue where poste = 'Ancien'"
        ).fetchall()
    assert perimes == []
