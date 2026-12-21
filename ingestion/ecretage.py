from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from ingestion.config import Settings, get_settings
from ingestion.courbe import Courbe
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT, RetryableStatusError
from ingestion.solaire import PERTES_PCT, SolaireError

# Réductions de pointe examinées
REDUCTIONS = (0.10, 0.20)
# Au-delà d'un jour à pleine puissance, ce n'est plus une pointe mais un talon de consommation
HEURES_STOCKAGE_MAX = 24
# Dernière année d'ensoleillement complète servie par PVGIS 5.3, non bissextile
ANNEE_METEO = 2023


@dataclass(frozen=True, slots=True)
class Ecretage:
    reduction: float
    pointe_visee_kw: float
    puissance_batterie_kw: float
    # Énergie utile, pertes non comptées (un minimum) ; `None` si la pointe dure trop longtemps
    capacite_kwh: float | None


@dataclass(frozen=True, slots=True)
class SolaireCourbe:
    puissance_kwc: float
    production_mwh: float
    pointe_kw: float
    pointe_nette_kw: float
    # Stockage nécessaire après déduction de la production
    ecretage: list[Ecretage]


def _puissances(courbe: Courbe) -> list[tuple[datetime, float]]:
    return [(instant, kwh * 60 / courbe.pas_minutes) for instant, kwh in courbe.points]


# La batterie, pleine au départ, fournit ce qui dépasse le seuil et se recharge sous le seuil :
# la capacité nécessaire est le plus grand déficit atteint
def ecreter(puissances: Iterable[tuple[datetime, float]], pas_heures: float) -> list[Ecretage]:
    kws = [kw for _, kw in puissances]
    pointe = max(kws)
    resultat = []
    for reduction in REDUCTIONS:
        seuil = pointe * (1 - reduction)
        deficit = capacite = 0.0
        for kw in kws:
            deficit = max(0.0, deficit + (kw - seuil) * pas_heures)
            capacite = max(capacite, deficit)
        puissance = pointe - seuil
        trop_long = capacite > puissance * HEURES_STOCKAGE_MAX
        resultat.append(Ecretage(reduction, seuil, puissance, None if trop_long else capacite))
    return resultat


def ecreter_courbe(courbe: Courbe) -> list[Ecretage]:
    return ecreter(_puissances(courbe), courbe.pas_minutes / 60)


def _cle(instant: datetime) -> tuple[int, int, int]:
    utc = instant.astimezone(UTC)
    # L'année d'ensoleillement n'a pas de 29 février
    jour = 28 if (utc.month, utc.day) == (2, 29) else utc.day
    return utc.month, jour, utc.hour


# Production horaire d'une toiture ou d'un champ de `puissance_kwc`, en kW, année PVGIS
def lire_production_pvgis(
    *,
    latitude: float,
    longitude: float,
    puissance_kwc: float,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> dict[tuple[int, int, int], float]:
    reglages = settings or get_settings()
    params = {
        "lat": latitude,
        "lon": longitude,
        "startyear": ANNEE_METEO,
        "endyear": ANNEE_METEO,
        "pvcalculation": 1,
        "peakpower": puissance_kwc,
        "loss": PERTES_PCT,
        "optimalangles": 1,
        "outputformat": "json",
    }
    proprietaire = client is None
    http = client or httpx.Client(
        timeout=reglages.http_timeout_seconds,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )
    try:
        url = reglages.pvgis_url.replace("PVcalc", "seriescalc")
        reponse = _retrying(reglages)(lambda: _verifier(http.get(url, params=params)))
        horaires = json.loads(reponse.content)["outputs"]["hourly"]
        production = {
            _cle(datetime.strptime(h["time"], "%Y%m%d:%H%M").replace(tzinfo=UTC)): h["P"] / 1000
            for h in horaires
        }
    except (httpx.HTTPError, RetryableStatusError, ValueError, KeyError, TypeError) as error:
        raise SolaireError(f"PVGIS : {type(error).__name__} {error}") from error
    finally:
        if proprietaire:
            http.close()
    if not production:
        raise SolaireError("PVGIS : série horaire vide")
    return production


def avec_solaire(
    courbe: Courbe, production: dict[tuple[int, int, int], float], puissance_kwc: float
) -> SolaireCourbe:
    pas = courbe.pas_minutes / 60
    brutes = _puissances(courbe)
    solaire = [production.get(_cle(instant), 0.0) for instant, _ in brutes]
    nettes = [(instant, kw - pv) for (instant, kw), pv in zip(brutes, solaire, strict=True)]
    return SolaireCourbe(
        puissance_kwc=puissance_kwc,
        production_mwh=sum(solaire) * pas * 365 / courbe.nb_jours / 1000,
        pointe_kw=courbe.puissance_max_kw,
        pointe_nette_kw=max(0.0, max(kw for _, kw in nettes)),
        ecretage=ecreter(nettes, pas),
    )
