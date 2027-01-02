from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from statistics import mean
from typing import Any

import duckdb
import pytest
from pytest_httpx import HTTPXMock

from ingestion import cli
from ingestion.config import Settings
from ingestion.diagnostic import formater_diagnostic, lire_diagnostic
from ingestion.extract_eurostat import (
    FISCALITES,
    TRANCHES,
    EurostatResponseError,
    aplatir_json_stat,
)
from ingestion.tests.medallion import (
    DBT_BIN,
    PRIX_IB_DEPART,
    PRIX_IB_PAS,
    PRIX_ID,
    PRIX_IE,
    TAXES_IB,
    semestres,
)
from ingestion.tests.test_diagnostic import territoire
from reporting.implantation import generer_rapport_implantation

EUROSTAT_URL = "https://eurostat.test/api"

# Prix HTVA synthétiques de la tranche IB, du plus ancien au plus récent
PRIX_IB = [PRIX_IB_DEPART + PRIX_IB_PAS * i for i in range(20)]


# Cube JSON-stat minimal : 2 tranches, 2 fiscalités, 2 semestres (8 cellules)
def cube(valeurs: dict[str, float], statuts: dict[str, str] | None = None) -> dict[str, Any]:
    dimension = {
        "freq": {"category": {"index": {"S": 0}, "label": {"S": "Semestriel"}}},
        "nrg_cons": {
            "category": {
                "index": {"MWH20-499": 0, "MWH_LT20": 1},
                "label": {"MWH20-499": "tranche IB", "MWH_LT20": "tranche IA"},
            }
        },
        "tax": {"category": {"index": {"X_TAX": 0, "X_VAT": 1}, "label": {}}},
        "time": {"category": {"index": {"2025-S2": 0, "2026-S1": 1}, "label": {}}},
    }
    return {
        "id": ["freq", "nrg_cons", "tax", "time"],
        "size": [1, 2, 2, 2],
        "dimension": dimension,
        "value": valeurs,
        "status": statuts or {},
    }


def test_json_stat_cube_is_flattened_by_position() -> None:
    # Position = ((tranche * 2) + fiscalite) * 2 + semestre ; la cellule 6 n'est pas publiée
    records = aplatir_json_stat(
        cube({"0": 0.18, "1": 0.17, "3": 0.20, "7": 0.25}, statuts={"7": "p"})
    )
    assert records == [
        {"pays": None, "semestre": "2025-S2", "tranche": "MWH20-499", "fiscalite": "X_TAX",
         "libelle_tranche": "tranche IB", "statut": None, "prix_eur_kwh": 0.18},
        {"pays": None, "semestre": "2026-S1", "tranche": "MWH20-499", "fiscalite": "X_TAX",
         "libelle_tranche": "tranche IB", "statut": None, "prix_eur_kwh": 0.17},
        {"pays": None, "semestre": "2026-S1", "tranche": "MWH20-499", "fiscalite": "X_VAT",
         "libelle_tranche": "tranche IB", "statut": None, "prix_eur_kwh": 0.20},
        {"pays": None, "semestre": "2026-S1", "tranche": "MWH_LT20", "fiscalite": "X_VAT",
         "libelle_tranche": "tranche IA", "statut": "p", "prix_eur_kwh": 0.25},
    ]  # fmt: skip
    # Une taille qui ne suit pas ses dimensions décalerait chaque prix
    with pytest.raises(EurostatResponseError):
        aplatir_json_stat({**cube({"0": 0.18}), "size": [1, 2, 2, 3]})


dbt_requis = pytest.mark.skipif(DBT_BIN is None, reason="dbt non installé (uv sync --group dbt)")


# Interpolation linéaire entre rangs, comme `quantile_cont` de DuckDB
def quantile_cont(valeurs: list[float], q: float) -> float:
    tries = sorted(valeurs)
    position = q * (len(tries) - 1)
    bas = int(position)
    haut = min(bas + 1, len(tries) - 1)
    return tries[bas] + (tries[haut] - tries[bas]) * (position - bas)


def _une_ligne(medallion_db: Path, sql: str) -> tuple[Any, ...]:
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        ligne = connection.execute(sql).fetchone()
    assert ligne is not None
    return ligne


@dbt_requis
def test_tranche_summary_reads_last_twelve_months_and_history(medallion_db: Path) -> None:
    ligne = _une_ligne(
        medallion_db,
        "SELECT code_tranche, dernier_semestre, prix_reference_eur_kwh, taxes_reference_eur_kwh,"
        " prix_moyen_5_ans_eur_kwh, prix_min_eur_kwh, semestre_min, prix_max_eur_kwh,"
        " semestre_max FROM gold.fct_prix_entreprise_tranche WHERE tranche = 'MWH20-499'",
    )
    code, dernier, reference, taxes, cinq_ans, minimum, sem_min, maximum, sem_max = ligne
    assert (code, dernier, sem_min, sem_max) == ("IB", "2025-S2", "2016-S1", "2025-S2")
    assert reference == pytest.approx((PRIX_IB[18] + PRIX_IB[19]) / 2)
    assert taxes == pytest.approx(TAXES_IB)
    assert cinq_ans == pytest.approx(sum(PRIX_IB[10:]) / 10)
    assert (minimum, maximum) == (pytest.approx(PRIX_IB[0]), pytest.approx(PRIX_IB[19]))


# Semestres des tranches synthétiques ID et IE (2006-S1 à 2025-S2)
SEMESTRES_LONGS = semestres(2006, 2025)
TRANCHES_LONGUES = {"MWH2000-19999": PRIX_ID, "MWH20000-69999": PRIX_IE}


# Recalcul indépendant de `fct_prix_entreprise_eventails`, série sans trou
def eventails_attendus(
    prix: list[float], *, nb_variations_min: int = 4, nb_erreurs_min: int = 10
) -> tuple[dict[tuple[int, int], tuple[float, ...]], dict[tuple[int, int], float]]:
    n = len(prix)
    central: dict[tuple[int, int], float] = {}
    realise: dict[tuple[int, int], float] = {}
    for t in range(n):
        reference = mean(prix[max(0, t - 1) : t + 1])
        for h in (1, 2, 3):
            pas = 2 * h
            variations = [prix[s + pas] / prix[s] for s in range(n) if s + pas <= t]
            if len(variations) >= nb_variations_min:
                central[t, h] = reference * quantile_cont(variations, 0.5)
            if t + pas < n:
                realise[t, h] = (prix[t + pas - 1] + prix[t + pas]) / 2
    eventails = {}
    for (t, h), centre in central.items():
        reference = mean(prix[max(0, t - 1) : t + 1])
        erreurs = [
            realise[u, h] / central[u, h]
            for u in range(n)
            if u + 2 * h <= t and (u, h) in central and (u, h) in realise
        ]
        if len(erreurs) >= nb_erreurs_min:
            bas, milieu, haut = (centre * quantile_cont(erreurs, q) for q in (0.1, 0.5, 0.9))
            eventails[t, h] = (min(bas, reference), milieu, max(haut, reference), len(erreurs))
    return eventails, realise


# Recalcul indépendant de `fct_prix_entreprise_calibration`
def calibration_attendue(prix: list[float]) -> dict[str, Any]:
    eventails, realise = eventails_attendus(prix)
    periodes = []
    for t in range(len(prix)):
        cles = [(t, h) for h in (1, 2, 3) if (t, h) in eventails and (t, h) in realise]
        if len(cles) == 3:
            bas = mean(eventails[c][0] for c in cles)
            haut = mean(eventails[c][2] for c in cles)
            periodes.append((t, bas, haut, mean(realise[c] for c in cles)))
    return {
        "nb_periodes_controlees": len(periodes),
        "nb_dans_eventail": sum(bas <= r <= haut for _, bas, haut, r in periodes),
        "nb_au_dessus": sum(r > haut for _, _, haut, r in periodes),
        "nb_en_dessous": sum(r < bas for _, bas, _, r in periodes),
        "premiere_origine_controlee": SEMESTRES_LONGS[periodes[0][0]],
        "derniere_origine_controlee": SEMESTRES_LONGS[periodes[-1][0]],
    }


# Chaque éventail, à chaque origine, n'utilise que ce qui était connu à cette date
@dbt_requis
@pytest.mark.parametrize("tranche", sorted(TRANCHES_LONGUES))
def test_every_past_fan_matches_an_independent_computation(
    medallion_db: Path, tranche: str
) -> None:
    attendus, _ = eventails_attendus(TRANCHES_LONGUES[tranche])
    with duckdb.connect(str(medallion_db), read_only=True) as connection:
        lignes = connection.execute(
            "SELECT semestre_origine, horizon_annees, prix_bas_eur_kwh, prix_central_eur_kwh,"
            " prix_haut_eur_kwh, nb_erreurs_observees FROM gold.fct_prix_entreprise_eventails"
            " WHERE tranche = $tranche AND prix_bas_eur_kwh IS NOT NULL",
            {"tranche": tranche},
        ).fetchall()
        trois_ans = connection.execute(
            "SELECT prix_3_ans_bas_eur_kwh, prix_3_ans_central_eur_kwh, prix_3_ans_haut_eur_kwh"
            " FROM gold.fct_prix_entreprise_tranche WHERE tranche = $tranche",
            {"tranche": tranche},
        ).fetchone()
    obtenus = {
        (SEMESTRES_LONGS.index(semestre), horizon): valeurs
        for semestre, horizon, *valeurs in lignes
    }
    assert obtenus.keys() == attendus.keys()
    for cle, valeurs in obtenus.items():
        assert tuple(valeurs) == pytest.approx(attendus[cle])
    # Le prix affiché à 3 ans : la moyenne des trois horizons, au dernier semestre
    dernier = len(SEMESTRES_LONGS) - 1
    assert trois_ans == pytest.approx(
        tuple(mean(attendus[dernier, h][k] for h in (1, 2, 3)) for k in range(3))
    )


@dbt_requis
@pytest.mark.parametrize("tranche", sorted(TRANCHES_LONGUES))
def test_calibration_matches_an_independent_backtest(medallion_db: Path, tranche: str) -> None:
    attendu = calibration_attendue(TRANCHES_LONGUES[tranche])
    ligne = _une_ligne(
        medallion_db,
        "SELECT nb_periodes_controlees, nb_dans_eventail, nb_au_dessus, nb_en_dessous,"
        " premiere_origine_controlee, derniere_origine_controlee"
        f" FROM gold.fct_prix_entreprise_calibration WHERE tranche = '{tranche}'",
    )
    assert ligne == tuple(attendu.values())


# IC n'a pas de prix dans la base synthétique : pas de tranche renvoyée
@dbt_requis
@pytest.mark.parametrize(
    ("conso", "code"),
    [(19.9, "IA"), (20, "IB"), (499.9, "IB"), (500, None), (150_000, "IG"), (1e7, "IG")],
)
def test_annual_consumption_selects_its_band(
    medallion_db: Path, conso: float, code: str | None
) -> None:
    diagnostic = lire_diagnostic(territoire("69123"), conso_mwh=conso, database=medallion_db)
    assert diagnostic.conso_mwh == conso
    assert (diagnostic.prix.code_tranche if diagnostic.prix else None) == code


@dbt_requis
def test_price_section_gives_bill_range_and_its_limit(medallion_db: Path) -> None:
    diagnostic = lire_diagnostic(territoire("69123"), conso_mwh=350, database=medallion_db)
    texte = formater_diagnostic(diagnostic)
    assert diagnostic.prix is not None

    bloc = texte[texte.index("4. Prix") : texte.index("5. Carbone")]
    assert "Consommation 350 MWh/an → tranche IB" in bloc
    assert "12 derniers mois (S1 2025 – S2 2025) : 0,1925 €/kWh HTVA" in bloc
    assert "dont 0,0200 €/kWh de taxes non récupérables" in bloc
    # 350 000 kWh à 0,1925 €/kWh = 67 375 €, arrondi à la centaine
    assert "facture d'environ 67 400 € par an" in bloc
    assert "plus bas 0,1000 (S1 2016), plus haut 0,1950 (S2 2025)" in bloc
    # Dix ans d'historique ne fournissent pas 10 erreurs passées à 3 ans
    assert "pas de scénario à 3 ans" in bloc
    assert diagnostic.limites["prix_entreprise"] in bloc


@dbt_requis
def test_report_adds_the_band_price_chart(medallion_db: Path, tmp_path: Path) -> None:
    diagnostic = lire_diagnostic(territoire("69123"), conso_mwh=5_000, database=medallion_db)
    assert diagnostic.prix is not None
    assert diagnostic.prix.prix_3_ans_central_eur_kwh is not None
    reglages = Settings(_env_file=None, duckdb_path=medallion_db)

    chemin = generer_rapport_implantation(
        diagnostic, format="md", settings=reglages, output=tmp_path / "prix.md"
    )
    assert "](prix_graphiques/prix_tranche.png)" in chemin.read_text(encoding="utf-8")
    assert (tmp_path / "prix_graphiques" / "prix_tranche.png").read_bytes()[:4] == b"\x89PNG"

    pdf = generer_rapport_implantation(
        diagnostic, format="pdf", settings=reglages, output=tmp_path / "prix.pdf"
    )
    assert pdf.read_bytes().startswith(b"%PDF")

    # Sans scénario (historique trop court), le graphique garde l'historique seul
    sans_scenario = replace(
        diagnostic,
        prix=lire_diagnostic(territoire("69123"), conso_mwh=200_000, database=medallion_db).prix,
    )
    generer_rapport_implantation(
        sans_scenario, format="md", settings=reglages, output=tmp_path / "ig.md"
    )
    assert (tmp_path / "ig_graphiques" / "prix_tranche.png").exists()


@pytest.mark.parametrize(("saisie", "attendu"), [("350", 350.0), ("1 200,5", 1200.5)])
def test_consumption_option_accepts_french_numbers(saisie: str, attendu: float) -> None:
    args = cli.build_parser().parse_args(["diagnose", "--adresse", "x", "--conso", saisie])
    assert args.conso == attendu
    for refusee in ("0", "-5", "beaucoup"):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(["diagnose", "--adresse", "x", "--conso", refusee])


def test_prix_command_runs_the_ingestion(
    httpx_mock: HTTPXMock, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reglages = settings.model_copy(
        update={"eurostat_base_url": EUROSTAT_URL, "bronze_dir": tmp_path / "bronze"}
    )
    monkeypatch.setattr(cli, "get_settings", lambda: reglages)
    httpx_mock.add_response(json=cube({"3": 0.20}))

    assert cli.main(["prix"]) == 0
    [requete] = httpx_mock.get_requests()
    assert requete.url.path == "/api/statistics/1.0/data/nrg_pc_205"
    assert requete.url.params.get_list("nrg_cons") == list(TRANCHES)
    assert requete.url.params.get_list("tax") == list(FISCALITES)
    assert requete.url.params["geo"] == "FR"


@dbt_requis
def test_sans_conso_le_prix_est_celui_de_la_tranche_ia_sans_facture(medallion_db: Path) -> None:
    diagnostic = lire_diagnostic(territoire("69123"), database=medallion_db)
    assert diagnostic.prix is not None
    assert (diagnostic.prix.code_tranche, diagnostic.prix.est_tranche_par_defaut) == ("IA", True)
    texte = formater_diagnostic(diagnostic)
    bloc = texte[texte.index("4. Prix") : texte.index("5. Carbone")]
    assert "Consommation non précisée → tranche IA (moins de 20 MWh par an)" in bloc
    assert "Préciser la consommation" in bloc
    # Le rapport se lit aussi dans l'application : aucune option de ligne de commande
    assert "--" not in bloc
    assert "12 derniers mois (S1 2025 – S2 2025) : 0,2500 €/kWh HTVA" in bloc
    assert "→ facture" not in bloc
    with pytest.raises(ValueError, match="facture inconnue"):
        diagnostic.prix.facture_eur(0.25)
