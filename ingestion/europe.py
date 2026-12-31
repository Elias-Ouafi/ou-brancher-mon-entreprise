from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import duckdb
import httpx

from ingestion.config import Settings, get_settings
from ingestion.diagnostic import DonneesAbsentesError
from ingestion.diagnostic.formats import nombre_fr, pourcentage
from ingestion.extract_odre import USER_AGENT
from ingestion.geocode import AdresseIntrouvableError, GeocodingError
from ingestion.regions_ue import REGION_PAR_PAYS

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
    # Province (ISO 3166-2) et noms où chercher la commune, pour la région d'une adresse italienne
    code_province: str | None = None
    communes: tuple[str, ...] = ()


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


# Pour un hameau, la commune n'est que dans le libellé, avant la province : celle de Cagliari porte
# le nom d'une commune, d'où l'arrêt. Lu depuis la province : un commerce peut porter le nom d'une
# autre commune
def _communes_possibles(lieu: dict[str, str], libelle: str) -> tuple[str, ...]:
    noms = [lieu[cle] for cle in ("city", "town", "village") if cle in lieu]
    parties = libelle.split(", ")
    if lieu.get("county") in parties:
        parties = parties[: parties.index(lieu["county"])]
    return (*noms, *reversed(parties))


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
                    "limit": 1,
                    "addressdetails": 1,
                    "accept-language": "fr",
                },
            )
            response.raise_for_status()
    except httpx.HTTPError as error:
        raise GeocodingError(f"Nominatim injoignable : {error}") from error
    resultats = response.json()
    if not resultats:
        raise AdresseIntrouvableError(adresse)
    meilleur = resultats[0]
    lieu = meilleur["address"]
    return Localisation(
        libelle=meilleur["display_name"],
        code_pays=lieu["country_code"].upper(),
        latitude=float(meilleur["lat"]),
        longitude=float(meilleur["lon"]),
        # La Vallée d'Aoste n'a pas de province, seulement une région
        code_province=lieu.get("ISO3166-2-lvl6") or lieu.get("ISO3166-2-lvl4"),
        communes=_communes_possibles(lieu, meilleur["display_name"]),
    )


_SURVIE_SQL = """
select *
from gold.fct_survie_region_ue
where code_region = $region and activite in ('ensemble', $activite)
order by activite = 'ensemble'
"""


# Une panne du service des régions ne prive pas du prix et du carbone du pays
def ligne_survie_region(
    localisation: Localisation,
    pays: Pays,
    *,
    activite: str | None = None,
    settings: Settings | None = None,
) -> str | None:
    settings = settings or get_settings()
    if (trouver_region := REGION_PAR_PAYS.get(localisation.code_pays)) is None:
        return None
    with duckdb.connect(str(settings.duckdb_path), read_only=True) as connection:
        try:
            region = trouver_region(localisation, connection, settings)
            survie = region and lire_survie_region(connection, region, activite)
        except GeocodingError as error:
            logger.warning("%s", error)
            return "Survie à 3 ans : non disponible, le service qui donne la région ne répond pas"
        except duckdb.CatalogException as error:
            raise DonneesAbsentesError(
                f"couche gold incomplete : {str(error).splitlines()[0]}"
            ) from error
    if region is None:
        return "Survie à 3 ans : non disponible, région de l'adresse non reconnue"
    if not survie:
        return "Survie à 3 ans : non disponible dans cette région (Eurostat)"
    return formater_survie_region(survie, pays, activite)


# Le secteur du projet s'il compte assez de créations, sinon toutes activités
def lire_survie_region(
    connection: duckdb.DuckDBPyConnection, region: str, activite: str | None = None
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
    localisation: Localisation, pays: Pays, france: Pays | None, survie: str | None = None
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
    if survie is not None:
        lignes.append(survie)
    lignes.append(
        "À savoir : prix et carbone sont des moyennes nationales. Le prix varie selon le pays et"
        " la consommation ; le carbone est celui de la production du pays, sans les échanges aux"
        " frontières."
    )
    return "\n".join(lignes)
