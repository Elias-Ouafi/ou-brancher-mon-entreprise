from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import duckdb

from ingestion.diagnostic.formats import distance_fr, nombre_court, nombre_fr
from ingestion.diagnostic.lecture import _seuil
from ingestion.diagnostic.modeles import DonneesAbsentesError
from ingestion.diagnostic.requetes import _DISTANCE_KM_SQL

# Zone agricole ou naturelle du document d'urbanisme, et reconversion déjà prévue en logements ou
# en espace naturel : un site d'activité n'y a pas sa place
ZONES_ECARTEES = ("A", "N")
RECONVERSIONS_ECARTEES = ("habitat", "renaturation")

LIMITE = (
    "Compatible veut dire : assez grand, non reconverti, ni en zone agricole ou naturelle, ni"
    " promis à des logements ou à la renaturation. Cela ne prouve ni la capacité électrique au"
    " poste, ni la disponibilité du terrain, ni le droit d'y construire (document d'urbanisme à"
    " lire), ni l'état du sol. Cartofriches n'est pas exhaustif ; les surfaces sont celles de"
    " l'unité foncière. Aucun classement : les sites sont rangés par commune."
)

_FRICHES_SQL = """
select
    site_nom, commune, code_insee_commune, statut, surface_m2, type_zone_urbanisme,
    pollution_sol, reconversion_prevue, latitude, longitude
from gold.fct_friches
where (code_insee_commune like $departement || '%')
    and surface_m2 >= $surface
    and coalesce(type_zone_urbanisme, '') not in (select unnest($zones))
    and coalesce(reconversion_prevue, '') not in (select unnest($reconversions))
order by commune, site_nom, surface_m2
"""

_CLES_EN_MAIN_SQL = """
select commune, code_insee_commune, maturite_site, latitude, longitude
from gold.sites_cles_en_main
where code_departement = $departement
order by commune
"""

_ZONE_PROCHE_SQL = f"""
select zone, priorite, annee_capacite, {_DISTANCE_KM_SQL} as distance_km
from gold.zones_raccordement_rte
where priorite in ('P1', 'P2')
order by distance_km
limit 1
"""


@dataclass(frozen=True, slots=True)
class Site:
    # `cle_en_main` ou `friche`
    type_site: str
    commune: str
    code_insee_commune: str
    nom: str | None
    surface_m2: float | None
    precision: str
    zone_rte: str | None


@dataclass(frozen=True, slots=True)
class Recherche:
    departement: str
    surface_min_m2: float
    puissance_mw: float | None
    raccordement: str | None
    sites: list[Site]


def chercher_sites(
    database: Path,
    departement: str,
    *,
    surface_m2: float | None = None,
    puissance_mw: float | None = None,
) -> Recherche:
    if not Path(database).exists():
        raise DonneesAbsentesError(f"warehouse introuvable : {database}")
    departement = departement.strip().upper().zfill(2)
    surface = surface_m2 or 10_000
    try:
        with duckdb.connect(str(database), read_only=True) as connection:
            connu = connection.execute(
                "select count(*) from etoile.dim_departement_region where code_departement = ?",
                [departement],
            ).fetchone()[0]
            if not connu:
                raise ValueError(f"département inconnu : {departement}")

            def zone(latitude: float, longitude: float) -> str | None:
                # Corse et outre-mer : aucune zone RTE
                if departement.startswith(("2A", "2B", "97")):
                    return None
                ligne = connection.execute(
                    _ZONE_PROCHE_SQL, {"latitude": latitude, "longitude": longitude}
                ).fetchone()
                if ligne is None:
                    return None
                nom, priorite, annee, km = ligne
                return f"{nom} ({priorite}, {annee}) {distance_fr(km)}"

            sites = [
                Site(
                    "cle_en_main", commune, code, None, None, f"prêt en {maturite}", zone(lat, lon)
                )
                for commune, code, maturite, lat, lon in connection.execute(
                    _CLES_EN_MAIN_SQL, {"departement": departement}
                ).fetchall()
            ]
            for (
                nom,
                commune,
                code,
                statut,
                m2,
                urba,
                pollution,
                prevu,
                lat,
                lon,
            ) in connection.execute(
                _FRICHES_SQL,
                {
                    "departement": departement,
                    "surface": surface,
                    "zones": list(ZONES_ECARTEES),
                    "reconversions": list(RECONVERSIONS_ECARTEES),
                },
            ).fetchall():
                details = [statut or "statut inconnu", f"zone {urba}" if urba else "zonage inconnu"]
                if pollution and pollution.startswith("pollution"):
                    details.append(pollution)
                if prevu and prevu != "inconnu":
                    details.append(f"reconversion prévue : {prevu}")
                sites.append(
                    Site("friche", commune, code, nom, m2, ", ".join(details), zone(lat, lon))
                )
            seuil = None if puissance_mw is None else _seuil(connection, puissance_mw, departement)
    except duckdb.CatalogException as error:
        raise DonneesAbsentesError(
            f"couche gold incomplete : {str(error).splitlines()[0]}"
        ) from error
    return Recherche(
        departement=departement,
        surface_min_m2=surface,
        puissance_mw=puissance_mw,
        raccordement=None if seuil is None else f"{seuil.domaine_tension}, {seuil.gestionnaire}",
        sites=sites,
    )


def formater_sites(recherche: Recherche) -> str:
    r = recherche
    cles = [s for s in r.sites if s.type_site == "cle_en_main"]
    friches = [s for s in r.sites if s.type_site == "friche"]
    lignes = [f"SITES DU DÉPARTEMENT {r.departement} — {nombre_fr(r.surface_min_m2)} m² au moins"]
    if r.raccordement:
        lignes.append(
            f"À {nombre_court(r.puissance_mw)} MW : {r.raccordement} (le même pour tous ces sites)"
        )
    lignes += [
        "",
        f"Sites industriels clés en main, France 2030 : {len(cles)} (surface non publiée)",
    ]
    for s in cles:
        zone = f" ; zone RTE {s.zone_rte}" if s.zone_rte else ""
        lignes.append(f"  {s.commune} : {s.precision}{zone}")
    lignes += ["", f"Friches compatibles (Cartofriches) : {len(friches)}"]
    for s in friches:
        zone = f" ; zone RTE {s.zone_rte}" if s.zone_rte else ""
        lignes.append(
            f"  {s.commune} : {s.nom}, {nombre_fr((s.surface_m2 or 0) / 10_000, 1)} ha"
            f" ({s.precision}){zone}"
        )
    lignes += ["", f"Limite : {LIMITE}"]
    return "\n".join(lignes)


def sites_en_csv(recherche: Recherche) -> str:
    sortie = io.StringIO()
    ecrivain = csv.writer(sortie, delimiter=";", lineterminator="\n")
    ecrivain.writerow(list(Site.__dataclass_fields__))
    for site in recherche.sites:
        ecrivain.writerow(list(asdict(site).values()))
    return sortie.getvalue()


def sites_en_json(recherche: Recherche) -> str:
    return json.dumps({**asdict(recherche), "limite": LIMITE}, ensure_ascii=False, indent=2)
