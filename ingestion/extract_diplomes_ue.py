from __future__ import annotations

import csv
import io
import logging
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

import httpx

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import USER_AGENT, ExtractionError

logger = logging.getLogger(__name__)

# Chaque pays compte ses diplômés parmi d'autres âges : une part se lit face à son pays seulement
POPULATIONS = {
    "ES": "habitants de 15 ans et plus",
    "IT": "habitants de 9 ans et plus",
    "NL": "habitants de 15 à 75 ans",
}
# Une liste tronquée passerait inaperçue : chaque pays compte au moins ce nombre de communes
COMMUNES_ATTENDUES = {"ES": 8_000, "IT": 7_800, "NL": 330}


class DiplomesUeError(ExtractionError):
    pass


def _ligne(pays: str, code: str, annee: str, diplomes: float, population: float) -> dict[str, Any]:
    return {
        "pays": pays,
        "code_commune": code,
        "annee": annee,
        "population_reference": POPULATIONS[pays],
        "nb_diplomes": diplomes,
        "nb_habitants": population,
    }


# Recensement de 2021 de l'INE. Commune vide : l'Espagne entière. Les moins de 15 ans, « No
# aplicable », sortent du dénominateur
def lire_espagne(contenu: bytes) -> list[dict[str, Any]]:
    niveaux: dict[str, dict[str, float]] = defaultdict(dict)
    lecteur = csv.reader(io.StringIO(contenu.decode("utf-8-sig")), delimiter=";")
    next(lecteur, None)
    for nationalite, _, commune, sexe, niveau, _, total in lecteur:
        if nationalite == "TOTAL" and sexe == "Ambos sexos" and total.strip():
            code = commune[:5] or "ES"
            niveaux[code][niveau.split(" (")[0]] = float(total.replace(".", ""))
    return [
        _ligne("ES", code, "2021", n["Educación Superior"], n["TOTAL"] - n.get("No aplicable", 0))
        for code, n in niveaux.items()
        if "Educación Superior" in n and "TOTAL" in n
    ]


# Supérieur = `BL` (premier cycle) + `ML_RDD` (master et doctorat réunis). Un niveau absent vaut
# zéro : la somme des niveaux publiés redonne le total
def lire_italie(contenu: bytes) -> list[dict[str, Any]]:
    niveaux: dict[str, dict[str, float]] = defaultdict(dict)
    annee = ""
    for ligne in csv.DictReader(io.StringIO(contenu.decode("utf-8-sig"))):
        code = ligne["REF_AREA"]
        if code == "IT" or (len(code) == 6 and code.isdigit()):
            annee = ligne["TIME_PERIOD"]
            niveaux[code][ligne["EDU_ATTAIN"]] = float(ligne["OBS_VALUE"])
    return [
        _ligne("IT", code, annee, n.get("BL", 0) + n.get("ML_RDD", 0), n["ALL"])
        for code, n in niveaux.items()
        if n.get("ALL")
    ]


# CBS : trois niveaux dont la somme fait la population ; `NL01` est le pays entier
SUPERIEUR_CBS = "2018790"


def lire_pays_bas(observations: Iterable[dict[str, Any]], annee: str) -> list[dict[str, Any]]:
    niveaux: dict[str, dict[str, float]] = defaultdict(dict)
    for o in observations:
        if o["Value"] is not None:
            code = o["WijkenEnBuurten"].strip()
            niveaux["NL" if code == "NL01" else code][o["Opleidingsniveau"]] = o["Value"]
    return [
        _ligne("NL", code, annee, n[SUPERIEUR_CBS], sum(n.values()))
        for code, n in niveaux.items()
        if len(n) == 3
    ]


FILTRE_CBS = (
    "Marges eq 'MW00000' and Measure eq '52052'"
    " and (startswith(WijkenEnBuurten,'GM') or startswith(WijkenEnBuurten,'NL'))"
)


def telecharger_diplomes_ue(*, settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    with httpx.Client(
        timeout=settings.http_timeout_seconds * 5,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    ) as http:

        def lire(url: str, **options: Any) -> httpx.Response:
            def envoyer() -> httpx.Response:
                reponse = http.get(url, **options)
                _verifier(reponse)
                return reponse

            return _retrying(settings)(envoyer)

        lignes = lire_espagne(lire(settings.ine_diplomes_url).content)
        lignes += lire_italie(
            lire(
                settings.istat_diplomes_url,
                headers={"Accept": "application/vnd.sdmx.data+csv;version=1.0.0"},
            ).content
        )
        cbs = settings.cbs_diplomes_url
        annee = lire(f"{cbs}/Properties").json()["TemporalCoverage"]
        page = lire(f"{cbs}/Observations", params={"$filter": FILTRE_CBS}).json()
        observations = page["value"]
        while suite := page.get("@odata.nextLink"):
            page = lire(suite).json()
            observations += page["value"]
        lignes += lire_pays_bas(observations, annee)

    for pays, attendu in COMMUNES_ATTENDUES.items():
        codes = {ligne["code_commune"] for ligne in lignes if ligne["pays"] == pays}
        if len(codes) < attendu or pays not in codes:
            raise DiplomesUeError(f"diplômés {pays} incomplets : {len(codes)} communes")
    logger.info("diplomes ue communes=%d", len(lignes))
    return lignes
