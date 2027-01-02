from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from ingestion.diagnostic import (
    essentiel_en_dict,
    formater_diagnostic,
    formater_essentiel,
    lire_diagnostic,
    verdict,
)
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from ingestion.turpe import (
    PARIS_TZ,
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


# En BT > 36 kVA, peu d'heures d'utilisation : la courte utilisation l'emporte. À 30 kVA, le tarif
# bleu comprend déjà l'acheminement : rien à chiffrer
@avec_dbt
@pytest.mark.parametrize(
    ("puissance", "conso", "utilisation", "total"),
    [(0.1, 50, "courte", 4191.8), (0.1, 300, "longue", 13281.5), (0.03, 100, None, None)],
)
def test_low_voltage_version_follows_hours_of_use(
    medallion_db: Path,
    puissance: float,
    conso: float,
    utilisation: str | None,
    total: float | None,
) -> None:
    a = lire_diagnostic(
        territoire("69123"), puissance_mw=puissance, conso_mwh=conso, database=medallion_db
    ).acheminement
    if utilisation is None:
        assert a is None
        return
    assert a is not None
    assert (a.domaine_turpe, a.utilisation) == ("bt_sup36", utilisation)
    assert a.total_eur == pytest.approx(total, abs=0.5)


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

    # Les régimes de 2027 ont autant d'heures de chaque classe : la région ne change le coût
    # qu'avec une puissance variable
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

    assert energie("76", None) == pytest.approx(a.energie_eur)
    assert energie("84", "industrie") != pytest.approx(energie("76", "industrie"))
