from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from ingestion.comparaison import lignes as lignes_compare
from ingestion.config import Settings
from ingestion.diagnostic import (
    Diagnostic,
    completer_reseau_hta,
    cout_raccordement_court,
    essentiel_en_dict,
    formater_diagnostic,
    ligne_cout_raccordement,
    lire_diagnostic,
    verdict,
)
from ingestion.diagnostic.modeles import BaremeHta
from ingestion.reseau_hta import ReseauHta, ReseauHtaError, lire_reseau_hta
from ingestion.tests.test_diagnostic import territoire
from reporting.carte import verdict_carte

LAT, LON = 45.75, 4.85
REGLAGES = Settings(_env_file=None)
ZFA = BaremeHta("ZFA", "", 6183, 3863, 145, 107, 0.4, "Enedis")
ZFB = BaremeHta("ZFB", "", 7980, 3506, 202, None, 0.4, "Enedis")


def _ligne(d_lon: float) -> dict[str, Any]:
    trace = [[LON + d_lon, LAT - 0.01], [LON + d_lon, LAT + 0.01]]
    return {
        "geometry": json.dumps({"type": "LineString", "coordinates": trace}),
    }


def _repondre(httpx_mock: HTTPXMock, souterrain: list | None, aerien: list) -> None:
    for jeu, lignes in (("reseau-souterrain-hta", souterrain), ("reseau-hta", aerien)):
        url = re.compile(rf".*/datasets/{jeu}/lines.*")
        if lignes is None:
            httpx_mock.add_response(url=url, status_code=503)
        else:
            httpx_mock.add_response(url=url, json={"total": len(lignes), "results": lignes})


def _lire() -> ReseauHta:
    return lire_reseau_hta(latitude=LAT, longitude=LON, settings=REGLAGES)


# La distance se mesure au tracé : les extrémités de la ligne sont à plus d'un kilomètre
def test_distance_au_trace_le_plus_proche(httpx_mock: HTTPXMock) -> None:
    _repondre(httpx_mock, [_ligne(0.005)], [_ligne(-0.001)])
    reseau = _lire()
    assert reseau.distance_m == pytest.approx(78, abs=2)
    assert reseau.est_aerien


def test_aucune_ligne(httpx_mock: HTTPXMock) -> None:
    _repondre(httpx_mock, [], [])
    assert _lire() == ReseauHta(None)


# Un seul des deux jeux surestimerait la distance : la panne est dite
@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_un_jeu_en_panne_suffit_a_ne_rien_dire(httpx_mock: HTTPXMock) -> None:
    _repondre(httpx_mock, None, [_ligne(0.001)])
    with pytest.raises(ReseauHtaError):
        _lire()


def test_bareme_change_au_dela_de_400_m() -> None:
    assert ZFA.cout_eur(100) == pytest.approx((10_046 + 14_500) * 0.6)
    assert ZFA.cout_eur(1000) == pytest.approx((10_046 + 58_000 + 64_200) * 0.6)
    assert ZFB.cout_eur(400) == pytest.approx((11_486 + 80_800) * 0.6)
    assert ZFB.cout_eur(401) is None


def _lyon(medallion_db: Path, puissance: float, commune: str = "69123", **lieu: Any) -> Diagnostic:
    return lire_diagnostic(
        territoire(commune, **lieu), puissance_mw=puissance, database=medallion_db
    )


def test_projet_en_hta(medallion_db: Path) -> None:
    lyon = _lyon(medallion_db, 12)
    assert "réseau d'Enedis non consulté" in (ligne_cout_raccordement(lyon) or "")

    pres = replace(lyon, reseau_hta=ReseauHta(100.0))
    # ZFA : 14 728 €, ZFB : 19 012 €
    texte = ligne_cout_raccordement(pres) or ""
    assert "ligne HTA souterraine d'Enedis à 100 m" in texte and "au moins" in texte
    assert [round(cout or 0) for _, cout in pres.couts_extension] == [14_728, 19_012]
    raccordement = next(c for c in verdict(pres) if c.nom == "Raccordement")
    assert "à 100 m" in raccordement.detail and raccordement.etat == "ok"
    assert "Coût du raccordement : au moins" in formater_diagnostic(pres)
    assert essentiel_en_dict(pres)["cout_raccordement"]["extension_eur_ht"]["ZFA"] == (
        pytest.approx(14_727.6)
    )

    assert "à 100 m" in verdict_carte(pres)["cout_raccordement"]
    loin = replace(lyon, reseau_hta=ReseauHta(1000.0, True))
    assert "ou sur devis dans une grande agglomération" in (ligne_cout_raccordement(loin) or "")
    valeurs = next(x for x in lignes_compare([pres, loin]) if x.indicateur.startswith("Coût de r"))
    assert valeurs.valeurs[0] != valeurs.valeurs[1]


# Des lignes d'Enedis traversent Grenoble, que dessert une entreprise locale : pas de prix
@pytest.mark.parametrize("champs", [{"reseau_hta": ReseauHta(None)}, {"entreprises_commune": None}])
def test_entreprise_locale_sans_prix(medallion_db: Path, champs: dict[str, Any]) -> None:
    d = replace(_lyon(medallion_db, 12), **{"reseau_hta": ReseauHta(300.0), **champs})
    texte = ligne_cout_raccordement(d) or ""
    assert "entreprise locale de distribution" in texte and "€" not in texte
    assert "€" not in cout_raccordement_court(d)


# À forte puissance, la ligne voisine peut manquer de capacité : le prix au kilomètre le dit
def test_depart_du_poste_source_au_dela_de_500_kw(medallion_db: Path) -> None:
    for puissance, dit in ((0.4, False), (12, True)):
        d = replace(_lyon(medallion_db, puissance), reseau_hta=ReseauHta(100.0))
        assert ("poste source, environ" in (ligne_cout_raccordement(d) or "")) is dit
        assert ("poste source, environ" in cout_raccordement_court(d)) is dit


def test_corse_et_basse_tension_ne_sont_pas_chiffrees(medallion_db: Path) -> None:
    corse = _lyon(medallion_db, 12, "2A004")
    assert corse.bareme_hta == []
    assert "seule l'étude" in (ligne_cout_raccordement(corse) or "")
    assert completer_reseau_hta(corse) is corse
    basse_tension = _lyon(medallion_db, 0.1)
    assert ligne_cout_raccordement(basse_tension) is None
    assert verdict_carte(basse_tension)["cout_raccordement"] is None


# Quote-part de Dunkerque : 13 060 €/MW en 63 ou 90 kV, seulement près de la zone
def test_projet_en_htb(medallion_db: Path) -> None:
    pres = _lyon(medallion_db, 45, latitude=51.03, longitude=2.37)
    assert pres.quote_part is not None and pres.quote_part.zone == "Dunkerque"
    texte = ligne_cout_raccordement(pres) or ""
    assert "13 060 €/MW" in texte.replace("\u202f", " ").replace("\xa0", " ")
    assert "seulement si" in texte and "s'y ajoutent" in texte
    assert "quote-part Dunkerque" in cout_raccordement_court(pres)
    raccordement = next(c for c in verdict(pres) if c.nom == "Raccordement")
    assert "Quote-part Dunkerque" in raccordement.detail and raccordement.etat == "attention"

    lyon = _lyon(medallion_db, 45)
    assert lyon.quote_part is None
    assert "RTE ne publie pas de barème" in (ligne_cout_raccordement(lyon) or "")


def test_panne_et_adresse_imprecise(medallion_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ingestion.diagnostic import completer

    def en_panne(**_: Any) -> None:
        raise ReseauHtaError("coupure")

    monkeypatch.setattr(completer, "lire_reseau_hta", en_panne)
    lyon = _lyon(medallion_db, 12)
    assert "injoignable" in (ligne_cout_raccordement(completer_reseau_hta(lyon)) or "")
    commune = replace(lyon, territoire=replace(lyon.territoire, precision="municipality"))
    assert "commune seulement" in (ligne_cout_raccordement(completer_reseau_hta(commune)) or "")
