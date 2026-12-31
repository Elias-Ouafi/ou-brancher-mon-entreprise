from __future__ import annotations

import logging
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import httpx

from ingestion.config import Settings, get_settings
from ingestion.diagnostic import DonneesAbsentesError
from ingestion.diagnostic.formats import nombre_fr, pourcentage
from ingestion.extract_odre import USER_AGENT
from ingestion.geocode import AdresseIntrouvableError, GeocodingError
from ingestion.regions_ue import RATTACHEMENTS, Rattachement

logger = logging.getLogger(__name__)

# Seuil de la taxonomie européenne, le même que pour la France
SEUIL_DECARBONE_G_CO2E_KWH = 100.0


class HorsUnionEuropeenneError(GeocodingError):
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
    nb_creations: int
    part_active: float
    part_active_pays: float
    position_pays: str
    recodee: bool


# 15 pour Rome et Madrid, 16 pour les autres communes
RANG_COMMUNE = 15


def _sans_accent(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte.strip().casefold())
    return "".join(c for c in decompose if not unicodedata.combining(c))


# Une province, une île, une vallée ou un lac : son centre tombe dans une commune quelconque. Au
# rang 14, un regroupement de communes, sauf aux Pays-Bas où c'est la commune elle-même
def _est_vaste(lieu: dict[str, Any]) -> bool:
    rang_minimal = 14 if lieu["address"].get("country_code") == "nl" else RANG_COMMUNE
    return (
        lieu["place_rank"] < rang_minimal
        or lieu["addresstype"] in {"island", "archipelago"}
        or lieu["category"] in {"natural", "water", "waterway"}
        or (lieu["category"] == "boundary" and lieu["type"] != "administrative")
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
            survie = lire_survie_region(connection, lieu.code_region, activite)
            return [
                f"Commune retenue pour les chiffres locaux : {lieu.commune}",
                "Survie à 3 ans : non disponible dans cette région (Eurostat)"
                if survie is None
                else formater_survie_region(survie, pays, activite),
                _ligne_diplomes(connection, lieu, pays),
                *_lignes_locaux(connection, lieu),
                "Puissance disponible : non disponible, aucune source ouverte réutilisable",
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


PRODUCTEURS_DIPLOMES = {
    "ES": "INE",
    "IT": "Istat",
    "NL": "CBS, estimation provisoire sur échantillon",
}


def _ligne_diplomes(connection: duckdb.DuckDBPyConnection, lieu: Rattachement, pays: Pays) -> str:
    row = connection.execute(
        """
        select nb_diplomes, part_diplomes, part_diplomes_pays, population_reference, annee
        from gold.fct_diplomes_commune_ue
        where pays = $pays and code_commune = $commune
        """,
        {"pays": pays.code_eurostat, "commune": lieu.code_commune},
    ).fetchone()
    if row is None:
        return f"Diplômés du supérieur : non disponibles pour {lieu.commune}"
    nombre, part, part_pays, population, annee = row
    return (
        f"Diplômés du supérieur : {nombre_fr(nombre)} à {lieu.commune}, {pourcentage(part)} des"
        f" {population} ({pays.pays} : {pourcentage(part_pays)} ;"
        f" {PRODUCTEURS_DIPLOMES[pays.code_eurostat]}, {annee})\n"
        "  Habitants de la commune seulement, pas la zone à 45 min donnée pour la France."
    )


def _lignes_locaux(connection: duckdb.DuckDBPyConnection, lieu: Rattachement) -> list[str]:
    if lieu.code_cadastral is None:
        return ["Prix des locaux : non disponible, aucune source ouverte trouvée"]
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
        )
    else:
        perimetre = "toutes activités"
    lignes = [
        f"Survie à 3 ans : {pourcentage(s.part_active)} des {nombre_fr(s.nb_creations)} entreprises"
        f" créées en {s.annee_creation} dans la région {s.libelle_region} ({perimetre}) étaient"
        f" encore actives en {s.annee_constat}, {POSITIONS_PAYS[s.position_pays]} à activités"
        f" égales ({pays.pays} : {pourcentage(s.part_active_pays)} ; Eurostat)",
        "  Pour information : une seule génération, avec ou sans salarié. Ce n'est ni la mesure"
        " donnée pour la France, ni un chiffre à comparer d'un pays à l'autre.",
    ]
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
        raise HorsUnionEuropeenneError(
            f"pays {code_pays} hors de l'Union européenne ou absent des données (lancer refresh)"
        )
    return pays, france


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
    prix += f" ({pays.libelle_tranche} ; Eurostat"
    prix += f", {pays.premier_semestre_reference} – {pays.dernier_semestre})"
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
