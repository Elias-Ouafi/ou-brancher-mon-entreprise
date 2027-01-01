from __future__ import annotations

import logging
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import httpx

from ingestion.acces_routier import _distance_km
from ingestion.config import Settings, get_settings
from ingestion.diagnostic import DonneesAbsentesError
from ingestion.diagnostic.formats import nombre_fr, pourcentage
from ingestion.extract_odre import USER_AGENT
from ingestion.geocode import AdresseIntrouvableError, GeocodingError
from ingestion.regions_ue import RATTACHEMENTS, Rattachement

logger = logging.getLogger(__name__)

# Seuil de la taxonomie européenne, le même que pour la France
SEUIL_DECARBONE_G_CO2E_KWH = 100.0


class PaysNonCouvertError(GeocodingError):
    pass


@dataclass(frozen=True, slots=True)
class Localisation:
    libelle: str
    code_pays: str
    latitude: float
    longitude: float
    # Faux pour une province, une région ou une île : le point rendu est leur centre, et la commune
    # qui s'y trouve n'a rien à voir avec le projet
    precise: bool = True


@dataclass(frozen=True, slots=True)
class Pays:
    code_eurostat: str
    pays: str
    code_tranche: str
    libelle_tranche: str
    prix_reference_eur_kwh: float | None
    premier_semestre_reference: str | None
    dernier_semestre: str | None
    intensite_g_co2e_kwh: float | None
    annee_carbone: int | None

    @property
    def est_decarbone(self) -> bool | None:
        if self.intensite_g_co2e_kwh is None:
            return None
        return self.intensite_g_co2e_kwh < SEUIL_DECARBONE_G_CO2E_KWH


@dataclass(frozen=True, slots=True)
class SurvieRegion:
    code_region: str
    libelle_region: str
    activite: str
    annee_creation: int
    annee_constat: int
    # Vides quand l'office ne publie que des taux (Suisse)
    nb_creations: int | None
    part_active: float
    part_active_pays: float
    position_pays: str | None
    recodee: bool
    a_activites_egales: bool


PAYS_VILLES_TERRITOIRES = {"at", "be", "ch", "de", "ie", "lu", "pt"}
# 15 pour Rome et Madrid, 16 pour les autres communes
RANG_COMMUNE = 15


def _sans_accent(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte.strip().casefold())
    return "".join(c for c in decompose if not unicodedata.combining(c))


# Une province, une île, une vallée ou un lac : son centre tombe dans une commune quelconque. Au
# rang 14, un regroupement de communes, sauf aux Pays-Bas où c'est la commune elle-même
def _est_vaste(lieu: dict[str, Any]) -> bool:
    rang_minimal = 14 if lieu["address"].get("country_code") == "nl" else RANG_COMMUNE
    # Berlin, Vienne ou Munich sont à la fois une ville et un territoire de rang plus élevé
    if (
        lieu["address"].get("country_code") in PAYS_VILLES_TERRITOIRES
        and lieu["addresstype"] in {"city", "town", "municipality"}
        and (lieu["category"], lieu["type"]) == ("boundary", "administrative")
    ):
        return False
    sud, nord, *_ = map(float, lieu["boundingbox"])
    return (
        lieu["place_rank"] < rang_minimal
        or lieu["addresstype"] in {"island", "archipelago"}
        or lieu["category"] in {"natural", "water", "waterway"}
        # Un parc naturel, mais pas un site classé de deux kilomètres au plus : la Grand-Place
        or (
            lieu["category"] == "boundary"
            and lieu["type"] != "administrative"
            and nord - sud > 0.02
        )
    )


# « Trento » rend d'abord la province, et « Vlissingen » un centre situé en mer : la ville du même
# nom, si elle est dans ce périmètre, passe devant
def _retenir(resultats: list[dict[str, Any]], adresse: str) -> dict[str, Any]:
    cherche = _sans_accent(adresse.split(",")[0])
    premier = resultats[0]
    if not _est_vaste(premier) and premier["place_rank"] >= RANG_COMMUNE:
        return premier
    sud, nord, ouest, est = map(float, premier["boundingbox"])
    for lieu in resultats[1:]:
        if (
            (lieu["category"], lieu["type"]) == ("boundary", "administrative")
            and lieu["place_rank"] in {RANG_COMMUNE, RANG_COMMUNE + 1}
            and cherche in map(_sans_accent, (lieu.get("namedetails") or {}).values())
            and sud <= float(lieu["lat"]) <= nord
            and ouest <= float(lieu["lon"]) <= est
        ):
            return lieu
    return premier


# Pays d'une adresse hors de France (Nominatim, OpenStreetMap) : la BAN ne couvre que la France
def localiser(adresse: str, *, settings: Settings | None = None) -> Localisation:
    settings = settings or get_settings()
    try:
        with httpx.Client(
            timeout=settings.http_timeout_seconds, headers={"User-Agent": USER_AGENT}
        ) as http:
            response = http.get(
                settings.nominatim_url,
                params={
                    "q": adresse,
                    "format": "jsonv2",
                    "limit": 6,
                    "addressdetails": 1,
                    "namedetails": 1,
                    "accept-language": "fr",
                },
            )
            response.raise_for_status()
    except httpx.HTTPError as error:
        raise GeocodingError(f"Nominatim injoignable : {error}") from error
    resultats = response.json()
    if not resultats:
        raise AdresseIntrouvableError(adresse)
    meilleur = _retenir(resultats, adresse)
    return Localisation(
        libelle=meilleur["display_name"],
        code_pays=meilleur["address"]["country_code"].upper(),
        latitude=float(meilleur["lat"]),
        longitude=float(meilleur["lon"]),
        precise=not _est_vaste(meilleur),
    )


_SURVIE_SQL = """
select *
from gold.fct_survie_region_ue
where code_region = $region and activite in ('ensemble', $activite)
order by activite = 'ensemble'
"""


# Ce que les données ouvertes disent de l'adresse elle-même. Une panne du service des communes ne
# prive pas du prix et du carbone du pays
def lignes_locales(
    localisation: Localisation,
    pays: Pays,
    *,
    activite: str | None = None,
    settings: Settings | None = None,
) -> list[str]:
    settings = settings or get_settings()
    if (rattacher := RATTACHEMENTS.get(localisation.code_pays)) is None:
        return []
    if not localisation.precise:
        return [
            "Survie, diplômés et locaux : non disponibles pour un lieu aussi vaste, préciser une"
            " commune ou une rue"
        ]
    with duckdb.connect(str(settings.duckdb_path), read_only=True) as connection:
        try:
            lieu = rattacher(localisation, connection, settings)
            if lieu is None:
                return [
                    "Survie, diplômés et locaux : non disponibles, commune non reconnue,"
                    " préciser une rue"
                ]
            return [
                f"Commune retenue pour les chiffres locaux : {lieu.commune}",
                _ligne_survie(connection, lieu, pays, activite),
                _ligne_diplomes(connection, lieu, pays),
                *_lignes_locaux(connection, lieu, pays),
                _ligne_puissance(connection, lieu, pays, localisation),
            ]
        except GeocodingError as error:
            logger.warning("%s", error)
            return [
                "Survie, diplômés et locaux : non disponibles, le service qui donne la commune ne"
                " répond pas"
            ]
        except duckdb.CatalogException as error:
            raise DonneesAbsentesError(
                f"couche gold incomplete : {str(error).splitlines()[0]}"
            ) from error


PUISSANCE_ABSENTE = "Puissance disponible : non disponible, aucune source ouverte réutilisable"
# Un poste plus lointain relève plus souvent d'un autre gestionnaire, et y raccorder coûte cher
RAYON_POSTES_KM = 5.0
NB_POSTES = 3
ETATS_POSTE = {
    "forte": ", poste ou réseau amont saturé",
    "partielle": ", poste ou réseau amont sous contrainte",
}
# Mention imposée par la licence de Northern Powergrid
MENTIONS_RESEAU = {"Northern Powergrid": "Supported by Northern Powergrid Open Data"}


def _ligne_puissance(
    connection: duckdb.DuckDBPyConnection,
    lieu: Rattachement,
    pays: Pays,
    localisation: Localisation,
) -> str:
    if pays.code_eurostat not in {"PT", "UK"}:
        return PUISSANCE_ABSENTE
    rows = connection.execute(
        """
        select
            gestionnaire, poste, tension, periode, puissance_mva, contrainte, latitude, longitude
        from gold.fct_puissance_postes_ue
        where pays = $pays and (code_commune is null or code_commune = $commune)
        order by puissance_mva desc, poste
        """,
        {"pays": pays.code_eurostat, "commune": lieu.code_commune},
    ).fetchall()
    if pays.code_eurostat == "PT":
        if not rows:
            return f"Puissance disponible : non disponible, aucun poste à {lieu.commune} (E-REDES)"
        postes = [(None, *row[:6]) for row in rows]
        titre = f"les plus disponibles des postes de {lieu.commune} ({len(rows)} en tout)"
    else:
        ici = (localisation.latitude, localisation.longitude)
        distances = ((_distance_km(*ici, *row[6:]), *row[:6]) for row in rows)
        postes = sorted(p for p in distances if p[0] <= RAYON_POSTES_KM)
        titre = f"postes les plus proches, à {RAYON_POSTES_KM:.0f} km au plus"
        if not postes:
            return (
                "Puissance disponible : non disponible ici ; seuls les postes de Northern"
                " Powergrid et de SSEN sont repris"
            )
    lignes = [f"Puissance disponible, {titre} :"]
    for distance, gestionnaire, poste, tension, periode, puissance, contrainte in postes[
        :NB_POSTES
    ]:
        loin = "" if distance is None else f", à {nombre_fr(distance, 1)} km"
        lignes.append(
            f"  {poste} ({tension} kV{loin}) : {nombre_fr(puissance, 1)} MVA"
            f"{ETATS_POSTE.get(contrainte, '')} ({gestionnaire}, {periode})"
        )
    lignes.append("  Indicatif, sans réservation : seule une demande au gestionnaire engage.")
    if pays.code_eurostat == "UK":
        lignes.append("  L'adresse peut dépendre d'un autre poste, ou d'un autre gestionnaire.")
    lignes += sorted(
        {f"  {MENTIONS_RESEAU[p[1]]}" for p in postes[:NB_POSTES] if p[1] in MENTIONS_RESEAU}
    )
    return "\n".join(lignes)


@dataclass(frozen=True, slots=True)
class Repere:
    critere: str
    nature: str
    unite: str
    producteur: str
    decimales: int = 0


REPERES_LOCAUX = {
    "AT": Repere("terrain", "terrain à bâtir", "€/m²", "Statistik Austria"),
    "BE": Repere("logement", "maison vendue, prix médian", "€", "Statbel"),
    "CH": Repere("logement", "loyer des logements", "CHF/m² par mois", "OFS", 1),
    "DE": Repere("terrain", "terrain prêt à bâtir", "€/m²", "offices statistiques allemands"),
    "ES": Repere("terrain", "terrain urbain", "€/m²", "ministère espagnol du logement"),
    "NL": Repere("logement", "valeur fiscale moyenne d'un logement", "€", "CBS"),
}


def _lire_repere(
    connection: duckdb.DuckDBPyConnection, pays: Pays, critere: str, codes: Sequence[str | None]
) -> tuple[Any, ...] | None:
    return connection.execute(
        """
        select code_zone, zone, periode, valeur, nb_observations, valeur_reference,
            reference_nationale
        from gold.fct_reperes_ue
        where pays = $pays and critere = $critere and list_contains($codes, code_zone)
        order by list_position($codes, code_zone)
        limit 1
        """,
        {"pays": pays.code_eurostat, "critere": critere, "codes": [c for c in codes if c]},
    ).fetchone()


# Le terrain ou le logement dit si le lieu est cher pour son pays, pas ce que coûte un bureau
def _lignes_repere(
    connection: duckdb.DuckDBPyConnection, lieu: Rattachement, pays: Pays
) -> list[str]:
    repere = REPERES_LOCAUX.get(pays.code_eurostat)
    # La province espagnole et le district autrichien ouvrent le code de la commune
    larges = {"AT": lieu.code_commune[:3], "ES": lieu.code_commune[:2]}
    codes = (lieu.code_commune, larges.get(pays.code_eurostat), lieu.code_repli)
    row = repere and _lire_repere(connection, pays, repere.critere, codes)
    if not repere:
        return ["Prix des locaux : non disponible, aucune source ouverte trouvée"]
    if not row:
        return [
            f"Prix des locaux : non disponible, ni {repere.nature} à {lieu.commune}"
            f" ({repere.producteur})"
        ]
    code, zone, periode, valeur, nombre, reference, nationale = row
    endroit = lieu.commune if code == lieu.code_commune else f"zone {zone}"
    ecart = (valeur / reference - 1) * 100
    face = "la moyenne du pays" if nationale else "la commune médiane du pays"
    ventes = f", {nombre_fr(nombre)} vente{'s' if nombre > 1 else ''}" if nombre else ""
    return [
        f"Prix des locaux : non disponible ; à défaut, {repere.nature} ({endroit}) :"
        f" {nombre_fr(valeur, repere.decimales)} {repere.unite}, {ecart:+.0f} % face à {face}"
        f" ({repere.producteur}, {periode}{ventes})",
        "  Dit si le lieu est cher pour le pays, pas le prix d'un bureau ou d'un entrepôt.",
    ]


def _ligne_arrets_belges(
    connection: duckdb.DuckDBPyConnection, lieu: Rattachement, pays: Pays
) -> str:
    ligne = "Survie à 3 ans : non disponible, la Belgique est absente d'Eurostat"
    row = _lire_repere(connection, pays, "arrets", [lieu.code_region])
    if row is None:
        return ligne
    _, zone, annee, part, actifs, part_pays, _ = row
    return (
        f"{ligne} ; à défaut, radiations de la TVA en {annee} : {pourcentage(part)} des"
        f" {nombre_fr(actifs)} assujettis ({zone} ; {pays.pays} : {pourcentage(part_pays)} ;"
        " Statbel)\n"
        "  Un taux d'arrêt sur un an, entreprises de tous âges : il ne se compare pas à une survie."
    )


def _ligne_survie(
    connection: duckdb.DuckDBPyConnection, lieu: Rattachement, pays: Pays, activite: str | None
) -> str:
    if pays.code_eurostat == "LU":
        return (
            "Survie à 3 ans : ne départage aucune adresse, le Luxembourg ne forme qu'une seule"
            " région (Eurostat)"
        )
    if pays.code_eurostat == "BE":
        return _ligne_arrets_belges(connection, lieu, pays)
    survie = lire_survie_region(connection, lieu.code_region, activite)
    if survie is None:
        producteur = PRODUCTEURS_SURVIE.get(pays.code_eurostat, "Eurostat")
        return f"Survie à 3 ans : non disponible dans cette région ({producteur})"
    return formater_survie_region(survie, pays, activite)


PRODUCTEURS_SURVIE = {"UK": "ONS", "CH": "OFS"}
PRODUCTEURS_DIPLOMES = {
    "AT": "Statistik Austria, effectif déduit de la part publiée",
    "BE": "Statbel",
    "CH": "OFS, estimation sur échantillon",
    "DE": "Zensus, estimation sur échantillon",
    "ES": "INE",
    "IE": "CSO",
    "IT": "Istat",
    "NL": "CBS, estimation provisoire sur échantillon",
    "PT": "INE",
    "UK": "ONS, estimation sur échantillon",
}


def _ligne_diplomes(connection: duckdb.DuckDBPyConnection, lieu: Rattachement, pays: Pays) -> str:
    row = connection.execute(
        """
        select
            nb_diplomes, part_diplomes, part_diplomes_pays, population_reference, annee,
            code_commune
        from gold.fct_diplomes_commune_ue
        where pays = $pays and code_commune in ($commune, $repli)
        order by code_commune = $commune desc
        """,
        {
            "pays": pays.code_eurostat,
            "commune": lieu.code_commune,
            "repli": lieu.code_repli or lieu.code_commune,
        },
    ).fetchone()
    if row is None:
        return f"Diplômés du supérieur : non disponibles pour {lieu.commune}"
    nombre, part, part_pays, population, annee, code = row
    commune = code == lieu.code_commune
    zone = f"à {lieu.commune}" if commune else f"dans {lieu.repli}"
    # L'enquête de l'ONS s'arrête à la Grande-Bretagne
    nord = code.startswith("N09")
    reference = "Irlande du Nord" if nord else pays.pays
    producteur = "NISRA, recensement" if nord else PRODUCTEURS_DIPLOMES[pays.code_eurostat]
    effectif = "" if nombre is None else f"{nombre_fr(nombre)} "
    return (
        f"Diplômés du supérieur : {effectif}{zone}, {pourcentage(part)} des"
        f" {population} ({reference} : {pourcentage(part_pays)} ; {producteur}, {annee})\n"
        f"  Habitants {'de la commune seulement' if commune else 'de ce territoire'}, pas la"
        " zone à 45 min donnée pour la France."
    )


# Ce que l'administration fiscale compte comme loyer annuel, à une date qui peut être ancienne
def _lignes_valeurs_locatives(
    connection: duckdb.DuckDBPyConnection, lieu: Rattachement, pays: Pays
) -> list[str]:
    rows = connection.execute(
        """
        select type_local, date_valeur, nb_locaux, valeur_m2_an, valeur_m2_an_pays
        from gold.fct_valeurs_locatives
        where pays = $pays and code_zone = $zone
        order by type_local
        """,
        {"pays": pays.code_eurostat, "zone": lieu.code_commune},
    ).fetchall()
    monnaie, producteur = VALEURS_LOCATIVES[pays.code_eurostat]
    if not rows:
        return [f"Loyer des locaux : non disponible pour {lieu.commune} ({producteur})"]
    lignes = [f"Loyer estimé par l'administration fiscale à {lieu.commune} ({producteur}) :"]
    for type_local, date_valeur, nombre, valeur, valeur_pays in rows:
        ligne = f"  {type_local} : {nombre_fr(valeur)} {monnaie}/m² par an"
        if valeur_pays:
            ecart = (valeur / valeur_pays - 1) * 100
            ligne += f", {ecart:+.0f} % face à la moyenne d'Angleterre et du pays de Galles"
        if nombre:
            ligne += f", médiane de {nombre_fr(nombre)} surfaces"
        lignes.append(f"{ligne}, au niveau de {date_valeur:%m/%Y}")
    lignes.append("  Une base d'impôt à la date indiquée, pas le loyer demandé aujourd'hui.")
    return lignes


VALEURS_LOCATIVES = {
    "IE": ("€", "Tailte Éireann"),
    "UK": ("£", "Valuation Office Agency"),
}


def _lignes_locaux(
    connection: duckdb.DuckDBPyConnection, lieu: Rattachement, pays: Pays
) -> list[str]:
    if pays.code_eurostat in VALEURS_LOCATIVES:
        return _lignes_valeurs_locatives(connection, lieu, pays)
    if lieu.code_cadastral is None:
        return _lignes_repere(connection, lieu, pays)
    rows = connection.execute(
        """
        select
            type_local, semestre, nb_zones, vente_min_eur_m2, vente_max_eur_m2,
            vente_mediane_eur_m2, vente_mediane_pays_eur_m2, loyer_min_eur_m2_mois,
            loyer_max_eur_m2_mois
        from gold.fct_prix_locaux_italie
        where code_cadastral = $commune
        order by type_local
        """,
        {"commune": lieu.code_cadastral},
    ).fetchall()
    if not rows:
        return [f"Prix des locaux : non disponible pour {lieu.commune} (OMI)"]
    lignes = [f"Prix des locaux à {lieu.commune} (Agenzia delle Entrate, OMI, {rows[0][1]}) :"]
    for type_local, _, zones, bas, haut, mediane, mediane_pays, loyer_bas, loyer_haut in rows:
        ecart = (mediane / mediane_pays - 1) * 100
        ligne = (
            f"  {type_local} : de {nombre_fr(bas)} à {nombre_fr(haut)} €/m² à l'achat selon la zone"
            f" ({zones} zone{'s' if zones > 1 else ''}), médiane {nombre_fr(mediane)} €/m²,"
            f" {ecart:+.0f} % face à la zone italienne médiane"
        )
        if loyer_bas is None:
            ligne += " ; loyer non disponible"
        else:
            ligne += (
                f" ; loyer de {nombre_fr(loyer_bas, 1)} à {nombre_fr(loyer_haut, 1)} €/m² par mois"
            )
        lignes.append(ligne)
    lignes.append(
        "  Estimations de l'administration, pas des ventes ; la zone de l'adresse n'est pas située."
    )
    return lignes


# Le secteur du projet s'il compte assez de créations, sinon toutes activités
def lire_survie_region(
    connection: duckdb.DuckDBPyConnection, region: str | None, activite: str | None = None
) -> SurvieRegion | None:
    resultat = connection.execute(_SURVIE_SQL, {"region": region, "activite": activite or ""})
    row = resultat.fetchone()
    if row is None:
        return None
    valeurs = dict(zip([d[0] for d in resultat.description], row, strict=True))
    return SurvieRegion(**{cle: valeurs[cle] for cle in SurvieRegion.__dataclass_fields__})


SECTEURS_EUROSTAT = {
    "industrie": "l'industrie hors construction",
    "logistique": "les transports et l'entreposage",
    "data-center": "l'information et la communication",
}
POSITIONS_PAYS = {
    "au-dessus": "plus que la moyenne du pays",
    "comparable": "comme la moyenne du pays",
    "en dessous": "moins que la moyenne du pays",
}


def formater_survie_region(s: SurvieRegion, pays: Pays, activite: str | None) -> str:
    if s.activite != "ensemble":
        perimetre = f"dans {SECTEURS_EUROSTAT[s.activite]}"
    elif activite in SECTEURS_EUROSTAT:
        perimetre = (
            f"toutes activités, faute d'assez de créations dans {SECTEURS_EUROSTAT[activite]}"
            if s.a_activites_egales
            else "toutes activités, le secteur n'étant pas publié par région"
        )
    else:
        perimetre = "toutes activités"
    nombre = "" if s.nb_creations is None else f"{nombre_fr(s.nb_creations)} "
    position = "" if s.position_pays is None else f", {POSITIONS_PAYS[s.position_pays]}"
    if position and s.a_activites_egales:
        position += " à activités égales"
    producteur = PRODUCTEURS_SURVIE.get(pays.code_eurostat, "Eurostat")
    lignes = [
        f"Survie à 3 ans : {pourcentage(s.part_active)} des {nombre}entreprises"
        f" créées en {s.annee_creation} dans la région {s.libelle_region} ({perimetre}) étaient"
        f" encore actives en {s.annee_constat}{position}"
        f" ({pays.pays} : {pourcentage(s.part_active_pays)} ; {producteur})",
        "  Pour information : une seule génération, avec ou sans salarié. Ce n'est ni la mesure"
        " donnée pour la France, ni un chiffre à comparer d'un pays à l'autre.",
    ]
    if not s.a_activites_egales:
        lignes.append("  Un écart au pays peut venir des activités créées ici, pas du lieu.")
    if s.recodee:
        lignes.append(
            "  Le code de la région a changé entre les deux années : taux recalculé, à un"
            " changement de périmètre près."
        )
    return "\n".join(lignes)


_PAYS_SQL = """
select *
from gold.fct_pays_ue
where iso2 = $iso2
  and $conso >= conso_min_mwh
  and (conso_max_mwh is null or $conso < conso_max_mwh)
"""

# Sans `--conso`, la même tranche par défaut que pour la France : moins de 20 MWh par an
CONSO_DEFAUT_MWH = 10.0


def lire_pays(
    code_pays: str,
    *,
    conso_mwh: float | None = None,
    settings: Settings | None = None,
    database: Path | None = None,
) -> tuple[Pays, Pays | None]:
    path = database or (settings or get_settings()).duckdb_path
    conso = CONSO_DEFAUT_MWH if conso_mwh is None else conso_mwh
    if not Path(path).exists():
        raise DonneesAbsentesError(f"warehouse introuvable : {path}")
    with duckdb.connect(str(path), read_only=True) as connection:

        def ligne(iso2: str) -> Pays | None:
            resultat = connection.execute(_PAYS_SQL, {"iso2": iso2, "conso": conso})
            row = resultat.fetchone()
            if row is None:
                return None
            valeurs = dict(zip([d[0] for d in resultat.description], row, strict=True))
            return Pays(**{cle: valeurs[cle] for cle in Pays.__dataclass_fields__})

        try:
            pays = ligne(code_pays)
            france = ligne("FR") if code_pays != "FR" else None
        except duckdb.CatalogException as error:
            raise DonneesAbsentesError(
                f"couche gold incomplete : {str(error).splitlines()[0]}"
            ) from error
    if pays is None:
        raise PaysNonCouvertError(
            f"pays {code_pays} non couvert (Union européenne, Royaume-Uni et Suisse) ou absent des"
            " données (lancer refresh)"
        )
    return pays, france


PRODUCTEURS_PRIX = {
    "CH": "ElCom, médiane des tarifs communaux d'un profil type, au change moyen",
    "UK": "DESNZ, au change moyen",
}


def _prix(p: Pays) -> str:
    if p.prix_reference_eur_kwh is None:
        return "non publié"
    return f"{p.prix_reference_eur_kwh:.4f}".replace(".", ",") + " €/kWh HTVA"


def _ecart(valeur: float | None, reference: float | None) -> str:
    if valeur is None or not reference:
        return ""
    ecart = (valeur / reference - 1) * 100
    return f" ({'+' if ecart >= 0 else '-'}{abs(ecart):.0f} % par rapport à la France)"


def formater_europe(
    localisation: Localisation, pays: Pays, france: Pays | None, locales: Sequence[str] = ()
) -> str:
    lignes = [localisation.libelle, f"Pays : {pays.pays} ({pays.code_eurostat})", ""]
    prix = f"Prix moyen : {_prix(pays)} pour la tranche {pays.code_tranche}"
    prix += f" ({pays.libelle_tranche} ; {PRODUCTEURS_PRIX.get(pays.code_eurostat, 'Eurostat')}"
    if pays.dernier_semestre is None:
        prix += ")"
    elif pays.premier_semestre_reference != pays.dernier_semestre:
        prix += f", {pays.premier_semestre_reference} – {pays.dernier_semestre})"
    else:
        prix += f", {pays.dernier_semestre})"
    if france is not None:
        prix += _ecart(pays.prix_reference_eur_kwh, france.prix_reference_eur_kwh)
    lignes.append(prix)
    if pays.intensite_g_co2e_kwh is None:
        lignes.append("Électricité décarbonée : non disponible (Ember)")
    else:
        oui = "oui" if pays.est_decarbone else "non"
        position = "sous le" if pays.est_decarbone else "au-dessus du"
        carbone = (
            f"Électricité décarbonée : {oui}, {pays.intensite_g_co2e_kwh:.0f} gCO₂e/kWh en cycle"
            f" de vie (Ember, {pays.annee_carbone}), {position} seuil de"
            f" {SEUIL_DECARBONE_G_CO2E_KWH:.0f} gCO₂e/kWh"
        )
        if france is not None and france.intensite_g_co2e_kwh is not None:
            carbone += f" ; France : {france.intensite_g_co2e_kwh:.0f} selon Ember"
        lignes.append(carbone)
    lignes += locales
    lignes.append(
        "À savoir : le prix et le carbone de l'électricité sont des moyennes nationales. Le"
        " prix varie selon le pays et la consommation ; le carbone est celui de la production du"
        " pays, sans les échanges aux frontières."
    )
    return "\n".join(lignes)
