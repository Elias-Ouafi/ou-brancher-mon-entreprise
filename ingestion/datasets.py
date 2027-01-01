from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pyarrow as pa

KEY_COLUMN = "date_heure"

INGESTED_AT_COLUMN = "ingested_at_utc"
SOURCE_COLUMN = "source_dataset"

_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9_.-]+")


# Ici et non dans `transform` : l'application s'en sert, et `transform` chargerait PySpark
def safe_run_id(run_id: str) -> str:
    return _UNSAFE_FILENAME_CHARS.sub("-", run_id).strip("-") or "run"


class ColumnKind(StrEnum):
    # Instant daté, normalisé en UTC à l'extraction
    INSTANT = "instant"
    # Période publiée telle quelle (« 2021 », « 2014-06 »)
    PERIOD = "period"
    # Code d'identification (INSEE, IRIS) — texte, jamais un nombre
    CODE = "code"
    LABEL = "label"
    MEASURE = "measure"


_ARROW_TYPES: dict[ColumnKind, pa.DataType] = {
    ColumnKind.INSTANT: pa.timestamp("us", tz="UTC"),
    ColumnKind.PERIOD: pa.string(),
    ColumnKind.CODE: pa.string(),
    ColumnKind.LABEL: pa.string(),
    ColumnKind.MEASURE: pa.float64(),
}


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    kind: ColumnKind
    # Clé seulement : une valeur absente devient la chaîne vide au lieu d'écarter la ligne
    vide_si_absent: bool = False

    @property
    def arrow_type(self) -> pa.DataType:
        return _ARROW_TYPES[self.kind]


def instant(name: str) -> Column:
    return Column(name, ColumnKind.INSTANT)


def period(name: str) -> Column:
    return Column(name, ColumnKind.PERIOD)


def code(name: str, *, vide_si_absent: bool = False) -> Column:
    return Column(name, ColumnKind.CODE, vide_si_absent=vide_si_absent)


def label(name: str) -> Column:
    return Column(name, ColumnKind.LABEL)


def measures(*names: str) -> tuple[Column, ...]:
    return tuple(Column(name, ColumnKind.MEASURE) for name in names)


@dataclass(frozen=True, slots=True)
class DatasetSpec:
    dataset_id: str
    keys: tuple[Column, ...]
    attributes: tuple[Column, ...]
    measures: tuple[Column, ...]
    description: str

    def __post_init__(self) -> None:
        if not self.keys:
            raise ValueError(f"{self.dataset_id} : au moins une colonne de clé est requise")
        if len([c for c in self.keys if c.kind is ColumnKind.INSTANT]) > 1:
            raise ValueError(f"{self.dataset_id} : une seule colonne d'instant est acceptée")
        names = [c.name for c in self.columns]
        if len(names) != len(set(names)):
            raise ValueError(f"{self.dataset_id} : colonnes en double")

    @property
    def table_name(self) -> str:
        return self.dataset_id.removeprefix("eco2mix-").replace("-", "_")

    @property
    def slug(self) -> str:
        return self.dataset_id.replace("-", "_")

    def bronze_dataset_dir(self, bronze_dir: Path) -> Path:
        return bronze_dir / self.slug

    @property
    def columns(self) -> tuple[Column, ...]:
        return self.keys + self.attributes + self.measures

    @property
    def key_names(self) -> tuple[str, ...]:
        return tuple(column.name for column in self.keys)

    @property
    def instant_column(self) -> str | None:
        return next((c.name for c in self.keys if c.kind is ColumnKind.INSTANT), None)

    @property
    def is_time_series(self) -> bool:
        return self.instant_column is not None

    # Schéma Parquet, dont la DDL du warehouse est dérivée
    @property
    def schema(self) -> pa.Schema:
        fields = [pa.field(c.name, c.arrow_type, nullable=False) for c in self.keys]
        fields += [pa.field(c.name, c.arrow_type) for c in self.attributes + self.measures]
        fields += [
            pa.field(INGESTED_AT_COLUMN, pa.timestamp("us", tz="UTC"), nullable=False),
            pa.field(SOURCE_COLUMN, pa.string(), nullable=False),
        ]
        return pa.schema(fields)


_NATIONAL_LABELS = (label("perimetre"), label("nature"))

_COMMON_MEASURES = measures(
    "consommation",
    "prevision_j1",
    "prevision_j",
    "fioul",
    "charbon",
    "gaz",
    "nucleaire",
    "eolien",
    "solaire",
    "hydraulique",
    "pompage",
    "bioenergies",
    "ech_physiques",
    "taux_co2",
    "ech_comm_angleterre",
    "ech_comm_espagne",
    "ech_comm_italie",
    "ech_comm_suisse",
    "ech_comm_allemagne_belgique",
)

# Détail par filière, publié uniquement dans le dataset consolidé/définitif
_CONS_DEF_DETAIL = measures(
    "fioul_tac",
    "fioul_cogen",
    "fioul_autres",
    "gaz_tac",
    "gaz_cogen",
    "gaz_ccg",
    "gaz_autres",
    "hydraulique_fil_eau_eclusee",
    "hydraulique_lacs",
    "hydraulique_step_turbinage",
    "bioenergies_dechets",
    "bioenergies_biomasse",
    "bioenergies_biogaz",
)

# Temps réel : publié au pas 15 min avec quelques minutes de délai, révisé en continu
NATIONAL_TR = DatasetSpec(
    dataset_id="eco2mix-national-tr",
    keys=(instant(KEY_COLUMN),),
    attributes=_NATIONAL_LABELS,
    measures=_COMMON_MEASURES,
    description="éCO2mix national temps réel",
)

# Consolidé puis définitif : publié avec plusieurs mois de retard
NATIONAL_CONS_DEF = DatasetSpec(
    dataset_id="eco2mix-national-cons-def",
    keys=(instant(KEY_COLUMN),),
    attributes=_NATIONAL_LABELS,
    measures=_COMMON_MEASURES + _CONS_DEF_DETAIL,
    description="éCO2mix national consolidé et définitif",
)


REGIONAL_CONS_DEF = DatasetSpec(
    dataset_id="eco2mix-regional-cons-def",
    keys=(instant(KEY_COLUMN), code("code_insee_region")),
    attributes=(label("libelle_region"), label("nature")),
    measures=measures(
        "consommation",
        "thermique",
        "nucleaire",
        "eolien",
        "eolien_terrestre",
        "eolien_offshore",
        "solaire",
        "hydraulique",
        "pompage",
        "bioenergies",
        "ech_physiques",
        "stockage_batterie",
        "destockage_batterie",
        "tco_thermique",
        "tch_thermique",
        "tco_nucleaire",
        "tch_nucleaire",
        "tco_eolien",
        "tch_eolien",
        "tco_solaire",
        "tch_solaire",
        "tco_hydraulique",
        "tch_hydraulique",
        "tco_bioenergies",
        "tch_bioenergies",
    ),
    description="éCO2mix régional consolidé et définitif",
)

# Pièce maîtresse du diagnostic : consommation annuelle des sites industriels raccordés au réseau
CONSO_IRIS = DatasetSpec(
    dataset_id="consommation-annuelle-par-iris",
    keys=(period("annee"), code("code_iris")),
    attributes=(
        code("code_insee_commune"),
        label("commune"),
        code("code_insee_departement"),
        label("departement"),
        code("code_insee_region"),
        label("region"),
    ),
    measures=measures(
        "consommation_electricite_rte",
        "pdl_electricite_rte",
        "consommation_gaz_grtgaz",
        "pdl_gaz_grtgaz",
        "consommation_gaz_terega",
        "pdl_gaz_terega",
        "consommation_totale",
        "pdl_total",
    ),
    description="Consommation annuelle des sites industriels raccordés au transport, par IRIS",
)

# Entreprises raccordées à la distribution, adresse par adresse : le tissu économique réel
ENEDIS_CONSO_ENTREPRISES = DatasetSpec(
    dataset_id="enedis-conso-entreprises-adresse",
    keys=(period("annee"), code("code_commune"), code("tri_des_adresses")),
    attributes=(
        code("code_iris"),
        label("adresse"),
        code("code_grand_secteur"),
        code("code_secteur_naf2"),
    ),
    measures=measures("nombre_de_sites", "consommation_annuelle_totale_de_ladresse_mwh"),
    description="Consommation annuelle d'électricité des entreprises par adresse (Enedis)",
)

ENEDIS_CONSO_SECTEURS = DatasetSpec(
    dataset_id="enedis-conso-secteurs-commune",
    keys=(
        period("annee"),
        code("code_commune"),
        code("code_grand_secteur"),
        code("code_secteur_naf2"),
    ),
    attributes=(),
    measures=measures("nb_sites", "conso_totale_mwh"),
    description="Consommation annuelle des entreprises par commune et secteur depuis 2011 (Enedis)",
)

# Courbe moyenne par point de soutirage de plus de 250 kVA, au pas d'une demi-heure
PROFILS_CHARGE_SUP36 = DatasetSpec(
    dataset_id="enedis-profils-charge-sup36",
    keys=(code("code_region"), code("secteur"), code("profil"), instant("date_heure")),
    attributes=(label("indice_representativite"),),
    measures=measures("nb_points_soutirage", "courbe_moyenne_wh"),
    description="Courbe de charge moyenne des points de soutirage de plus de 250 kVA (Enedis)",
)

# Part des clients Enedis du département au-delà des seuils réglementaires de coupure, par année
CONTINUITE_ALIMENTATION = DatasetSpec(
    dataset_id="enedis-continuite-alimentation",
    keys=(code("code_departement"), period("annee")),
    attributes=(),
    measures=measures("part_mal_alimentes_pct"),
    description="Indicateur réglementaire de continuité d'alimentation par département (Enedis)",
)

# Région excédentaire ou déficitaire, mois par mois
EQUILIBRE_REGIONAL = DatasetSpec(
    dataset_id="equilibre-regional-mensuel-prod-conso-brute",
    keys=(period("mois"), code("code_insee_region")),
    attributes=(label("region"),),
    measures=measures(
        "production_totale",
        "pompage",
        "solde_echanges_physiques",
        "consommation_brute",
    ),
    description="Équilibre mensuel production / consommation brute par région",
)

# Signal de contrainte du réseau régional : puissance à compenser et énergie non évacuée par saison
CONTRAINTES_REGIONALES = DatasetSpec(
    dataset_id="energies-et-puissances-regionales-liees-au-contraintes",
    keys=(code("region"),),
    attributes=(),
    measures=measures(
        "puissance_enr_installee",
        "puissance_totale_a_compenser",
        "energie_non_evacuee_moyenne_printemps",
        "energie_non_evacuee_moyenne_ete",
        "energie_non_evacuee_moyenne_automne",
        "energie_non_evacuee_moyenne_hiver",
    ),
    description="Énergies et puissances régionales liées aux contraintes réseau",
)


# Contraintes résiduelles prospectives (horizon 3 à 5 ans) sur le réseau de transport
CONTRAINTES_OUVRAGES = DatasetSpec(
    dataset_id="contraintes-region",
    keys=(
        code("ouvrage"),
        code("poste_1"),
        code("poste_2", vide_si_absent=True),
        code("poste_3", vide_si_absent=True),
    ),
    attributes=(
        label("region"),
        label("nom_de_l_ouvrage"),
        label("specificite"),
        label("occurrence"),
        label("duree"),
        label("perennite"),
    ),
    measures=measures(
        "puissance_max_de_l_ouvrage", "pourcentage_1", "pourcentage_2", "pourcentage_3"
    ),
    description="Contraintes résiduelles prospectives sur le réseau de transport, par ouvrage",
)

# Postes électriques RTE (environ 5 000) : tension, état et département
POSTES_RTE = DatasetSpec(
    dataset_id="postes-electriques-rte",
    keys=(code("code_poste"),),
    attributes=(
        label("nom_poste"),
        label("fonction"),
        label("etat"),
        label("tension"),
        label("departement"),
    ),
    measures=(),
    description="Sites électriques RTE et points de piquage",
)


# Calendrier Tempo, extrait de l'API RTE (pas d'ODRÉ) : une couleur par jour
RTE_TEMPO = DatasetSpec(
    dataset_id="rte-tempo",
    keys=(instant(KEY_COLUMN),),
    attributes=(label("couleur"),),
    measures=(),
    description="Calendrier Tempo RTE (couleur de chaque jour)",
)

# Signal Ecowatt de chaque jour (tension du système électrique), relevé du jour à J+3
RTE_ECOWATT = DatasetSpec(
    dataset_id="rte-ecowatt",
    keys=(instant(KEY_COLUMN),),
    attributes=(label("message"),),
    measures=measures("niveau", "heures_en_alerte"),
    description="Signal Ecowatt de RTE, un niveau par jour civil",
)

# Risques recensés par commune (DDRM), extraits de l'export GASPAR ; `millesime` : date du fichier
GASPAR_RISQUES = DatasetSpec(
    dataset_id="gaspar-risques",
    keys=(code("code_commune"), code("num_risque")),
    attributes=(label("libelle_commune"), label("libelle_risque"), period("millesime")),
    measures=(),
    description="Risques majeurs recensés par commune (GASPAR, DDRM)",
)

# Plans de prévention (PPRN, PPRT, PPRM) de l'export GASPAR : une ligne par commune, procédure
# et aléa ; `code_risque` est l'aléa le plus précis publié (vide pour un plan sans aléa)
GASPAR_PLANS = DatasetSpec(
    dataset_id="gaspar-plans",
    keys=(code("code_commune"), code("code_procedure"), code("code_risque", vide_si_absent=True)),
    attributes=(
        label("type_plan"),
        label("libelle_plan"),
        label("libelle_risque"),
        label("libelle_alea"),
        label("etat"),
        label("sous_etat"),
        period("date_prescription"),
        period("date_approbation"),
        period("millesime"),
    ),
    measures=(),
    description="Plans de prévention des risques par commune (GASPAR : PPRN, PPRT, PPRM)",
)

# Zonage sismique réglementaire (WFS Géorisques) : un polygone par commune de 2010, `geometrie`
# en JSON (polygones, anneaux, [longitude, latitude]) et son emprise pour le filtrer vite
ZONAGE_SISMIQUE = DatasetSpec(
    dataset_id="zonage-sismique",
    keys=(code("gid"),),
    attributes=(code("zone_sismicite"), label("libelle_zone"), label("geometrie")),
    measures=measures("lon_min", "lat_min", "lon_max", "lat_max"),
    description="Zonage sismique réglementaire par commune (Géorisques, décret 2010-1255)",
)

# Zones de répartition des eaux (Sandre) : même forme que le zonage sismique, une ligne par zone
ZONES_REPARTITION_EAUX = DatasetSpec(
    dataset_id="zones-repartition-eaux",
    keys=(code("gid"),),
    attributes=(code("code_zone"), label("nom_zone"), code("type_zre"), label("geometrie")),
    measures=measures("lon_min", "lat_min", "lon_max", "lat_max"),
    description="Zones de répartition des eaux (Sandre, code de l'environnement R211-71)",
)

# Puissance en service par commune et filière, installations d'au moins 10 MW (registre ODRÉ)
SITES_PRODUCTION = DatasetSpec(
    dataset_id="sites-production",
    keys=(
        code("code_commune", vide_si_absent=True),
        code("commune", vide_si_absent=True),
        code("filiere"),
    ),
    attributes=(label("code_departement"),),
    measures=measures("puissance_mw", "energie_gwh", "nb_installations"),
    description="Puissance de production en service par commune et filière (registre ODRÉ)",
)

# Centre de chaque commune (geo.api.gouv.fr) : position des pôles de production sur la carte
COMMUNES_CENTRES = DatasetSpec(
    dataset_id="communes-centres",
    keys=(code("code_commune"),),
    attributes=(label("nom"), label("code_departement")),
    measures=measures("longitude", "latitude"),
    description="Centre géographique de chaque commune (geo.api.gouv.fr)",
)

# Marchandises par port maritime et par année (SDES), entrées et sorties : hors tare, et avec
# la tare des camions et conteneurs
PORTS_FRET = DatasetSpec(
    dataset_id="ports-fret",
    keys=(code("locode"), period("annee")),
    attributes=(label("port"), code("statut")),
    measures=measures("marchandises_t", "tonnage_total_t", "conteneurs_evp"),
    description="Marchandises entrées et sorties par port maritime et par année (SDES)",
)

# Fret et poste embarqués et débarqués par aéroport et par année (DGAC, série APT)
AEROPORTS_FRET = DatasetSpec(
    dataset_id="aeroports-fret",
    keys=(code("code_oaci"), period("annee")),
    attributes=(label("aeroport"), code("zone")),
    measures=measures("fret_t", "vols_cargo", "nb_mois"),
    description="Fret et poste par aéroport et par année (DGAC)",
)

# Chantiers de transport combiné rail-route (SNCF Réseau) : aucun tonnage publié
CHANTIERS_RAIL_ROUTE = DatasetSpec(
    dataset_id="chantiers-rail-route",
    keys=(code("chantier"),),
    attributes=(label("ville"), code("code_postal"), label("manutention")),
    measures=measures("longueur_m", "latitude", "longitude"),
    description="Chantiers de transport combiné rail-route du réseau ferré national (SNCF Réseau)",
)

# Ventes de locaux industriels, commerciaux ou assimilés (DVF), une ligne par mutation
VENTES_LOCAUX = DatasetSpec(
    dataset_id="ventes-locaux",
    keys=(code("id_mutation"),),
    attributes=(
        period("date_mutation"),
        label("nature_mutation"),
        code("code_commune"),
        code("code_departement"),
    ),
    measures=measures(
        "valeur_fonciere",
        "surface_bati_m2",
        "nb_locaux_activite",
        "nb_locaux_habitation",
        "nb_dispositions",
        "latitude",
        "longitude",
    ),
    description="Ventes de locaux d'activité par mutation (DVF, DGFiP)",
)

# Autorisations d'urbanisme créant de l'industrie ou de l'entrepôt, sans donnée sur le demandeur
PERMIS_ACTIVITE = DatasetSpec(
    dataset_id="permis-activite",
    keys=(code("type_autorisation"), code("numero")),
    attributes=(
        code("etat"),
        code("code_commune"),
        period("date_autorisation"),
        period("date_ouverture_chantier"),
        period("date_achevement"),
    ),
    measures=measures("surface_industrie_m2", "surface_entrepot_m2"),
    description="Permis de locaux d'industrie et d'entrepôt (Sitadel, SDES)",
)

# Mêmes autorisations, agrégées par la source : le seul historique d'avant 2013
SURFACES_ACTIVITE_COMMUNE = DatasetSpec(
    dataset_id="surfaces-activite-commune",
    keys=(code("code_commune"), period("annee")),
    attributes=(),
    measures=measures("surface_non_commencee_m2", "surface_commencee_m2"),
    description="Surfaces d'industrie et d'entrepôt par commune et année (Sitadel, SDES)",
)

MOUVEMENTS_COMMUNES = DatasetSpec(
    dataset_id="mouvements-communes",
    keys=(
        code("type_mouvement"),
        period("date_effet"),
        code("type_avant"),
        code("code_avant"),
        code("type_apres"),
        code("code_apres"),
    ),
    attributes=(),
    measures=(),
    description="Fusions et changements de code des communes (Insee, COG)",
)

# Friches référencées dans Cartofriches (Cerema), une ligne par site géolocalisé
FRICHES = DatasetSpec(
    dataset_id="friches",
    keys=(code("site_id"),),
    attributes=(
        label("site_nom"),
        label("site_type"),
        label("site_statut"),
        label("site_reconv_type"),
        period("site_actu_date"),
        code("comm_insee"),
        label("comm_nom"),
        label("proprio_type"),
        label("sol_pollution_existe"),
        label("urba_zone_type"),
    ),
    measures=measures("bati_surface_m2", "unite_fonciere_surface_m2", "latitude", "longitude"),
    description="Friches référencées dans Cartofriches (Cerema, Licence Ouverte v2)",
)

# Points de recharge ouverts au public, regroupés par emplacement
BORNES_RECHARGE = DatasetSpec(
    dataset_id="bornes-recharge",
    keys=(code("site_id"),),
    attributes=(label("code_insee_commune"),),
    measures=measures("nb_pdc", "nb_pdc_rapides", "puissance_kw", "latitude", "longitude"),
    description="Points de recharge par emplacement (base nationale IRVE, transport.data.gouv.fr)",
)

TRAFIC_ROUTIER = DatasetSpec(
    dataset_id="trafic-routier",
    keys=(code("troncon_id"),),
    attributes=(label("route"),),
    measures=measures(
        "annee",
        "tmja",
        "part_poids_lourds_pct",
        "latitude_debut",
        "longitude_debut",
        "latitude_fin",
        "longitude_fin",
    ),
    description="Trafic moyen journalier annuel du réseau routier national (ministère)",
)

EDF_SEI_PRODUCTION = DatasetSpec(
    dataset_id="edf-sei-production",
    keys=(code("territoire"), instant("date_heure")),
    attributes=(label("statut"),),
    measures=measures(
        "production_totale_mw",
        "thermique_mw",
        "bagasse_charbon_mw",
        "hydraulique_mw",
        "micro_hydraulique_mw",
        "photovoltaique_mw",
        "eolien_mw",
        "bioenergies_mw",
        "geothermie_mw",
        "importations_mw",
        "stockage_mw",
        "cout_moyen_de_production_eur_mwh",
    ),
    description="Production horaire par filière en Corse et outre-mer (EDF SEI)",
)

EUROSTAT_PRIX_UE = DatasetSpec(
    dataset_id="eurostat-nrg-pc-205-ue",
    keys=(code("pays"), period("semestre"), code("tranche"), code("fiscalite")),
    attributes=(label("libelle_tranche"), label("statut")),
    measures=measures("prix_eur_kwh"),
    description="Prix de l'électricité des entreprises, pays de l'UE, par tranche (Eurostat)",
)

EUROSTAT_SURVIE_REGION = DatasetSpec(
    dataset_id="eurostat-bd-hgnace-r",
    keys=(code("region"), period("annee"), code("activite_nace"), code("indicateur")),
    attributes=(label("libelle_region"), label("libelle_activite"), label("statut")),
    measures=measures("nb_entreprises"),
    description="Entreprises créées et survivantes à 3 ans par région NUTS 3 (Eurostat)",
)

DIPLOMES_COMMUNE_UE = DatasetSpec(
    dataset_id="diplomes-commune-ue",
    keys=(code("pays"), code("code_commune")),
    attributes=(period("annee"), label("population_reference")),
    measures=measures("nb_diplomes", "nb_habitants"),
    description="Diplômés du supérieur par commune hors de France (offices statistiques nationaux)",
)

# Pays absents d'Eurostat : `nb_creations` vide quand l'office ne publie que des taux (Suisse)
SURVIE_NATIONALE = DatasetSpec(
    dataset_id="survie-nationale",
    keys=(code("pays"), code("region")),
    attributes=(period("annee_creation"), period("annee_constat"), label("libelle_region")),
    measures=measures("nb_creations", "part_active"),
    description="Survie à 3 ans des entreprises, Royaume-Uni (ONS) et Suisse (OFS)",
)

PRIX_HORS_UE = DatasetSpec(
    dataset_id="prix-hors-ue",
    keys=(code("pays"), period("periode"), code("tranche")),
    attributes=(),
    measures=measures("prix_monnaie_kwh", "monnaie_par_eur"),
    description="Prix de l'électricité des entreprises, Royaume-Uni (DESNZ) et Suisse (ElCom)",
)

VALEURS_LOCATIVES = DatasetSpec(
    dataset_id="valeurs-locatives",
    keys=(code("pays"), code("code_zone"), code("type_local")),
    attributes=(period("date_valeur"),),
    measures=measures("nb_locaux", "valeur_m2_an"),
    description="Valeurs locatives fiscales des locaux, Royaume-Uni (VOA) et Irlande (Tailte)",
)

REPERES_UE = DatasetSpec(
    dataset_id="reperes-ue",
    keys=(code("pays"), code("critere"), code("code_zone")),
    attributes=(label("zone"), period("periode")),
    measures=measures("valeur", "nb_observations"),
    description="Chiffres voisins quand un critère n'est pas publié : terrains, logements, arrêts",
)

PUISSANCE_POSTES_UE = DatasetSpec(
    dataset_id="puissance-postes-ue",
    keys=(code("pays"), code("gestionnaire"), code("poste_id")),
    attributes=(
        period("periode"),
        label("poste"),
        label("tension"),
        label("code_commune"),
        label("contrainte"),
    ),
    measures=measures("latitude", "longitude", "puissance_mva"),
    description="Puissance disponible par poste source, Portugal (E-REDES) et Royaume-Uni",
)

OMI_PRIX_LOCAUX = DatasetSpec(
    dataset_id="omi-prix-locaux",
    keys=(
        code("code_cadastral"),
        code("section", vide_si_absent=True),
        code("zone"),
        code("code_type"),
        code("etat"),
    ),
    attributes=(
        period("semestre"),
        label("commune"),
        label("libelle_type"),
        label("etat_dominant"),
        label("surface_loyer"),
    ),
    measures=measures(
        "vente_min_eur_m2", "vente_max_eur_m2", "loyer_min_eur_m2_mois", "loyer_max_eur_m2_mois"
    ),
    description="Prix et loyers des locaux professionnels par zone, Italie (OMI)",
)

EMBER_INTENSITE_CARBONE = DatasetSpec(
    dataset_id="ember-intensite-carbone",
    keys=(code("iso3"), period("annee")),
    attributes=(label("pays_ember"),),
    measures=measures("production_twh", "intensite_g_co2e_kwh"),
    description="Intensité carbone annuelle de la production électrique, pays d'Europe (Ember)",
)

EUROSTAT_PRIX_ENTREPRISES = DatasetSpec(
    dataset_id="eurostat-nrg-pc-205",
    keys=(period("semestre"), code("tranche"), code("fiscalite")),
    attributes=(label("libelle_tranche"), label("statut")),
    measures=measures("prix_eur_kwh"),
    description="Prix de l'électricité des entreprises, France, par tranche (Eurostat)",
)


# Diplôme le plus élevé des 15 ans ou plus par commune (recensement, Insee), dernier millésime
DIPLOMES_COMMUNE = DatasetSpec(
    dataset_id="diplomes-commune",
    keys=(code("code_commune"),),
    attributes=(period("millesime"),),
    measures=measures("nb_cap_bep", "nb_bac", "nb_superieur", "nb_15_ans_plus"),
    description="Diplôme le plus élevé des 15 ans ou plus par commune (Insee, recensement)",
)

# Étudiants inscrits dans le supérieur par commune de l'établissement, dernière rentrée publiée
ETUDIANTS_COMMUNE = DatasetSpec(
    dataset_id="etudiants-commune",
    keys=(code("code_commune"), period("rentree")),
    attributes=(),
    measures=measures("universites", "ecoles", "lycees"),
    description="Étudiants inscrits par commune et type d'établissement (ministère du Supérieur)",
)

# Même fichier de l'Insee, tous les millésimes
POPULATION_COMMUNE = DatasetSpec(
    dataset_id="population-commune",
    keys=(code("code_commune"), period("millesime")),
    attributes=(),
    measures=measures("nb_15_ans_plus"),
    description="Population de 15 ans ou plus par commune et recensement (Insee)",
)

# Salariés du privé au 31 décembre ; une commune sans salarié dans ces activités n'a pas de ligne
SALARIES_ACTIVITE_COMMUNE = DatasetSpec(
    dataset_id="salaries-activite-commune",
    keys=(code("code_commune"), period("annee")),
    attributes=(),
    measures=measures("salaries_industrie", "salaries_logistique"),
    description="Salariés de l'industrie et de la logistique par commune et année (Urssaf)",
)

# Projets de recrutement par département et métier (BMO, France Travail), bassins sommés
RECRUTEMENTS_BMO = DatasetSpec(
    dataset_id="recrutements-bmo",
    keys=(code("code_departement"), code("code_metier")),
    attributes=(label("libelle_metier"), period("annee")),
    measures=measures("projets", "projets_difficiles", "nb_bassins", "nb_bassins_secrets"),
    description="Projets de recrutement par département et métier (BMO, France Travail)",
)

# Établissements employeurs et salariés par secteur, commune, zone d'emploi et France (Insee)
TISSU_ECONOMIQUE = DatasetSpec(
    dataset_id="tissu-economique",
    keys=(code("maille"), code("code_zone"), code("code_secteur")),
    attributes=(period("millesime"),),
    measures=measures("nb_etablissements", "nb_salaries"),
    description="Établissements et salariés en 17 secteurs (Insee, Flores)",
)

ZONES_EMPLOI = DatasetSpec(
    dataset_id="zones-emploi",
    keys=(code("code_commune"),),
    attributes=(code("code_zone_emploi"), label("libelle_zone_emploi")),
    measures=(),
    description="Zone d'emploi 2020 de chaque commune (Insee)",
)

# Des comptes, jamais un établissement : ni nom, ni SIREN, ni adresse
OUVERTURES_SIRENE = DatasetSpec(
    dataset_id="ouvertures-sirene-naf",
    keys=(code("code_commune"), code("code_naf"), code("type_ouverture"), period("annee")),
    attributes=(),
    measures=measures("nb_ouvertures", "nb_actives_3_ans"),
    description="Établissements employeurs ouverts par des sociétés, et actifs 3 ans après (Insee)",
)

# Réseaux de chaleur recensés par France Chaleur Urbaine, un point tous les 100 m de tracé
RESEAUX_CHALEUR = DatasetSpec(
    dataset_id="reseaux_chaleur",
    keys=(code("reseau_id"), code("rang")),
    attributes=(
        label("nom_reseau"),
        label("communes"),
        label("departements"),
        label("gestionnaire"),
        label("a_trace"),
        label("classe"),
    ),
    measures=measures(
        "taux_enr_pct", "contenu_co2_kg_kwh", "livraisons_mwh", "latitude", "longitude"
    ),
    description="Réseaux de chaleur (France Chaleur Urbaine, Licence Ouverte 2.0)",
)

SPECS: dict[str, DatasetSpec] = {
    spec.dataset_id: spec
    for spec in (
        NATIONAL_TR,
        NATIONAL_CONS_DEF,
        REGIONAL_CONS_DEF,
        CONSO_IRIS,
        EQUILIBRE_REGIONAL,
        CONTRAINTES_REGIONALES,
        CONTRAINTES_OUVRAGES,
        POSTES_RTE,
    )
}

TERRITORIAL_SPECS: tuple[DatasetSpec, ...] = (
    CONSO_IRIS,
    EQUILIBRE_REGIONAL,
    CONTRAINTES_REGIONALES,
    CONTRAINTES_OUVRAGES,
    POSTES_RTE,
)

# Tables bronze créées d'office à chaque chargement, parce que la couche silver
BRONZE_SPECS: tuple[DatasetSpec, ...] = (
    NATIONAL_TR,
    NATIONAL_CONS_DEF,
    RTE_TEMPO,
    RTE_ECOWATT,
    EUROSTAT_PRIX_ENTREPRISES,
    GASPAR_RISQUES,
    GASPAR_PLANS,
    ZONAGE_SISMIQUE,
    ZONES_REPARTITION_EAUX,
    SITES_PRODUCTION,
    COMMUNES_CENTRES,
    PORTS_FRET,
    AEROPORTS_FRET,
    CHANTIERS_RAIL_ROUTE,
    EDF_SEI_PRODUCTION,
    EUROSTAT_PRIX_UE,
    EUROSTAT_SURVIE_REGION,
    DIPLOMES_COMMUNE_UE,
    SURVIE_NATIONALE,
    PRIX_HORS_UE,
    VALEURS_LOCATIVES,
    REPERES_UE,
    PUISSANCE_POSTES_UE,
    OMI_PRIX_LOCAUX,
    EMBER_INTENSITE_CARBONE,
    ENEDIS_CONSO_ENTREPRISES,
    ENEDIS_CONSO_SECTEURS,
    PROFILS_CHARGE_SUP36,
    CONTINUITE_ALIMENTATION,
    VENTES_LOCAUX,
    PERMIS_ACTIVITE,
    SURFACES_ACTIVITE_COMMUNE,
    MOUVEMENTS_COMMUNES,
    FRICHES,
    RESEAUX_CHALEUR,
    BORNES_RECHARGE,
    TRAFIC_ROUTIER,
    DIPLOMES_COMMUNE,
    ETUDIANTS_COMMUNE,
    POPULATION_COMMUNE,
    SALARIES_ACTIVITE_COMMUNE,
    RECRUTEMENTS_BMO,
    TISSU_ECONOMIQUE,
    ZONES_EMPLOI,
    OUVERTURES_SIRENE,
    *TERRITORIAL_SPECS,
)


def get_spec(dataset_id: str) -> DatasetSpec:
    try:
        return SPECS[dataset_id]
    except KeyError:
        known = ", ".join(sorted(SPECS))
        raise KeyError(f"dataset inconnu : {dataset_id} (connus : {known})") from None
