from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from ingestion import manifeste
from ingestion.config import Settings, get_settings
from ingestion.datasets import safe_run_id
from ingestion.extract_odre import RETRYABLE_STATUS_CODES, USER_AGENT, RetryableStatusError
from ingestion.hexagones import (
    arrondir,
    construire_grilles,
    lire_contours,
    lire_terres,
    points_terrestres,
)

logger = logging.getLogger(__name__)

CONTOURS_JEU = "contours_departements"
TERRES_JEU = "terres_emergees"
PAYS_JEU = "pays_monde"
RELIEF_JEU = "relief_ign"

ELEVATION_PATH = "/1.0/calcul/alti/rest/elevation.json"
# MNT mondial de l'IGN : RGE ALTI sur la France, outre-mer compris
RESSOURCE_ALTI = "ign_rge_alti_wld"
# Plafond du service par requête
POINTS_PAR_REQUETE = 5000
# Hors couverture (en mer), le service rend -99999, et une interpolation avec cette valeur au ras du
# rivage : -77 854 m, par exemple. Aucun point de la carte n'est si bas, sauf ceux-là
ALTITUDE_MIN_M = -10

SCHEMA_RELIEF = pa.schema(
    [
        ("lon", pa.float64()),
        ("lat", pa.float64()),
        ("altitude_m", pa.float64()),
        ("ingested_at", pa.timestamp("us", tz="UTC")),
    ]
)


def _retrying(settings: Settings) -> Retrying:
    return Retrying(
        stop=stop_after_attempt(settings.max_retries),
        wait=wait_exponential(
            multiplier=settings.retry_wait_seconds, max=max(settings.retry_wait_seconds * 30, 1)
        ),
        retry=retry_if_exception_type((httpx.TransportError, RetryableStatusError)),
        reraise=True,
    )


def _verifier(response: httpx.Response) -> httpx.Response:
    if response.status_code in RETRYABLE_STATUS_CODES:
        raise RetryableStatusError(response.status_code)
    response.raise_for_status()
    # Une redirection vers http:// ferait transiter le fichier en clair
    if response.url.scheme != "https":
        raise ValueError(f"telechargement hors https refuse : {response.url}")
    manifeste.noter(response)
    return response


# Contours téléchargés une fois par jour au plus : la carte se refait hors ligne
def telecharger_geojson(
    jeu: str,
    url: str,
    *,
    settings: Settings | None = None,
) -> Path:
    settings = settings or get_settings()
    with httpx.Client(
        timeout=settings.http_timeout_seconds,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    ) as http:
        response = _retrying(settings)(lambda: _verifier(http.get(url)))
    partition = (
        Path(settings.bronze_dir) / jeu / f"ingest_date={datetime.now(UTC).date().isoformat()}"
    )
    partition.mkdir(parents=True, exist_ok=True)
    path = partition / url.rsplit("/", 1)[-1]
    path.write_bytes(response.content)
    logger.info("%s ecrit octets=%d path=%s", jeu, len(response.content), path)
    return path


def dernier_geojson(jeu: str, settings: Settings | None = None) -> Path | None:
    settings = settings or get_settings()
    fichiers = sorted((Path(settings.bronze_dir) / jeu).glob("ingest_date=*/*.geojson*"))
    return fichiers[-1] if fichiers else None


class AltimetrieClient:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.calls = 0
        self._client = httpx.Client(
            base_url=self.settings.altimetrie_base_url,
            timeout=max(self.settings.http_timeout_seconds, 60.0),
            headers={"User-Agent": USER_AGENT},
        )
        self._retrying = _retrying(self.settings)

    def close(self) -> None:
        logger.info("altimetrie_api_calls=%d", self.calls)
        self._client.close()

    def __enter__(self) -> AltimetrieClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def altitudes(self, points: list[tuple[float, float]]) -> list[float | None]:
        resultat: list[float | None] = []
        for debut in range(0, len(points), POINTS_PAR_REQUETE):
            lot = points[debut : debut + POINTS_PAR_REQUETE]
            corps = {
                "lon": "|".join(f"{lon:.5f}" for lon, _ in lot),
                "lat": "|".join(f"{lat:.5f}" for _, lat in lot),
                "resource": RESSOURCE_ALTI,
                "zonly": "true",
            }

            def envoyer(corps: dict[str, str] = corps) -> httpx.Response:
                self.calls += 1
                return _verifier(self._client.post(ELEVATION_PATH, json=corps))

            altitudes = self._retrying(envoyer).json()["elevations"]
            if len(altitudes) != len(lot):
                raise ValueError(f"{len(altitudes)} altitudes recues pour {len(lot)} points")
            resultat.extend(_altitude_lue(a) for a in altitudes)
        return resultat


def _altitude_lue(altitude: float | None) -> float | None:
    return None if altitude is None or altitude < ALTITUDE_MIN_M else float(altitude)


# Altitudes déjà connues : seules les nouvelles cases sont demandées à l'IGN
def lire_altitudes(settings: Settings | None = None) -> dict[tuple[float, float], float | None]:
    settings = settings or get_settings()
    altitudes: dict[tuple[float, float], float | None] = {}
    for path in sorted((Path(settings.bronze_dir) / RELIEF_JEU).glob("ingest_date=*/*.parquet")):
        table = pq.read_table(path, columns=["lon", "lat", "altitude_m"]).to_pydict()
        for lon, lat, altitude in zip(table["lon"], table["lat"], table["altitude_m"], strict=True):
            altitudes[arrondir(lon, lat)] = _altitude_lue(altitude)
    return altitudes


def completer_altitudes(
    points: Iterable[tuple[float, float]],
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> dict[tuple[float, float], float | None]:
    settings = settings or get_settings()
    altitudes = lire_altitudes(settings)
    manquants = sorted({arrondir(*p) for p in points} - altitudes.keys())
    if not manquants:
        return altitudes
    with AltimetrieClient(settings) as altimetrie:
        nouvelles = altimetrie.altitudes(manquants)
    maintenant = datetime.now(UTC)
    table = pa.table(
        {
            "lon": [lon for lon, _ in manquants],
            "lat": [lat for _, lat in manquants],
            "altitude_m": nouvelles,
            "ingested_at": [maintenant] * len(manquants),
        },
        schema=SCHEMA_RELIEF,
    )
    partition = Path(settings.bronze_dir) / RELIEF_JEU / f"ingest_date={maintenant.date()}"
    partition.mkdir(parents=True, exist_ok=True)
    # Horodatage dans le nom : deux exécutions du même jour ne s'écrasent pas
    path = partition / f"part-{safe_run_id(run_id)}-{maintenant:%H%M%S%f}.parquet"
    pq.write_table(table, path, compression="zstd")
    logger.info("altitudes ecrites points=%d path=%s", len(manquants), path)
    altitudes.update(zip(manquants, nouvelles, strict=True))
    return altitudes


# Les fonds n'ont pas de table bronze : leur manifeste s'écrit ici, pas à la fusion
def _enregistrer_fonds(jeu: str, path: Path, settings: Settings) -> None:
    Path(settings.duckdb_path).parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(settings.duckdb_path)) as connection:
        manifeste.creer_table(connection)
        manifeste.enregistrer(connection, jeu, path, datetime.now(UTC), manifeste.prendre())


def run_geo_ingestion(*, settings: Settings | None = None, run_id: str = "manual") -> int:
    settings = settings or get_settings()
    fonds = {}
    for jeu, url in (
        (CONTOURS_JEU, settings.contours_url),
        (TERRES_JEU, settings.terres_url),
        (PAYS_JEU, settings.pays_url),
    ):
        fonds[jeu] = telecharger_geojson(jeu, url, settings=settings)
        _enregistrer_fonds(jeu, fonds[jeu], settings)
    grilles = construire_grilles(
        lire_contours(fonds[CONTOURS_JEU]), terres=lire_terres(fonds[TERRES_JEU])
    )
    points = points_terrestres(grilles)
    completer_altitudes(points, settings=settings, run_id=run_id)
    relief = (Path(settings.bronze_dir) / RELIEF_JEU).glob("ingest_date=*/*.parquet")
    if dernier := max(relief, key=lambda f: f.stat().st_mtime_ns, default=None):
        _enregistrer_fonds(RELIEF_JEU, dernier, settings)
    return len(points)
