from __future__ import annotations

import logging
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import httpx

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError, RetryableStatusError
from ingestion.extract_sismique import contient
from ingestion.zones_activite import _distance_segment, _plan

logger = logging.getLogger(__name__)

COUCHE_ZONES = "zone-urba"
COUCHE_SERVITUDES = "assiette-sup-s"
# Servitudes d'utilité publique : PM1 couvre les plans naturels et miniers, PM3 les technologiques
CATEGORIES = {"PM1": "naturel", "PM3": "technologique"}
TYPES_PLAN = {"PPRN": "naturel", "PPRM": "naturel", "PPRT": "technologique"}
# Demi-côté de la boîte où l'on cherche les plans publiés autour de l'adresse
DEMI_COTE_DEGRES = 0.05
# Un site de plusieurs hectares déborde du point géocodé : plus près, le plan reste à vérifier
MARGE_M = 250
# Une seule tentative : `essentiel` doit rester rapide, et sans réponse la règle à la commune suffit
DELAI_S = 6.0

LIBELLES_ZONE = {
    "U": "zone urbaine",
    "AU": "zone à urbaniser",
    "AUc": "zone à urbaniser ouverte à la construction",
    "AUs": "zone à urbaniser encore fermée à la construction",
    "A": "zone agricole",
    "N": "zone naturelle ou forestière",
}
ZONES_FERMEES = ("A", "N", "AUs")


class UrbanismeError(ExtractionError):
    pass


@dataclass(frozen=True, slots=True)
class ZoneUrbanisme:
    libelle: str
    type_zone: str

    # Les sous-types (Ah, Nd…) suivent la règle de leur zone
    @property
    def famille(self) -> str:
        return self.type_zone if self.type_zone.startswith(("U", "AU")) else self.type_zone[:1]

    @property
    def est_fermee(self) -> bool:
        return self.famille in ZONES_FERMEES

    @property
    def description(self) -> str:
        nom = LIBELLES_ZONE.get(self.famille, "zone")
        return f"{nom} ({self.libelle})" if self.libelle else nom


@dataclass(frozen=True, slots=True)
class PerimetrePlan:
    nom: str
    # `naturel` (minier compris) ou `technologique`
    famille: str
    # 0 : l'adresse est dans le périmètre
    distance_m: float


@dataclass(frozen=True, slots=True)
class Urbanisme:
    # `None` : zonage non lu ; liste vide : aucun zonage publié à cette adresse
    zones: list[ZoneUrbanisme] | None
    # Plans publiés autour de l'adresse, communes voisines comprises, du plus proche au plus loin
    perimetres: list[PerimetrePlan]
    # Familles de plans dont la lecture a réussi
    familles_lues: tuple[str, ...]

    @property
    def touches(self) -> list[PerimetrePlan]:
        return [p for p in self.perimetres if p.distance_m <= MARGE_M]


_MOTS_GENERIQUES = frozenset(
    """
    ppr pprn pprni pprnp pprnl pprl ppri pprif pprt pprm pprmt plan plans prevention risque risques
    naturel naturels previsible previsibles inondation inondations submersion marine mouvement
    mouvements mvt terrain terrains retrait gonflement argile incendie incendies foret forets feu
    feux cavite cavites souterraine souterraines carriere carrieres ancienne anciennes technologique
    technologiques minier miniers commune communes secteur vallee bassin agglomeration revision
    revise modification partielle approuve etablissement societe site sup ass des les sur pour par
    une aux
    """.split()  # noqa: SIM905
)
_ALEAS = {
    "inondation": r"ppri\b|ppr[nl]i\b|pprl\b|inondation|submersion|crue|littora",
    "mouvement": r"pprmt|mouvement|\bmvt\b|\bmt\b|argile|cavite|falaise|glissement",
    "incendie": r"pprif|incendie|\bfeux?\b",
}


def _normaliser(texte: str) -> str:
    sans_accent = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]+", " ", sans_accent.lower())


def _mots(texte: str) -> set[str]:
    return {m for m in _normaliser(texte).split() if len(m) > 2 and m not in _MOTS_GENERIQUES}


def _aleas(texte: str) -> set[str]:
    return {a for a, motif in _ALEAS.items() if re.search(motif, _normaliser(texte))}


# Un plan qui vise deux aléas n'est pas reconnu si la source n'en publie qu'un
def _se_correspondent(libelle: str, risques: str, publie: str) -> bool:
    mots = _mots(libelle)
    declares, publies = _aleas(f"{libelle} {risques}"), _aleas(publie)
    return bool(mots) and mots <= _mots(publie) and (not publies or declares <= publies)


# La source ne publie pas tous les plans et ne donne pas leur code GASPAR : être « hors périmètre »
# ne se dit que si chaque plan de la commune y est reconnu par son nom, chacun par un plan distinct
def plans_tous_publies(plans: list[tuple[str, str, str]], urbanisme: Urbanisme) -> bool:
    candidats = []
    for type_plan, libelle, risques in plans:
        famille = TYPES_PLAN.get(type_plan)
        if famille not in urbanisme.familles_lues:
            return False
        candidats.append(
            [
                k
                for k, p in enumerate(urbanisme.perimetres)
                if p.famille == famille and _se_correspondent(libelle, risques, p.nom)
            ]
        )

    def associer(restants: list[list[int]], pris: frozenset[int]) -> bool:
        if not restants:
            return True
        return any(associer(restants[1:], pris | {k}) for k in restants[0] if k not in pris)

    return associer(sorted(candidats, key=len), frozenset())


def _features(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ValueError("reponse inattendue")
    return payload.get("features") or []


def lire_zonage(payload: Any) -> list[ZoneUrbanisme]:
    zones = []
    for feature in _features(payload):
        proprietes = feature.get("properties") or {}
        if type_zone := proprietes.get("typezone"):
            zone = ZoneUrbanisme(str(proprietes.get("libelle") or ""), str(type_zone))
            # Un même zonage est parfois publié deux fois
            if zone not in zones:
                zones.append(zone)
    return zones


def lire_perimetres(
    payload: Any, famille: str, *, latitude: float, longitude: float
) -> list[PerimetrePlan]:
    distances: dict[str, float] = {}
    for feature in _features(payload):
        geometrie = feature.get("geometry") or {}
        coordonnees = geometrie.get("coordinates") or []
        polygones = [coordonnees] if geometrie.get("type") == "Polygon" else coordonnees
        if geometrie.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        if contient(polygones, longitude, latitude):
            km = 0.0
        else:
            km = min(
                _distance_segment(
                    _plan(a[0], a[1], longitude, latitude), _plan(b[0], b[1], longitude, latitude)
                )
                for anneaux in polygones
                for anneau in anneaux
                for a, b in pairwise(anneau)
            )
        nom = (feature.get("properties") or {}).get("nomsuplitt") or "plan sans nom"
        distances[nom] = min(distances.get(nom, km * 1000), km * 1000)
    return [PerimetrePlan(nom, famille, m) for nom, m in distances.items()]


def lire_urbanisme(
    *,
    latitude: float,
    longitude: float,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> Urbanisme:
    reglages = settings or get_settings()
    proprietaire = client is None
    http = client or httpx.Client(
        base_url=reglages.apicarto_gpu_base_url,
        timeout=min(DELAI_S, reglages.http_timeout_seconds),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )
    d = DEMI_COTE_DEGRES
    est, ouest, nord, sud = longitude + d, longitude - d, latitude + d, latitude - d
    point = f'{{"type":"Point","coordinates":[{longitude},{latitude}]}}'
    boite = (
        '{"type":"Polygon","coordinates":'
        f"[[[{ouest},{sud}],[{est},{sud}],[{est},{nord}],[{ouest},{nord}],[{ouest},{sud}]]]}}"
    )

    def zonage() -> list[ZoneUrbanisme]:
        return lire_zonage(_verifier(http.get(COUCHE_ZONES, params={"geom": point})).json())

    def perimetres(categorie: str) -> list[PerimetrePlan]:
        params = {"geom": boite, "categorie": categorie}
        return lire_perimetres(
            _verifier(http.get(COUCHE_SERVITUDES, params=params)).json(),
            CATEGORIES[categorie],
            latitude=latitude,
            longitude=longitude,
        )

    echecs: list[str] = []

    def resultat(futur: Any, nom: str) -> Any:
        try:
            return futur.result()
        except (httpx.HTTPError, RetryableStatusError, ValueError, TypeError, IndexError) as error:
            echecs.append(f"{nom} : {type(error).__name__} {error}")
            return None

    try:
        with ThreadPoolExecutor(len(CATEGORIES) + 1) as executeur:
            futur_zones = executeur.submit(zonage)
            futurs = {c: executeur.submit(perimetres, c) for c in CATEGORIES}
            zones = resultat(futur_zones, COUCHE_ZONES)
            lus = {CATEGORIES[c]: resultat(f, c) for c, f in futurs.items()}
    finally:
        if proprietaire:
            http.close()
    if zones is None and all(p is None for p in lus.values()):
        raise UrbanismeError(" ; ".join(echecs))
    for echec in echecs:
        logger.warning("urbanisme lu en partie : %s", echec)
    trouves = [p for liste in lus.values() for p in liste or []]
    return Urbanisme(
        zones=zones,
        perimetres=sorted(trouves, key=lambda p: (p.distance_m, p.nom)),
        familles_lues=tuple(f for f, liste in lus.items() if liste is not None),
    )
