from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import httpx

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError, RetryableStatusError
from ingestion.zones_activite import _distance_segment, _plan

JEUX = {"reseau-souterrain-hta": False, "reseau-hta": True}
RAYON_HTA_M = 3000
# Les segments sont courts : les 100 plus proches contiennent toujours le point le plus proche
NB_SEGMENTS = 100
DELAI_S = 6.0


class ReseauHtaError(ExtractionError):
    pass


@dataclass(frozen=True, slots=True)
class ReseauHta:
    # À vol d'oiseau ; `None` : aucune ligne d'Enedis à moins de `RAYON_HTA_M`
    distance_m: float | None
    est_aerien: bool = False


def _distance_m(ligne: dict[str, Any], latitude: float, longitude: float) -> float:
    geometrie = ligne["geometry"]
    if isinstance(geometrie, str):
        geometrie = json.loads(geometrie)
    traces = geometrie["coordinates"]
    if geometrie["type"] == "LineString":
        traces = [traces]
    return 1000 * min(
        _distance_segment(
            _plan(a[0], a[1], longitude, latitude), _plan(b[0], b[1], longitude, latitude)
        )
        for trace in traces
        for a, b in pairwise(trace)
    )


def lire_reseau_hta(
    *,
    latitude: float,
    longitude: float,
    settings: Settings | None = None,
) -> ReseauHta:
    reglages = settings or get_settings()
    params = {
        "geo_distance": f"{longitude},{latitude},{RAYON_HTA_M}",
        "sort": f"_geo_distance:{longitude}:{latitude}",
        "size": NB_SEGMENTS,
        "select": "geometry",
    }

    def lire(jeu: str) -> list[dict[str, Any]]:
        return _verifier(http.get(f"{jeu}/lines", params=params)).json()["results"]

    # Les deux jeux sont nécessaires : sans l'un, la distance pourrait être surestimée
    try:
        with (
            httpx.Client(
                base_url=reglages.enedis_base_url,
                timeout=min(DELAI_S, reglages.http_timeout_seconds),
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
            ) as http,
            ThreadPoolExecutor(len(JEUX)) as executeur,
        ):
            lus = dict(zip(JEUX, executeur.map(lire, JEUX), strict=True))
        lignes = [
            (_distance_m(ligne, latitude, longitude), JEUX[jeu])
            for jeu, trouvees in lus.items()
            for ligne in trouvees
        ]
    except (httpx.HTTPError, RetryableStatusError, ValueError, TypeError, LookupError) as error:
        raise ReseauHtaError(f"lignes HTA d'Enedis : {type(error).__name__} {error}") from error
    if not lignes:
        return ReseauHta(None)
    return ReseauHta(*min(lignes, key=lambda x: x[0]))
