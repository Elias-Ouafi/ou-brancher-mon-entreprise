from __future__ import annotations

import itertools
import logging
from collections.abc import Iterator
from typing import Any

import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from ingestion import manifeste
from ingestion.config import Settings, get_settings
from ingestion.extract_odre import (
    RETRYABLE_STATUS_CODES,
    USER_AGENT,
    ExtractionError,
    RetryableStatusError,
)

logger = logging.getLogger(__name__)

DATASET = "nrg_pc_205"
DATA_PATH = f"/statistics/1.0/data/{DATASET}"

TRANCHES: tuple[str, ...] = (
    "MWH_LT20",
    "MWH20-499",
    "MWH500-1999",
    "MWH2000-19999",
    "MWH20000-69999",
    "MWH70000-149999",
    "MWH_GE150000",
)

# `X_TAX` : hors taxes ; `X_VAT` : hors TVA et taxes récupérables
FISCALITES: tuple[str, ...] = ("X_TAX", "X_VAT")

PREMIER_SEMESTRE = "2007-S1"

# Pays de l'UE-27 en codes Eurostat (Grèce : EL) ; l'historique récent suffit au repère
PAYS_UE: tuple[str, ...] = (
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "ES", "FI", "FR", "HR", "HU",
    "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK",
)  # fmt: skip
PREMIER_SEMESTRE_UE = "2024-S1"

SURVIE_DATASET = "bd_hgnace_r"
SURVIE_PATH = f"/statistics/1.0/data/{SURVIE_DATASET}"
# Pays dont la survie par région a été vérifiée (« Pays couverts » de PLAN)
PAYS_SURVIE: tuple[str, ...] = ("AT", "DE", "ES", "IE", "IT", "LU", "NL", "PT")
# Les effectifs, pas le taux publié : il manque là où le code de la région a changé entre la
# création et le constat (Amsterdam, Rotterdam, La Haye, Utrecht)
INDICATEURS_SURVIE: tuple[str, ...] = ("ENT_BRTH_NR", "ENT_SRVL_Y3_NR")
PREMIERE_ANNEE_SURVIE = "2021"


class EurostatResponseError(ExtractionError):
    pass


class EurostatClient:
    def __init__(
        self,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.calls = 0
        self._client = httpx.Client(
            base_url=self.settings.eurostat_base_url,
            timeout=self.settings.http_timeout_seconds,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )
        self._retrying = Retrying(
            stop=stop_after_attempt(self.settings.max_retries),
            wait=wait_exponential(
                multiplier=self.settings.retry_wait_seconds,
                max=max(self.settings.retry_wait_seconds * 30, 1),
            ),
            retry=retry_if_exception_type((httpx.TransportError, RetryableStatusError)),
            reraise=True,
        )

    def close(self) -> None:
        logger.info("eurostat_api_calls=%d", self.calls)
        self._client.close()

    def __enter__(self) -> EurostatClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def fetch_prix_entreprises(self) -> list[dict[str, Any]]:
        params: list[tuple[str, str]] = [
            ("format", "JSON"),
            ("lang", "fr"),
            ("geo", "FR"),
            ("currency", "EUR"),
            ("unit", "KWH"),
            ("sinceTimePeriod", PREMIER_SEMESTRE),
            *(("nrg_cons", tranche) for tranche in TRANCHES),
            *(("tax", fiscalite) for fiscalite in FISCALITES),
        ]
        return aplatir_json_stat(self._get(DATA_PATH, params).json())

    def fetch_prix_entreprises_ue(self) -> list[dict[str, Any]]:
        params: list[tuple[str, str]] = [
            ("format", "JSON"),
            ("lang", "fr"),
            *(("geo", pays) for pays in PAYS_UE),
            ("currency", "EUR"),
            ("unit", "KWH"),
            ("sinceTimePeriod", PREMIER_SEMESTRE_UE),
            *(("nrg_cons", tranche) for tranche in TRANCHES),
            *(("tax", fiscalite) for fiscalite in FISCALITES),
        ]
        return aplatir_json_stat(self._get(DATA_PATH, params).json())

    def fetch_survie_regions(self) -> list[dict[str, Any]]:
        records = []
        for maille in ("country", "nuts3"):
            params: list[tuple[str, str]] = [
                ("format", "JSON"),
                ("lang", "fr"),
                ("geoLevel", maille),
                ("sinceTimePeriod", PREMIERE_ANNEE_SURVIE),
                *(("indic_sbs", indicateur) for indicateur in INDICATEURS_SURVIE),
            ]
            records += aplatir_survie(self._get(SURVIE_PATH, params).json())
        return records

    def _get(self, path: str, params: list[tuple[str, str]]) -> httpx.Response:
        def envoyer() -> httpx.Response:
            self.calls += 1
            response = self._client.get(path, params=params)
            if response.status_code in RETRYABLE_STATUS_CODES:
                raise RetryableStatusError(response.status_code)
            response.raise_for_status()
            manifeste.noter(response)
            return response

        return self._retrying(envoyer)


# Chaque cellule publiée d'un cube JSON-stat : ses codes, leurs libellés, son statut et sa valeur
def _cellules(
    payload: dict[str, Any], attendues: tuple[str, ...]
) -> Iterator[tuple[dict[str, str], dict[str, str | None], str | None, float]]:
    try:
        dimensions: list[str] = payload["id"]
        tailles: list[int] = payload["size"]
        categories = {nom: payload["dimension"][nom]["category"] for nom in dimensions}
        valeurs: dict[str, float] = payload["value"]
    except (KeyError, TypeError) as error:
        raise EurostatResponseError(f"reponse JSON-stat inattendue : {error!r}") from error
    for attendue in attendues:
        if attendue not in dimensions:
            raise EurostatResponseError(f"dimension {attendue!r} absente de la reponse")
    if isinstance(valeurs, list):
        valeurs = {str(i): v for i, v in enumerate(valeurs) if v is not None}
    statuts: dict[str, str] = payload.get("status") or {}

    codes = {nom: sorted(cat["index"], key=cat["index"].get) for nom, cat in categories.items()}
    if [len(codes[d]) for d in dimensions] != tailles:
        raise EurostatResponseError("tailles et dimensions incoherentes")
    for position, combinaison in enumerate(itertools.product(*(codes[d] for d in dimensions))):
        valeur = valeurs.get(str(position))
        if valeur is None:
            continue
        cellule = dict(zip(dimensions, combinaison, strict=True))
        libelles = {nom: categories[nom]["label"].get(c) for nom, c in cellule.items()}
        yield cellule, libelles, statuts.get(str(position)), valeur


def aplatir_json_stat(payload: dict[str, Any]) -> list[dict[str, Any]]:
    records = [
        {
            "pays": cellule.get("geo"),
            "semestre": cellule["time"],
            "tranche": cellule["nrg_cons"],
            "fiscalite": cellule["tax"],
            "libelle_tranche": libelles["nrg_cons"],
            "statut": statut,
            "prix_eur_kwh": valeur,
        }
        for cellule, libelles, statut, valeur in _cellules(payload, ("nrg_cons", "tax", "time"))
    ]
    logger.info("eurostat %s : %d valeurs publiees", DATASET, len(records))
    return records


# « ZZZ » : entreprises que l'office national n'a rattachées à aucune région
def aplatir_survie(payload: dict[str, Any]) -> list[dict[str, Any]]:
    records = [
        {
            "region": cellule["geo"],
            "annee": cellule["time"],
            "activite_nace": cellule["nace_r2"],
            "indicateur": cellule["indic_sbs"],
            "libelle_region": libelles["geo"],
            "libelle_activite": libelles["nace_r2"],
            "statut": statut,
            "nb_entreprises": valeur,
        }
        for cellule, libelles, statut, valeur in _cellules(
            payload, ("indic_sbs", "nace_r2", "geo", "time")
        )
        if cellule["geo"][:2] in PAYS_SURVIE and not cellule["geo"].endswith("ZZZ")
    ]
    logger.info("eurostat %s : %d valeurs publiees", SURVIE_DATASET, len(records))
    return records
