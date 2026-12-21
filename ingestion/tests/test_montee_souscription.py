from __future__ import annotations

from itertools import product
from pathlib import Path

import pytest

from ingestion import cli
from ingestion.diagnostic import (
    essentiel_en_dict,
    formater_diagnostic,
    formater_essentiel,
    lire_diagnostic,
    lire_montee,
)
from ingestion.tests.conftest import courbe_annuelle
from ingestion.tests.medallion import DBT_BIN
from ingestion.tests.test_diagnostic import territoire
from ingestion.turpe import _puissances
from reporting.app import ProjetInvalideError, commande, lire_projet

avec_dbt = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


def test_ramp_up_is_read_year_by_year() -> None:
    assert lire_montee("2027:5, 2028:12") == [(2027, 5.0), (2028, 12.0)]
    assert lire_montee("2027:0,5;2028:2") == [(2027, 0.5), (2028, 2.0)]


@pytest.mark.parametrize("texte", ["5,12", "2028:5,2027:12", "2027:5,2027:6", "2027:0", ""])
def test_unreadable_ramp_up_is_rejected(texte: str) -> None:
    with pytest.raises(ValueError, match="montée en charge"):
        lire_montee(texte)


# La mise en commun des classes voisines doit donner le même optimum que l'énumération
@pytest.mark.parametrize("cibles", [(1, 3, 5), (5, 3, 1), (4, 1, 2), (2, 6, 0)])
def test_powers_are_optimal_and_never_decrease(cibles: tuple[int, ...]) -> None:
    couts = [lambda p, c=c: (p - c) ** 2 for c in cibles]

    def total(puissances: tuple[int, ...] | list[int]) -> int:
        return sum(cout(p) for cout, p in zip(couts, puissances, strict=True))

    trouve = _puissances(couts, 6)

    assert trouve == sorted(trouve)
    assert total(trouve) == min(
        total(p) for p in product(range(7), repeat=3) if list(p) == sorted(p)
    )


@pytest.mark.parametrize(
    ("corps", "message"),
    [
        ({"montee": "2027"}, "montée en charge illisible"),
        ({"montee": "2027:5", "puissance_mw": 5}, "remplace la puissance"),
        ({"montee": "2027:1", "conso_mwh": 50000}, "impossible"),
    ],
)
def test_app_refuses_an_inconsistent_ramp_up(corps: dict, message: str) -> None:
    with pytest.raises(ProjetInvalideError, match=message):
        lire_projet({"adresse": "Lyon", **corps})


def test_app_command_repeats_the_ramp_up() -> None:
    projet = lire_projet({"adresse": "Lyon", "montee": "2027:5,2028:12"})

    assert "--montee 2027:5,2028:12" in commande(projet, "pdf")


def test_command_refuses_power_and_ramp_up_together(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["essentiel", "--adresse", "Lyon", "--puissance", "5", "--montee", "2027:5"])

    assert "--montee remplace --puissance" in capsys.readouterr().err


@avec_dbt
def test_ramp_up_gives_operator_and_tariff_per_year(medallion_db: Path) -> None:
    d = lire_diagnostic(
        territoire("69123", "Lyon"),
        montee=[(2027, 10), (2030, 45)],
        conso_mwh=270_000,
        database=medallion_db,
    )

    assert d.seuil.puissance_mw == 45
    assert [(p.annee, p.seuil.domaine_turpe) for p in d.montee] == [(2027, "hta"), (2030, "htb1")]
    assert d.montee[0].conso_mwh == pytest.approx(60_000)
    assert d.montee[1].acheminement.total_eur == pytest.approx(d.acheminement.total_eur)
    sortie = formater_essentiel(d)
    assert "Montée en charge : 2027 : 10 MW → HTA" in sortie
    assert "juge ce calendrier" in formater_diagnostic(d)


@avec_dbt
def test_both_sides_of_each_threshold_are_shown(medallion_db: Path) -> None:
    d = lire_diagnostic(
        territoire("69123", "Lyon"), puissance_mw=12, conso_mwh=70_000, database=medallion_db
    )

    vingt, quarante = d.franchissements
    assert (vingt.apres.puissance_mw, quarante.apres.puissance_mw) == (20, 40)
    # À 20 MW seul le gestionnaire change ; à 40 MW, le domaine et l'acheminement
    assert vingt.acheminement_avant.total_eur == vingt.acheminement_apres.total_eur
    assert (quarante.avant.domaine_turpe, quarante.apres.domaine_turpe) == ("hta", "htb1")
    assert quarante.acheminement_avant.total_eur != quarante.acheminement_apres.total_eur
    assert "Seuil indicatif de 40 MW" in formater_diagnostic(d)
    assert len(essentiel_en_dict(d)["franchissements"]) == 2


@avec_dbt
def test_small_project_is_not_concerned_by_thresholds(medallion_db: Path) -> None:
    d = lire_diagnostic(territoire("69123"), puissance_mw=0.5, database=medallion_db)

    assert d.franchissements == []


@avec_dbt
@pytest.mark.parametrize("puissance_mw", [12, 45])
def test_flat_load_is_subscribed_at_its_level(medallion_db: Path, puissance_mw: int) -> None:
    kw = puissance_mw * 1000
    d = lire_diagnostic(territoire("69123"), courbe=courbe_annuelle(kw, kw), database=medallion_db)

    assert set(d.souscription.puissances_kw.values()) == {kw}
    assert d.souscription.economie_eur == pytest.approx(0, abs=1)


@avec_dbt
def test_seasonal_load_saves_on_the_subscribed_power(medallion_db: Path) -> None:
    d = lire_diagnostic(
        territoire("69123"), courbe=courbe_annuelle(4000, 12000), database=medallion_db
    )

    puissances = list(d.souscription.puissances_kw.values())
    assert puissances == sorted(puissances)
    assert puissances[0] == 4000
    assert puissances[-1] == 12000
    assert d.souscription.economie_eur > 0
    assert "Puissance à souscrire : pointe 4 000 kW" in formater_essentiel(d).replace(" ", " ")


@avec_dbt
def test_short_curve_gives_no_subscribed_power(medallion_db: Path) -> None:
    d = lire_diagnostic(
        territoire("69123"), courbe=courbe_annuelle(5000, 5000, jours=30), database=medallion_db
    )

    assert d.souscription is None
    assert "Puissance à souscrire : non disponible" in formater_essentiel(d)
