from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from ingestion.diagnostic import (
    essentiel_en_dict,
    formater_diagnostic,
    formater_essentiel,
    ligne_activite,
    lire_diagnostic,
    verdict,
)
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from ingestion.turpe import (
    PARIS_TZ,
    PROFIL_ACTIVITE,
    PROFIL_COURBE,
    PROFIL_PLAT,
    Acheminement,
    classe_temporelle,
    classe_temporelle_htb,
    parts_energie,
    parts_profil_annee,
)

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


@pytest.mark.parametrize(
    ("instant", "classe"),
    [
        (datetime(2027, 1, 12, 9), "pointe"),
        (datetime(2027, 1, 12, 19), "pointe"),
        # Dimanche : pas de pointe
        (datetime(2027, 1, 10, 9), "hph"),
        # Novembre et mars : saison haute sans pointe
        (datetime(2026, 11, 3, 9), "hph"),
        (datetime(2027, 3, 2, 23), "hch"),
        (datetime(2027, 1, 12, 5), "hch"),
        (datetime(2026, 8, 3, 12), "hpb"),
        (datetime(2026, 10, 30, 22), "hcb"),
    ],
)
def test_time_class_follows_the_turpe_calendar(instant: datetime, classe: str) -> None:
    assert classe_temporelle(instant.replace(tzinfo=PARIS_TZ)) == classe


# Délibération CRE 2025-77 : deux régimes séparés par le 1er janvier 2027, Nouvelle-Aquitaine (75)
# et Occitanie (76) à part dans le second ; 11 novembre, lundi de Pâques et Pentecôte fériés
@pytest.mark.parametrize(
    ("instant", "region", "classe"),
    [
        # Jusqu'au 31 décembre 2026, partout : creuses de 23 h à 7 h
        (datetime(2026, 12, 15, 9), "11", "pointe"),
        (datetime(2026, 12, 15, 9), "76", "pointe"),
        (datetime(2026, 12, 15, 7), "76", "hph"),
        (datetime(2026, 12, 15, 6), "11", "hch"),
        (datetime(2026, 12, 15, 22), "11", "hph"),
        (datetime(2026, 12, 15, 23), "11", "hch"),
        (datetime(2026, 9, 15, 13), "11", "hpb"),
        # Week-end et jour férié : creux toute la journée, sans pointe
        (datetime(2026, 12, 19, 9), "11", "hch"),
        (datetime(2026, 11, 11, 12), "11", "hch"),
        (datetime(2027, 1, 1, 9), "11", "hch"),
        (datetime(2027, 3, 29, 12), "11", "hch"),
        (datetime(2027, 5, 17, 12), "11", "hcb"),
        # Dès 2027, reste du territoire : 22 h - 6 h en saison haute, 2 h - 6 h et 12 h - 16 h sinon
        (datetime(2027, 1, 12, 10), "11", "pointe"),
        (datetime(2027, 1, 12, 7), "11", "hph"),
        (datetime(2027, 1, 12, 22), "11", "hch"),
        (datetime(2027, 1, 12, 13), None, "hph"),
        (datetime(2027, 6, 15, 13), "11", "hcb"),
        (datetime(2027, 6, 15, 1), "11", "hpb"),
        (datetime(2027, 6, 15, 3), "11", "hcb"),
        # Dès 2027, Nouvelle-Aquitaine et Occitanie : creux de milieu de journée, pointe dès 7 h
        (datetime(2027, 1, 12, 7), "76", "pointe"),
        (datetime(2027, 1, 12, 10), "75", "hch"),
        (datetime(2027, 1, 12, 3), "75", "hch"),
        (datetime(2027, 1, 12, 5), "75", "hph"),
        (datetime(2027, 3, 16, 22), "76", "hph"),
        (datetime(2027, 6, 15, 17), "76", "hcb"),
        (datetime(2027, 6, 15, 3), "76", "hpb"),
    ],
)
def test_transmission_time_class_follows_its_own_calendar(
    instant: datetime, region: str | None, classe: str
) -> None:
    assert classe_temporelle_htb(instant.replace(tzinfo=PARIS_TZ), region) == classe


# Les deux régimes de 2027 ont autant d'heures de chaque classe : à puissance constante le coût
# est le même partout, seul un profil variable fait apparaître la région
@avec_dbt
def test_transmission_cost_depends_on_the_region_only_with_a_varying_load(
    medallion_db: Path,
) -> None:
    def energie(region: str, activite: str | None) -> float:
        a = lire_diagnostic(
            territoire("69123", code_insee_region=region),
            puissance_mw=45,
            conso_mwh=300_000,
            activite=activite,
            database=medallion_db,
        ).acheminement
        assert a is not None
        return a.energie_eur

    assert energie("84", None) == pytest.approx(energie("76", None))
    assert energie("84", "industrie") != pytest.approx(energie("76", "industrie"))


# Une année de grille, du 1er août 2026 au 31 juillet 2027 : 8 760 heures
def test_flat_profile_counts_every_hour_of_the_tariff_year() -> None:
    parts = parts_profil_annee(date(2026, 8, 1))
    heures = {classe: round(part * 8760) for classe, part in parts.items()}
    assert heures == {"pointe": 308, "hph": 2108, "hch": 1207, "hpb": 3424, "hcb": 1713}


# Une journée type qui n'appelle de la puissance que les jours ouvrés à midi : jamais d'heures
# creuses ni de pointe, et un kWh par jour ouvré de l'année de grille
def test_typical_day_weights_only_its_own_hours() -> None:
    parts = parts_profil_annee(date(2026, 8, 1), {("ouvre", 12): 5.0})
    assert sum(parts.values()) == pytest.approx(1)
    assert parts["hch"] == parts["hcb"] == parts["pointe"] == 0
    assert parts["hph"] > 0
    assert parts["hpb"] > parts["hph"]


# Les instants de la courbe sont en UTC : 8 h UTC en janvier, c'est 9 h à Paris, en pointe
def test_load_curve_energy_is_split_in_paris_time() -> None:
    debut = datetime(2027, 1, 12, 8, tzinfo=UTC)
    parts = parts_energie([(debut, 3.0), (debut + timedelta(hours=14), 1.0)])
    assert parts["pointe"] == pytest.approx(0.75)
    assert parts["hch"] == pytest.approx(0.25)


# Nouvelle grille chaque 1er août : celle du 1er août 2026 vaut jusqu'au 31 juillet 2027
@pytest.mark.parametrize(
    ("aujourd_hui", "a_reverifier"),
    [(date(2026, 10, 26), False), (date(2027, 7, 31), False), (date(2027, 8, 1), True)],
)
def test_turpe_grid_is_flagged_after_each_august_update(
    aujourd_hui: date, a_reverifier: bool
) -> None:
    acheminement = Acheminement(
        "hta", "longue", date(2026, 8, 1), 1000, 4000, 0, 0, 0, 0, 0, PROFIL_PLAT
    )
    assert acheminement.a_reverifier(aujourd_hui) is a_reverifier


# 1 MW en HTA, 4 000 MWh : longue utilisation (36 400 € de puissance, 53 281 € d'énergie,
# 832,93 € de gestion et comptage) moins chère que la courte (99 074 €)
@avec_dbt
def test_hta_routing_cost_picks_the_cheapest_version(medallion_db: Path) -> None:
    diagnostic = lire_diagnostic(
        territoire("69123", "Lyon"), puissance_mw=1, conso_mwh=4000, database=medallion_db
    )
    a = diagnostic.acheminement
    assert a is not None
    assert (a.domaine_turpe, a.utilisation, a.profil) == ("hta", "longue", PROFIL_PLAT)
    assert a.gestion_comptage_eur == pytest.approx(832.93)
    assert a.puissance_eur == pytest.approx(36_400)
    assert a.energie_eur == pytest.approx(53_281.2, abs=0.5)
    assert a.prix_eur_mwh == pytest.approx(22.63, abs=0.01)
    texte = formater_essentiel(diagnostic)
    assert "Acheminement : environ 90 500 € HTVA par an, soit 22,6 €/MWh" in texte
    assert "TURPE 7 HTA, longue utilisation" in texte
    complet = formater_diagnostic(diagnostic)
    assert complet.count("Acheminement : environ") == 1
    assert "Acheminement, détail : 36 400 € pour la puissance souscrite, 53 300 €" in complet
    facture = next(c for c in verdict(diagnostic) if c.nom == "Facture")
    assert "Dont acheminement 22,6 €/MWh" in facture.detail
    reponse = essentiel_en_dict(diagnostic)
    assert reponse["acheminement"]["total_eur"] == pytest.approx(a.total_eur)
    assert "acheminement_turpe" in reponse["limites"]


# En BT > 36 kVA, peu d'heures d'utilisation : la courte utilisation l'emporte
@avec_dbt
@pytest.mark.parametrize(
    ("conso", "utilisation", "total"), [(50, "courte", 4191.8), (300, "longue", 13281.5)]
)
def test_low_voltage_version_follows_hours_of_use(
    medallion_db: Path, conso: float, utilisation: str, total: float
) -> None:
    a = lire_diagnostic(
        territoire("69123"), puissance_mw=0.1, conso_mwh=conso, database=medallion_db
    ).acheminement
    assert a is not None
    assert (a.domaine_turpe, a.utilisation) == ("bt_sup36", utilisation)
    assert a.total_eur == pytest.approx(total, abs=0.5)


# Tarif bleu (acheminement inclus), réseau de transport ou consommation inconnue : rien à chiffrer
@avec_dbt
@pytest.mark.parametrize(
    ("puissance", "conso", "message"),
    [
        (0.03, 100, None),
        (1, None, "préciser la consommation (en MWh par an) pour le chiffrer"),
    ],
)
def test_routing_cost_is_only_computed_on_the_distribution_grid(
    medallion_db: Path, puissance: float, conso: float | None, message: str | None
) -> None:
    diagnostic = lire_diagnostic(
        territoire("69123"), puissance_mw=puissance, conso_mwh=conso, database=medallion_db
    )
    assert diagnostic.acheminement is None
    texte = formater_diagnostic(diagnostic)
    if message is None:
        assert "Acheminement" not in texte
    else:
        assert f"Acheminement : {message}" in texte


# Une courbe de charge répartit l'énergie réelle entre les classes, à la place du profil plat
@avec_dbt
def test_load_curve_replaces_the_flat_profile(medallion_db: Path) -> None:
    from ingestion.courbe import Courbe

    debut = datetime(2027, 1, 11, tzinfo=UTC)
    # Une semaine d'hiver à 200 kW, la nuit seulement (22 h – 6 h à Paris)
    points = tuple(
        (instant, 200.0 if not 6 <= instant.astimezone(PARIS_TZ).hour < 22 else 0.0)
        for instant in (debut + timedelta(hours=h) for h in range(7 * 24))
    )
    diagnostic = lire_diagnostic(
        territoire("69123"),
        conso_mwh=500,
        courbe=Courbe(pas_minutes=60, points=points),
        database=medallion_db,
    )
    a = diagnostic.acheminement
    assert a is not None
    assert a.profil == PROFIL_COURBE
    assert a.domaine_turpe == "bt_sup36"
    assert "votre courbe de charge" in formater_essentiel(diagnostic)


# L'industrie mesurée appelle 300 kW de 6 h à 15 h UTC et 100 kW sinon (données synthétiques) :
# plus d'énergie en heures pleines que la puissance constante, donc un acheminement plus cher
@avec_dbt
def test_industry_activity_follows_the_measured_typical_day(medallion_db: Path) -> None:
    ville = territoire("69123", "Lyon")
    plat = lire_diagnostic(ville, puissance_mw=1, conso_mwh=4000, database=medallion_db)
    industrie = lire_diagnostic(
        ville, puissance_mw=1, conso_mwh=4000, activite="industrie", database=medallion_db
    )
    assert plat.acheminement is not None and industrie.acheminement is not None
    assert industrie.acheminement.profil == PROFIL_ACTIVITE
    assert industrie.acheminement.energie_eur > plat.acheminement.energie_eur
    texte = formater_essentiel(industrie)
    assert "journée type mesurée par Enedis pour l'industrie" in texte
    assert "CIBS L312-65 et L312-71" in texte
    assert essentiel_en_dict(industrie)["activite"]["code"] == "industrie"
    assert "accise_activite" in essentiel_en_dict(industrie)["limites"]


# Sans courbe publiée, un data center reste à puissance constante, dite telle
@avec_dbt
def test_data_center_activity_stays_flat_and_names_its_excise_regime(
    medallion_db: Path,
) -> None:
    diagnostic = lire_diagnostic(
        territoire("69123", "Lyon"),
        puissance_mw=12,
        conso_mwh=70_000,
        activite="data-center",
        database=medallion_db,
    )
    assert diagnostic.acheminement is not None
    assert diagnostic.acheminement.profil == PROFIL_PLAT
    texte = formater_diagnostic(diagnostic)
    assert "E16, CIBS L312-64 et L312-70" in texte
    assert "huit conditions cumulatives" in texte
    assert "puissance constante, faute de courbe publiée" in texte
    # Une courbe fournie prime sur le profil de l'activité
    avec_courbe = ligne_activite("data-center", courbe_fournie=True)
    assert "profil de charge : votre courbe de charge" in avec_courbe


# Au-delà de 40 MW : grille HTB 1 de RTE, gestion et comptage du contrat d'accès au réseau
@avec_dbt
def test_transmission_grid_is_priced_from_40_mw(medallion_db: Path) -> None:
    diagnostic = lire_diagnostic(
        territoire("69123"), puissance_mw=45, conso_mwh=300_000, database=medallion_db
    )
    a = diagnostic.acheminement
    assert a is not None
    assert (a.domaine_turpe, a.utilisation, a.profil) == ("htb1", "longue", PROFIL_PLAT)
    assert a.gestion_comptage_eur == pytest.approx(15_857.88)
    assert a.puissance_eur == pytest.approx(1_938_600)
    assert a.total_eur == pytest.approx(3_794_201, abs=5)
    assert "TURPE 7 HTB 1, longue utilisation" in formater_diagnostic(diagnostic)
