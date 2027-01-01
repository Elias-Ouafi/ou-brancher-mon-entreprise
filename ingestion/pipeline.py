from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import duckdb

from ingestion import manifeste
from ingestion.config import Settings, get_settings
from ingestion.datasets import (
    AEROPORTS_FRET,
    BORNES_RECHARGE,
    BRONZE_SPECS,
    CHANTIERS_RAIL_ROUTE,
    COMMUNES_CENTRES,
    CONTINUITE_ALIMENTATION,
    DIPLOMES_COMMUNE,
    DIPLOMES_COMMUNE_UE,
    EDF_SEI_PRODUCTION,
    EMBER_INTENSITE_CARBONE,
    ENEDIS_CONSO_ENTREPRISES,
    ENEDIS_CONSO_SECTEURS,
    ETUDIANTS_COMMUNE,
    EUROSTAT_PRIX_ENTREPRISES,
    EUROSTAT_PRIX_UE,
    EUROSTAT_SURVIE_REGION,
    FRICHES,
    GASPAR_PLANS,
    GASPAR_RISQUES,
    MOUVEMENTS_COMMUNES,
    NATIONAL_TR,
    OMI_PRIX_LOCAUX,
    OUVERTURES_SIRENE,
    PERMIS_ACTIVITE,
    POPULATION_COMMUNE,
    PORTS_FRET,
    PROFILS_CHARGE_SUP36,
    RECRUTEMENTS_BMO,
    RESEAUX_CHALEUR,
    RTE_ECOWATT,
    RTE_TEMPO,
    SALARIES_ACTIVITE_COMMUNE,
    SITES_PRODUCTION,
    SURFACES_ACTIVITE_COMMUNE,
    TISSU_ECONOMIQUE,
    TRAFIC_ROUTIER,
    VENTES_LOCAUX,
    ZONAGE_SISMIQUE,
    ZONES_EMPLOI,
    ZONES_REPARTITION_EAUX,
    DatasetSpec,
)
from ingestion.extract_diplomes_ue import telecharger_diplomes_ue
from ingestion.extract_dvf import telecharger_ventes_locaux
from ingestion.extract_edf_sei import telecharger_production
from ingestion.extract_ember import telecharger_intensites
from ingestion.extract_enedis import (
    telecharger_conso_entreprises,
    telecharger_conso_secteurs,
    telecharger_continuite,
    telecharger_profils_charge,
)
from ingestion.extract_eurostat import EurostatClient
from ingestion.extract_fret import telecharger_aeroports, telecharger_chantiers, telecharger_ports
from ingestion.extract_friches import telecharger_friches
from ingestion.extract_gaspar import lire_export, lire_plans, telecharger_archive
from ingestion.extract_main_oeuvre import (
    telecharger_diplomes,
    telecharger_etudiants,
    telecharger_population,
    telecharger_recrutements,
    telecharger_salaries,
)
from ingestion.extract_mobilite import telecharger_bornes, telecharger_trafic
from ingestion.extract_odre import ExtractionWindow, OdreClient
from ingestion.extract_omi import telecharger_quotations
from ingestion.extract_production import telecharger_centres, telecharger_sites
from ingestion.extract_reseaux_chaleur import telecharger_reseaux_chaleur
from ingestion.extract_rte import DayRange, RteEcowattClient, RteTempoClient
from ingestion.extract_sirene import telecharger_ouvertures
from ingestion.extract_sismique import telecharger_zonage
from ingestion.extract_sitadel import (
    telecharger_mouvements,
    telecharger_permis,
    telecharger_surfaces,
)
from ingestion.extract_tissu import telecharger_tissu, telecharger_zones_emploi
from ingestion.extract_voisins import SOURCES, telecharger_voisin
from ingestion.extract_zre import telecharger_zones
from ingestion.transform import PARIS_TZ, records_to_table, write_parquet
from ingestion.warehouse import LoadResult, build_loader

logger = logging.getLogger(__name__)

FRESHNESS_MEASURE = "consommation"

SLOT_MINUTES = 15


class StaleDataError(RuntimeError):
    pass


class IncompleteMonthError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ExtractionOutcome:
    dataset_id: str
    parquet_path: str
    rows: int
    api_calls: int
    # Bornes de la fenêtre, absentes lors d'une extraction intégrale
    window_start: str | None
    window_end: str | None
    ingested_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class FreshnessReport:
    # Dernier horodatage effectivement mesuré : c'est lui qui décide
    latest: datetime | None
    latest_row: datetime | None
    lag_hours: float | None
    max_lag_hours: int
    row_count: int

    @property
    def is_fresh(self) -> bool:
        return self.lag_hours is not None and self.lag_hours <= self.max_lag_hours


@dataclass(frozen=True, slots=True)
class CoverageReport:
    month: str
    expected_slots: int
    actual_slots: int
    min_coverage: float

    @property
    def coverage(self) -> float:
        return self.actual_slots / self.expected_slots if self.expected_slots else 0.0

    @property
    def is_complete(self) -> bool:
        return self.coverage >= self.min_coverage

    def as_dict(self) -> dict[str, float | int | str]:
        return {
            "month": self.month,
            "expected_slots": self.expected_slots,
            "actual_slots": self.actual_slots,
            "coverage": round(self.coverage, 4),
        }


def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    start = datetime(year, month, 1, tzinfo=PARIS_TZ)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
    end = datetime(next_year, next_month, 1, tzinfo=PARIS_TZ)
    return start.astimezone(UTC), end.astimezone(UTC)


# Fenêtre des N derniers mois, en heure de Paris comme la publication
def last_months_window(months: int, *, now: datetime | None = None) -> ExtractionWindow:
    reference = (now or datetime.now(UTC)).astimezone(PARIS_TZ)
    shifted = (reference.year * 12 + reference.month - 1) - months
    start, _ = month_bounds(shifted // 12, shifted % 12 + 1)
    return ExtractionWindow(start=start, end=reference.astimezone(UTC))


def _expected_slots(start: datetime, end: datetime) -> int:
    return int((end - start) / timedelta(minutes=SLOT_MINUTES))


def extract_to_parquet(
    *,
    settings: Settings | None = None,
    spec: DatasetSpec = NATIONAL_TR,
    window: ExtractionWindow | None = None,
    run_id: str = "manual",
    now: datetime | None = None,
) -> ExtractionOutcome:
    settings = settings or get_settings()
    ingested_at = (now or datetime.now(UTC)).astimezone(UTC)

    if spec.is_time_series:
        window = window or ExtractionWindow.last_hours(settings.lookback_hours, now=ingested_at)
    elif window is not None:
        raise ValueError(
            f"{spec.dataset_id} n'a pas de dimension temporelle : fenetre inutilisable"
        )

    with OdreClient(settings, dataset_id=spec.dataset_id) as client:
        if window is None:
            # Tri sur la première colonne de clé : `order_by` sur `date_heure` provoquerait une 400
            records = client.fetch_all(order_by=spec.key_names[0])
        else:
            records = client.fetch_window(window)
        api_calls = client.calls.count

    if not records:
        logger.warning(
            "aucun enregistrement publie (%s, %s)", spec.dataset_id, window or "integral"
        )

    table = records_to_table(records, spec=spec, ingested_at=ingested_at)
    path = write_parquet(
        table,
        dataset_dir=spec.bronze_dataset_dir(settings.bronze_dir),
        run_id=run_id,
        ingest_date=ingested_at.date(),
    )
    return ExtractionOutcome(
        dataset_id=spec.dataset_id,
        parquet_path=str(path),
        rows=table.num_rows,
        api_calls=api_calls,
        window_start=None if window is None else window.start.isoformat(),
        window_end=None if window is None else window.end.isoformat(),
        ingested_at=ingested_at,
    )


# Jours Tempo utiles au rapport d'un mois, veille du 1er comprise
def tempo_days_for_month(month: date) -> DayRange:
    days = DayRange.month(month.year, month.month)
    return DayRange(days.start - timedelta(days=1), days.end)


def extract_tempo_to_parquet(
    days: DayRange,
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
    now: datetime | None = None,
) -> ExtractionOutcome:
    settings = settings or get_settings()
    ingested_at = (now or datetime.now(UTC)).astimezone(UTC)

    with RteTempoClient(settings) as client:
        records = client.fetch_calendar(days, today=ingested_at.astimezone(PARIS_TZ).date())
        api_calls = client.calls

    if not records:
        logger.warning("aucune couleur Tempo publiee sur %s", days)

    table = records_to_table(records, spec=RTE_TEMPO, ingested_at=ingested_at)
    path = write_parquet(
        table,
        dataset_dir=RTE_TEMPO.bronze_dataset_dir(settings.bronze_dir),
        run_id=run_id,
        ingest_date=ingested_at.date(),
    )
    return ExtractionOutcome(
        dataset_id=RTE_TEMPO.dataset_id,
        parquet_path=str(path),
        rows=table.num_rows,
        api_calls=api_calls,
        window_start=days.start.isoformat(),
        window_end=days.end.isoformat(),
        ingested_at=ingested_at,
    )


# Crée les tables bronze vides : dbt construit même si une source n'a jamais été chargée
def ensure_bronze_tables(*, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    # Fermés ensemble : DuckDB rouvrirait sinon toute la base pour chaque table
    loaders = [build_loader(settings, spec=spec) for spec in BRONZE_SPECS]
    try:
        for loader in loaders:
            loader.ensure_table()
    finally:
        for loader in loaders:
            loader.close()


# Charge un Parquet dans DuckDB par MERGE : relancer ne crée pas de doublon
def load_to_warehouse(
    parquet_path: Path | str,
    *,
    settings: Settings | None = None,
    spec: DatasetSpec = NATIONAL_TR,
    ingested_at: datetime | None = None,
    fichiers: list[manifeste.Fichier] | None = None,
) -> LoadResult:
    settings = settings or get_settings()
    fichiers = manifeste.prendre() if fichiers is None else fichiers
    ensure_bronze_tables(settings=settings)
    loader = build_loader(settings, spec=spec)
    try:
        return loader.merge_parquet(parquet_path, ingested_at=ingested_at, fichiers=fichiers)
    finally:
        loader.close()


def check_freshness(
    *,
    settings: Settings | None = None,
    spec: DatasetSpec = NATIONAL_TR,
    now: datetime | None = None,
) -> FreshnessReport:
    settings = settings or get_settings()
    reference = (now or datetime.now(UTC)).astimezone(UTC)

    # La lecture seule évite de prendre le verrou d'écriture unique de DuckDB
    loader = build_loader(settings, spec=spec, read_only=True)
    try:
        latest = loader.latest_timestamp(measure=FRESHNESS_MEASURE)
        latest_row = loader.latest_timestamp()
        row_count = loader.row_count()
    finally:
        loader.close()

    lag = None if latest is None else (reference - latest) / timedelta(hours=1)
    report = FreshnessReport(
        latest=latest,
        latest_row=latest_row,
        lag_hours=None if lag is None else round(lag, 3),
        max_lag_hours=settings.freshness_max_lag_hours,
        row_count=row_count,
    )

    if latest is None:
        raise StaleDataError(
            "le warehouse ne contient aucune donnee"
            if row_count == 0
            else f"{row_count} ligne(s) presentes mais aucune valeur de {FRESHNESS_MEASURE}"
        )
    if not report.is_fresh:
        raise StaleDataError(
            f"donnee la plus recente {latest.isoformat()} "
            f"(retard {report.lag_hours} h > {report.max_lag_hours} h tolerees)"
        )

    logger.info(
        "freshness ok latest_measured=%s latest_row=%s lag_hours=%s rows=%d",
        latest.isoformat(),
        None if latest_row is None else latest_row.isoformat(),
        report.lag_hours,
        row_count,
    )
    return report


def check_month_coverage(
    *,
    settings: Settings | None = None,
    spec: DatasetSpec,
) -> CoverageReport:
    settings = settings or get_settings()
    reference = datetime.now(PARIS_TZ)

    loader = build_loader(settings, spec=spec, read_only=True)
    try:
        latest = loader.latest_timestamp()
        if latest is None:
            raise IncompleteMonthError(f"{spec.table_name} ne contient aucune donnee")

        year, month = _target_month(latest, reference)
        start, end = month_bounds(year, month)
        actual = loader.count_distinct_instants(start=start, end=end)
    finally:
        loader.close()

    report = CoverageReport(
        month=f"{year:04d}-{month:02d}",
        expected_slots=_expected_slots(start, end),
        actual_slots=actual,
        min_coverage=settings.consolidation_min_coverage,
    )

    if not report.is_complete:
        raise IncompleteMonthError(
            f"mois {report.month} incomplet : {report.actual_slots}/{report.expected_slots} "
            f"pas de temps ({report.coverage:.1%} < {report.min_coverage:.0%})"
        )

    logger.info("coverage ok %s", report.as_dict())
    return report


def _target_month(latest: datetime, reference: datetime) -> tuple[int, int]:
    local = latest.astimezone(PARIS_TZ)
    year, month = local.year, local.month
    if (year, month) == (reference.year, reference.month):
        # Le mois courant n'est pas terminé : on juge le précédent
        previous = (year * 12 + month - 1) - 1
        year, month = previous // 12, previous % 12 + 1
    return year, month


@manifeste.suivre()
def run_ingestion(
    *,
    settings: Settings | None = None,
    spec: DatasetSpec = NATIONAL_TR,
    window: ExtractionWindow | None = None,
    run_id: str = "manual",
    now: datetime | None = None,
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    outcome = extract_to_parquet(
        settings=settings, spec=spec, window=window, run_id=run_id, now=now
    )
    result = load_to_warehouse(
        outcome.parquet_path, settings=settings, spec=spec, ingested_at=outcome.ingested_at
    )
    return outcome, result


@manifeste.suivre()
def run_tempo_ingestion(
    days: DayRange,
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
    now: datetime | None = None,
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    outcome = extract_tempo_to_parquet(days, settings=settings, run_id=run_id, now=now)
    result = load_to_warehouse(
        outcome.parquet_path, settings=settings, spec=RTE_TEMPO, ingested_at=outcome.ingested_at
    )
    return outcome, result


@manifeste.suivre()
def run_ecowatt_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    with RteEcowattClient(settings) as client:
        lignes = client.fetch_signaux()
    return _charger_fichier(lignes, RTE_ECOWATT, settings, run_id)


@manifeste.suivre()
def run_prix_entreprises_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    ingested_at = datetime.now(UTC)
    with EurostatClient(settings) as client:
        records = client.fetch_prix_entreprises()
        api_calls = client.calls
    table = records_to_table(records, spec=EUROSTAT_PRIX_ENTREPRISES, ingested_at=ingested_at)
    path = write_parquet(
        table,
        dataset_dir=EUROSTAT_PRIX_ENTREPRISES.bronze_dataset_dir(settings.bronze_dir),
        run_id=run_id,
        ingest_date=ingested_at.date(),
    )
    outcome = ExtractionOutcome(
        dataset_id=EUROSTAT_PRIX_ENTREPRISES.dataset_id,
        parquet_path=str(path),
        rows=table.num_rows,
        api_calls=api_calls,
        window_start=None,
        window_end=None,
    )
    result = load_to_warehouse(
        path, settings=settings, spec=EUROSTAT_PRIX_ENTREPRISES, ingested_at=ingested_at
    )
    return outcome, result


# Un fichier téléchargé d'un bloc devient un lot du bronze, rechargé par clé sans doublon
def _charger_fichier(
    lignes: list[dict],
    spec: DatasetSpec,
    settings: Settings,
    run_id: str,
    now: datetime | None = None,
    fichiers: list[manifeste.Fichier] | None = None,
) -> tuple[ExtractionOutcome, LoadResult]:
    ingested_at = (now or datetime.now(UTC)).astimezone(UTC)
    table = records_to_table(lignes, spec=spec, ingested_at=ingested_at)
    path = write_parquet(
        table,
        dataset_dir=spec.bronze_dataset_dir(settings.bronze_dir),
        run_id=run_id,
        ingest_date=ingested_at.date(),
    )
    outcome = ExtractionOutcome(
        dataset_id=spec.dataset_id,
        parquet_path=str(path),
        rows=table.num_rows,
        api_calls=1,
        window_start=None,
        window_end=None,
    )
    return outcome, load_to_warehouse(
        path, settings=settings, spec=spec, ingested_at=ingested_at, fichiers=fichiers
    )


def run_gaspar_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    contenu = telecharger_archive(settings=settings)
    # Une seule archive pour les deux tables
    fichiers = manifeste.prendre()
    _charger_fichier(lire_plans(contenu), GASPAR_PLANS, settings, run_id, fichiers=fichiers)
    return _charger_fichier(
        lire_export(contenu), GASPAR_RISQUES, settings, run_id, fichiers=fichiers
    )


def run_zonage_sismique_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_zonage(settings=settings)
    return _charger_fichier(lignes, ZONAGE_SISMIQUE, settings, run_id)


def run_zones_repartition_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_zones(settings=settings)
    return _charger_fichier(lignes, ZONES_REPARTITION_EAUX, settings, run_id)


def run_europe_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> list[tuple[ExtractionOutcome, LoadResult]]:
    settings = settings or get_settings()
    with EurostatClient(settings) as client:
        prix = client.fetch_prix_entreprises_ue()
        fichiers_prix = manifeste.prendre()
        survie = client.fetch_survie_regions()
        fichiers_survie = manifeste.prendre()
    carbone = telecharger_intensites(settings=settings)
    return [
        _charger_fichier(prix, EUROSTAT_PRIX_UE, settings, run_id, fichiers=fichiers_prix),
        _charger_fichier(
            survie, EUROSTAT_SURVIE_REGION, settings, run_id, fichiers=fichiers_survie
        ),
        _charger_fichier(carbone, EMBER_INTENSITE_CARBONE, settings, run_id),
    ]


def run_diplomes_ue_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_diplomes_ue(settings=settings)
    return _charger_fichier(lignes, DIPLOMES_COMMUNE_UE, settings, run_id)


def run_voisin_ingestion(
    nom: str,
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_voisin(nom, settings=settings)
    return _charger_fichier(lignes, SOURCES[nom][0], settings, run_id)


def run_omi_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_quotations(settings=settings)
    return _charger_fichier(lignes, OMI_PRIX_LOCAUX, settings, run_id)


def run_production_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    _charger_fichier(telecharger_centres(settings=settings), COMMUNES_CENTRES, settings, run_id)
    return _charger_fichier(
        telecharger_sites(settings=settings), SITES_PRODUCTION, settings, run_id
    )


def run_fret_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    _charger_fichier(telecharger_ports(settings=settings), PORTS_FRET, settings, run_id)
    _charger_fichier(telecharger_aeroports(settings=settings), AEROPORTS_FRET, settings, run_id)
    return _charger_fichier(
        telecharger_chantiers(settings=settings), CHANTIERS_RAIL_ROUTE, settings, run_id
    )


def run_locaux_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_ventes_locaux(settings=settings)
    return _charger_fichier(lignes, VENTES_LOCAUX, settings, run_id)


# Les mouvements d'abord : sans eux, les permis des communes fusionnées seraient perdus
def run_permis_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    mouvements = telecharger_mouvements(settings=settings)
    _charger_fichier(mouvements, MOUVEMENTS_COMMUNES, settings, run_id)
    surfaces = telecharger_surfaces(settings=settings)
    _charger_fichier(surfaces, SURFACES_ACTIVITE_COMMUNE, settings, run_id)
    lignes = telecharger_permis(settings=settings)
    return _charger_fichier(lignes, PERMIS_ACTIVITE, settings, run_id)


def run_bornes_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_bornes(settings=settings)
    return _charger_fichier(lignes, BORNES_RECHARGE, settings, run_id)


def run_trafic_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_trafic(settings=settings)
    return _charger_fichier(lignes, TRAFIC_ROUTIER, settings, run_id)


# Friches référencées : le foncier déjà bâti, souvent déjà desservi, qu'un projet peut reprendre
def run_friches_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    return _charger_fichier(telecharger_friches(settings=settings), FRICHES, settings, run_id)


# Réseaux de chaleur : le débouché de la chaleur fatale d'un data center (accise réduite, L312-70)
def run_reseaux_chaleur_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_reseaux_chaleur(settings=settings)
    return _charger_fichier(lignes, RESEAUX_CHALEUR, settings, run_id)


def run_main_oeuvre_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    _charger_fichier(telecharger_diplomes(settings=settings), DIPLOMES_COMMUNE, settings, run_id)
    _charger_fichier(
        telecharger_population(settings=settings), POPULATION_COMMUNE, settings, run_id
    )
    _charger_fichier(telecharger_etudiants(settings=settings), ETUDIANTS_COMMUNE, settings, run_id)
    return _charger_fichier(
        telecharger_recrutements(settings=settings), RECRUTEMENTS_BMO, settings, run_id
    )


def run_salaries_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_salaries(settings=settings)
    return _charger_fichier(lignes, SALARIES_ACTIVITE_COMMUNE, settings, run_id)


def run_tissu_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    _charger_fichier(telecharger_zones_emploi(settings=settings), ZONES_EMPLOI, settings, run_id)
    return _charger_fichier(
        telecharger_tissu(settings=settings), TISSU_ECONOMIQUE, settings, run_id
    )


def run_survie_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
    now: datetime | None = None,
) -> tuple[ExtractionOutcome, LoadResult] | None:
    settings = settings or get_settings()
    ensure_bronze_tables(settings=settings)
    table = f"bronze.{OUVERTURES_SIRENE.table_name}"
    with duckdb.connect(str(settings.duckdb_path), read_only=True) as connection:
        (chargee,) = connection.execute(f"select max(annee)::integer from {table}").fetchone()
    lignes = telecharger_ouvertures(chargee, settings=settings)
    if lignes is None:
        # Vérifiée et inchangée : comme pour un Parquet réutilisé, seule la date avance, sur le
        # dernier chargement et sur son manifeste
        date_chargement = {"t": (now or datetime.now(UTC)).astimezone(UTC)}
        dernier = f"(select max(ingested_at_utc) from {table})"
        with duckdb.connect(str(settings.duckdb_path)) as connection:
            connection.execute("begin transaction")
            connection.execute(
                f"update bronze.{manifeste.TABLE} set charge_le = $t"
                f" where jeu = '{OUVERTURES_SIRENE.table_name}' and charge_le = {dernier}",
                date_chargement,
            )
            connection.execute(
                f"update {table} set ingested_at_utc = $t where ingested_at_utc = {dernier}",
                date_chargement,
            )
            connection.execute("commit")
        return None
    return _charger_fichier(lignes, OUVERTURES_SIRENE, settings, run_id, now)


def run_edf_sei_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_production(settings=settings)
    return _charger_fichier(lignes, EDF_SEI_PRODUCTION, settings, run_id)


def run_enedis_entreprises_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_conso_entreprises(settings=settings)
    return _charger_fichier(lignes, ENEDIS_CONSO_ENTREPRISES, settings, run_id)


def run_enedis_secteurs_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_conso_secteurs(settings=settings)
    return _charger_fichier(lignes, ENEDIS_CONSO_SECTEURS, settings, run_id)


def run_profils_charge_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_profils_charge(settings=settings)
    return _charger_fichier(lignes, PROFILS_CHARGE_SUP36, settings, run_id)


def run_continuite_ingestion(
    *,
    settings: Settings | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    lignes = telecharger_continuite(settings=settings)
    return _charger_fichier(lignes, CONTINUITE_ALIMENTATION, settings, run_id)


def run_consolidation(
    *,
    settings: Settings | None = None,
    spec: DatasetSpec,
    months: int | None = None,
    run_id: str = "manual",
) -> tuple[ExtractionOutcome, LoadResult]:
    settings = settings or get_settings()
    months = months if months is not None else settings.consolidation_lookback_months
    window = last_months_window(months)
    return run_ingestion(settings=settings, spec=spec, window=window, run_id=run_id)
