from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Identifiants hors de `.env`, dans un fichier ignoré par git : il prime sur `.env`
IDENTIFIANTS_LOCAUX = Path(__file__).resolve().parents[1] / "identifiants.local.txt"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ECO2MIX_",
        env_file=(".env", IDENTIFIANTS_LOCAUX),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    api_base_url: str = "https://odre.opendatasoft.com/api/explore/v2.1"

    dataset_id: str = "eco2mix-national-tr"

    rte_api_base_url: str = "https://digital.iservices.rte-france.com"

    ban_base_url: str = "https://data.geopf.fr/geocodage"

    georisques_base_url: str = "https://www.georisques.gouv.fr/api/v1/"

    # Export GASPAR servi hors de l'API Géorisques : repli quand elle se tait
    gaspar_url: str = "https://files.georisques.fr/GASPAR/gaspar.zip"

    geoplateforme_wfs_url: str = "https://data.geopf.fr/wfs/ows"
    geoplateforme_wms_url: str = "https://data.geopf.fr/wms-r/wms"

    # Profil voiture seulement : la Géoplateforme n'a pas de profil poids lourd
    itineraire_url: str = "https://data.geopf.fr/navigation/itineraire"
    itineraire_ressource: str = "bdtopo-pgr"

    pvgis_url: str = "https://re.jrc.ec.europa.eu/api/v5_3/PVcalc"

    vigieau_base_url: str = "https://api.vigieau.beta.gouv.fr/api/"
    # Géoportail de l'urbanisme : zonage et servitudes à l'adresse
    apicarto_gpu_base_url: str = "https://apicarto.ign.fr/api/gpu/"

    zonage_sismique_url: str = "https://www.georisques.gouv.fr/services"

    zones_repartition_eaux_url: str = "https://services.sandre.eaufrance.fr/geo/zrpe"

    ember_url: str = (
        "https://files.ember-energy.org/public-downloads/generation/outputs/"
        "release_generation_yearly_lower.csv"
    )

    # Nominatim (ODbL) : une requête par appel, règle d'usage du service
    nominatim_url: str = "https://nominatim.openstreetmap.org/search"

    # Commune et région d'un point : IGN espagnol, CBS néerlandais (CC BY 4.0)
    ign_es_url: str = "https://api-features.ign.es/collections/administrativeunit/items"
    pdok_cbs_url: str = "https://api.pdok.nl/cbs/gebiedsindelingen/ogc/v1/collections"
    nominatim_inverse_url: str = "https://nominatim.openstreetmap.org/reverse"
    nominatim_pause_seconds: float = 1.0

    # Diplômés par commune : INE (recensement 2021), Istat (recensement permanent), CBS
    ine_diplomes_url: str = "https://www.ine.es/jaxi/files/tpx/es/csv_bdsc/55249.csv?nocab=1"
    istat_diplomes_url: str = (
        "https://esploradati.istat.it/SDMXWS/rest/data/IT1,DF_DCSS_ISTR_LAV_PEN_2_TV_1,1.0/"
        "A..RESPOP_AV.T.Y_GE9.TOTAL..99.ALL.ALL/ALL/?startPeriod=2025&endPeriod=2025"
    )
    cbs_diplomes_url: str = "https://datasets.cbs.nl/odata/v1/CBS/86232NED"

    # Prix et loyers des locaux en Italie (Agenzia delle Entrate, OMI)
    omi_url: str = "https://fornituredatiomi.agenziaentrate.gov.it/dati-omi-be-rest/api/domi"
    omi_pause_seconds: float = 15.0

    # Irlande, Portugal, Autriche, Allemagne, Belgique, Royaume-Uni et Suisse : une adresse par
    # source ; celles qui portent une année ou un numéro changent à la parution suivante
    cso_diplomes_url: str = (
        "https://ws.cso.ie/public/api.restful/PxStat.Data.Cube_API.ReadDataset/"
        "SAP2022T10T4CTY/CSV/1.0/en"
    )
    ine_pt_diplomes_url: str = (
        "https://www.ine.pt/ine/json_indicador/pindica.jsp?op=2&varcd=0011649&Dim1=S7A2021&lang=PT"
    )
    statistik_at_url: str = "https://data.statistik.gv.at/data/OGDEXT_AEST_GEMTAB_1.csv"
    zensus_url: str = (
        "https://www.destatis.de/static/DE/zensus/gitterdaten/"
        "Regionaltabelle_Bildung_Erwerbstaetigkeit.xlsx"
    )
    statbel_diplomes_url: str = (
        "https://statbel.fgov.be/sites/default/files/files/documents/Census2021/T01_EDU_BE_NL.XLSX"
    )
    nomis_diplomes_url: str = (
        "https://www.nomisweb.co.uk/api/v01/dataset/NM_17_5.data.csv"
        "?geography=TYPE424,2092957697&time=latestMINUS4-latest&variable=1902"
        "&measures=21001,21002"
        "&select=date_name,date_code,geography_code,geography_name,measures_name,obs_value"
    )
    ofs_diplomes_url: str = "https://dam-api.bfs.admin.ch/hub/api/dam/assets/36348345/master"
    ofs_survie_url: str = "https://dam-api.bfs.admin.ch/hub/api/dam/assets/36870193/master"
    ons_survie_url: str = (
        "https://www.ons.gov.uk/file?uri=/businessindustryandtrade/business/activitysizeandlocation"
        "/datasets/businessdemographyreferencetable/current/businessdemographyexceltables2025.xlsx"
    )
    desnz_prix_url: str = (
        "https://www.gov.uk/api/content/government/statistical-data-sets/"
        "gas-and-electricity-prices-in-the-non-domestic-sector"
    )
    voa_loyers_url: str = (
        "https://www.gov.uk/api/content/government/statistics/"
        "non-domestic-rating-business-floorspace-march-2026"
    )
    nisra_diplomes_url: str = (
        "https://ws-data.nisra.gov.uk/public/api.restful/"
        "PxStat.Data.Cube_API.ReadDataset/TS021/CSV/1.0/en"
    )
    e_redes_url: str = (
        "https://e-redes.opendatasoft.com/api/explore/v2.1/catalog/datasets/"
        "carga-na-subestacao/exports/json"
    )
    northern_powergrid_url: str = (
        "https://northernpowergrid.opendatasoft.com/api/explore/v2.1/catalog/datasets/"
        "heatmapdatatable"
    )
    ssen_url: str = (
        "https://data-api.ssen.co.uk/api/3/action/package_show"
        "?id=generation-availability-and-network-capacity"
    )
    mivau_terrains_url: str = (
        "https://cdn.mivau.gob.es/portal-web-mivau/Datos_MIVAU/CSV/VDP004_01.csv"
    )
    statistik_at_terrains_url: str = (
        "https://www.statistik.at/fileadmin/pages/222/Baugrundstueckspreise2025.ods"
    )
    regionalstatistik_url: str = (
        "https://www.regionalstatistik.de/genesis/online"
        "?sequenz=tabelleDownload&selectionname=61511-01-03-4&format=csv"
    )
    statbel_logements_url: str = (
        "https://statbel.fgov.be/sites/default/files/files/documents/Bouwen%20%26%20wonen/"
        "2.1%20Vastgoedprijzen/NM/FR_immo_statbel_trimestre_par_commune.xlsx"
    )
    bestat_url: str = "https://bestat.statbel.fgov.be/bestat/api/views"
    cbs_logements_url: str = (
        "https://opendata.cbs.nl/ODataApi/odata/85036NED/TypedDataSet"
        "?$format=json&$filter=Eigendom%20eq%20%27T001132%27%20and%20Perioden%20ge%20%272025JJ00%27"
    )
    ofs_logements_url: str = "https://dam-api.bfs.admin.ch/hub/api/dam/assets/36398447/master"
    lindas_url: str = "https://lindas.admin.ch/query"
    tailte_url: str = "https://opendata.tailte.ie/api/Property/GetProperties"
    # Conseil d'un point : Tailte Éireann (CC BY 4.0) et ONS (OGL)
    conseils_irlande_url: str = (
        "https://services-eu1.arcgis.com/FH5XCsx8rYXqnjF5/arcgis/rest/services/"
        "National_Statutory_Boundaries_-_Local_Authorities__Ungeneralised_-_2026/FeatureServer/3/query"
    )
    districts_ons_url: str = (
        "https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/"
        "Local_Authority_Districts_DEC_2025_Boundaries_UK_BGC/FeatureServer/0/query"
    )

    edf_sei_url: str = (
        "https://opendata.edf.fr/data-fair/api/v1/datasets/"
        "courbe-de-charge-de-la-production-delectricite-par-filiere/raw"
    )

    enedis_base_url: str = "https://opendata.enedis.fr/data-fair/api/v1/datasets/"

    eurostat_base_url: str = "https://ec.europa.eu/eurostat/api/dissemination"

    contours_url: str = (
        "https://etalab-datasets.geo.data.gouv.fr/contours-administratifs/2025/geojson/"
        "departements-1000m.geojson.gz"
    )

    terres_url: str = (
        "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"
        "ne_50m_land.geojson"
    )

    pays_url: str = (
        "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"
        "ne_50m_admin_0_countries.geojson"
    )

    geo_communes_url: str = "https://geo.api.gouv.fr/communes"

    ports_fret_url: str = (
        "https://data.statistiques.developpement-durable.gouv.fr/dido/api/v1/datafiles/"
        "89c4e831-27ae-4fe7-8ff7-d6c82fa4a841/csv"
    )

    # L'archive DGAC change d'adresse à chaque publication : on passe par sa fiche data.gouv.fr
    aeroports_fret_dataset_url: str = (
        "https://www.data.gouv.fr/api/1/datasets/64808a5811da153f1439914c/"
    )

    chantiers_rail_route_url: str = (
        "https://ressources.data.sncf.com/api/explore/v2.1/catalog/datasets/"
        "chantiers-de-transport-combines/exports/csv?use_labels=true"
    )

    dvf_url: str = "https://files.data.gouv.fr/geo-dvf/latest/csv/{annee}/full.csv.gz"
    dvf_nb_annees: int = 5

    # Sitadel, autorisations créant des locaux non résidentiels (SDES, Licence Ouverte 2.0)
    sitadel_locaux_url: str = (
        "https://data.statistiques.developpement-durable.gouv.fr/dido/api/v1/datafiles/"
        "f8f0700f-806c-40a7-83b1-f21cf507e7c4/csv"
    )
    # Surfaces par commune et par an depuis 2002, onze ans avant la liste des permis
    sitadel_surfaces_url: str = (
        "https://data.statistiques.developpement-durable.gouv.fr/dido/api/v1/datafiles/"
        "7ec53671-ce6e-4179-b77d-a2fb5e07faa8/csv"
    )
    # Le millésime du COG est dans l'adresse, à changer chaque année
    mouvements_communes_url: str = (
        "https://www.insee.fr/fr/statistiques/fichier/8740222/v_mvt_commune_2026.csv"
    )

    # Lien permanent data.gouv.fr : il suit la dernière version publiée de Cartofriches
    friches_url: str = "https://www.data.gouv.fr/fr/datasets/r/74feb3ed-5f9f-4ef8-8fab-b0128d569a99"

    # Base nationale des points de recharge (transport.data.gouv.fr, Licence Ouverte 2.0)
    bornes_url: str = "https://transport.data.gouv.fr/resources/84013/download"
    # Trafic moyen journalier du réseau routier national (ministère, Licence Ouverte)
    trafic_concede_url: str = (
        "https://static.data.gouv.fr/resources/trafic-moyen-journalier-annuel-sur-le-reseau-"
        "routier-national/20250818-100154/tmja-rrnc-2024.csv"
    )
    trafic_national_url: str = (
        "https://static.data.gouv.fr/resources/trafic-moyen-journalier-annuel-sur-le-reseau-"
        "routier-national/20211222-165040/tmja-2019.csv"
    )

    # Fiche du jeu, pas une ressource : l'archive change de nom à chaque publication mensuelle
    reseaux_chaleur_jeu_url: str = (
        "https://www.data.gouv.fr/api/1/datasets/64f05d3568e4d575eb454ffe/"
    )

    altimetrie_base_url: str = "https://data.geopf.fr/altimetrie"

    # Base Diplômes-Formation du recensement (Insee) et enquête BMO (France Travail) : le
    # millésime est dans l'adresse, à changer à chaque publication
    diplomes_url: str = (
        "https://www.insee.fr/fr/statistiques/fichier/9006527/DS_RP_DIPLOMES_PRINC_2023_CSV_FR.zip"
    )
    # Étudiants inscrits, agrégés par commune, rentrée et catégorie d'établissement par l'API
    etudiants_url: str = (
        "https://data.enseignementsup-recherche.gouv.fr/api/explore/v2.1/catalog/datasets/"
        "fr-esr-atlas_regional-effectifs-d-etudiants-inscrits-detail_etablissements/exports/csv"
    )
    # Salariés du privé par commune et activité, une colonne par année depuis 2006
    salaries_url: str = (
        "https://open.urssaf.fr/api/explore/v2.1/catalog/datasets/"
        "etablissements-et-effectifs-salaries-au-niveau-commune-x-ape-last"
    )
    bmo_url: str = (
        "https://www.francetravail.org/files/live/sites/peorg/files/documents/"
        "Statistiques-et-analyses/Open-data/BMO/Base-open-data-BMO-2026.xlsx"
    )
    # Établissements et effectifs (Insee, Flores) et composition des zones d'emploi 2020 : idem
    flores_url: str = "https://api.insee.fr/melodi/file/DS_FLORES_A17/DS_FLORES_A17_2024_CSV_FR"
    zones_emploi_url: str = (
        "https://www.insee.fr/fr/statistiques/fichier/4652957/ZE2020_au_01-01-2026.zip"
    )
    # Base Sirene (Insee) : fiche du jeu, dont les fichiers changent d'adresse chaque mois
    sirene_jeu_url: str = (
        "https://www.data.gouv.fr/api/1/datasets/"
        "base-sirene-des-entreprises-et-de-leurs-etablissements-siren-siret/"
    )
    # Le temps du calcul seulement : les fichiers y sont effacés ensuite
    sirene_dir: Path = Path("data/sirene")
    isochrone_url: str = "https://data.geopf.fr/navigation/isochrone"
    isochrone_ressource: str = "bdtopo-valhalla"

    rte_client_id: str | None = None
    rte_client_secret: SecretStr | None = None
    ecowatt_client_id: str | None = None
    ecowatt_client_secret: SecretStr | None = None

    lookback_hours: int = Field(default=3, ge=1)

    http_timeout_seconds: float = Field(default=30.0, gt=0)
    max_retries: int = Field(default=4, ge=1)

    retry_wait_seconds: float = Field(default=1.0, ge=0)

    records_row_threshold: int = Field(default=900, ge=1)

    # Bronze : un Parquet immuable par exécution, fidèle à la source
    bronze_dir: Path = Path("data/bronze")
    duckdb_path: Path = Path("data/warehouse/eco2mix.duckdb")

    reports_dir: Path = Path("data/reports")

    warehouse_backend: Literal["duckdb"] = "duckdb"

    consolidation_lookback_months: int = Field(default=24, ge=1)

    freshness_max_lag_hours: int = Field(default=2, ge=1)

    consolidation_min_coverage: float = Field(default=0.95, gt=0, le=1)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
