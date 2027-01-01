"""Démo en ligne de la carte : un dossier statique, à publier à la main sur GitHub Pages."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from html import escape
from pathlib import Path
from typing import Any

import duckdb

from ingestion.config import Settings
from ingestion.diagnostic import (
    Diagnostic,
    DiagnosticIndisponibleError,
    completer_en_ligne,
    lire_diagnostic,
    phrase_verdict,
    verdict,
)
from ingestion.diagnostic.chargements import PARIS_TZ, SOURCES_CHARGEES
from ingestion.extract_geo import CONTOURS_JEU, PAYS_JEU, dernier_geojson
from ingestion.geocode import geocode
from ingestion.urbanisme import CATEGORIES
from reporting import carte, charte, contrat_carte

DEPOT = "https://github.com/Elias-Ouafi/ou-brancher-mon-entreprise"
# Adresse de publication : les aperçus de partage exigent une URL absolue
URL = "https://elias-ouafi.github.io/ou-brancher-mon-entreprise/"
PAGE = Path(__file__).with_name("page_vitrine")
# Sa page d'origine a disparu : la licence CC0 ne se vérifie plus
SONS_EXCLUS = frozenset({"grave"})
CREDIT_IMAGE = (
    "Sources, données modifiées : RTE, ODRÉ, Enedis, IGN, Insee, ADEME, Géorisques, Cerema, DGFiP,"
    " Eurostat ; contours © les contributeurs d'OpenStreetMap (ODbL) ; Natural Earth."
)


@dataclass(frozen=True, slots=True)
class Exemple:
    id: str
    nom: str
    adresse: str
    puissance_mw: float


# Lieux publics ou voies d'activité, jamais un particulier. Ni surface ni ventes voisines (DVF)
EXEMPLES = (
    Exemple("dunkerque", "Dunkerque", "Place Charles Valentin 59140 Dunkerque", 12),
    Exemple("ajaccio", "Ajaccio", "Cours Napoléon 20000 Ajaccio", 5),
    Exemple("gellainville", "Gellainville", "Avenue Gustave Eiffel 28630 Gellainville", 12),
    Exemple("henin-beaumont", "Hénin-Beaumont", "Place Jean Jaurès 62110 Hénin-Beaumont", 45),
    Exemple("paris", "Paris, bois de Vincennes", "1 Route de la Pyramide 75012 Paris", 12),
)

# Champ d'échec du diagnostic → source à nommer
SOURCES_A_LA_DEMANDE = {
    "risques_erreur": "risques (Géorisques)",
    "voisinage_erreur": "sites Seveso et sols pollués (Géorisques)",
    "urbanisme_erreur": "zonage et plans de prévention (Géoportail de l'urbanisme)",
    "reseau_hta_erreur": "lignes HTA (Enedis)",
    "eau_erreur": "restrictions d'eau (VigiEau)",
    "solaire_erreur": "bâtiment et solaire (BD TOPO, PVGIS)",
    "image_site_erreur": "vue aérienne (IGN)",
    "acces_routier_erreur": "accès routier (IGN)",
    "zones_activite_erreur": "zones d'activité (IGN)",
    "main_oeuvre_erreur": "zone à 45 min (IGN)",
}

# Jeux que la carte affiche sans qu'ils entrent dans un diagnostic
AUTRES_CHARGEMENTS = {
    "sites_production": "sites de production ODRÉ",
    "edf_sei_production": "production EDF SEI",
    "ports_fret": "ports SDES",
    "aeroports_fret": "aéroports DGAC",
    "chantiers_rail_route": "chantiers rail-route SNCF Réseau",
    "etudiants_commune": "étudiants",
    "zones_emploi": "zones d'emploi Insee",
    "communes_centres": "communes geo.api.gouv.fr",
    "ember_intensite_carbone": "carbone par pays Ember",
    "eurostat_nrg_pc_205_ue": "prix Eurostat par pays",
    "eurostat_bd_hgnace_r": "survie Eurostat par région",
    "survie_nationale": "survie, autres pays",
    "prix_hors_ue": "prix de l'électricité hors UE",
    "diplomes_commune_ue": "diplômes, autres pays",
    "omi_prix_locaux": "locaux en Italie",
    "valeurs_locatives": "valeurs locatives",
    "reperes_ue": "logements et terrains, autres pays",
    "puissance_postes_ue": "postes sources, autres pays",
}
FONDS = {CONTOURS_JEU: "contours des départements", PAYS_JEU: "pays Natural Earth"}


class VitrineIncompleteError(DiagnosticIndisponibleError):
    pass


@dataclass(frozen=True, slots=True)
class Analyse:
    exemple: Exemple
    diagnostic: Diagnostic
    manques: list[str]


# Une source muette ou lue en partie : la carte ne montrerait rien, ce qui se lirait « rien trouvé »
def sources_manquantes(d: Diagnostic) -> list[str]:
    manques = [nom for champ, nom in SOURCES_A_LA_DEMANDE.items() if getattr(d, champ) is not None]
    # Repli sur l'export par commune, sans erreur
    if d.risques is not None and d.risques.maille != "adresse":
        manques.insert(0, SOURCES_A_LA_DEMANDE["risques_erreur"])
    if (u := d.urbanisme) and (u.zones is None or len(u.familles_lues) < len(CATEGORIES)):
        manques.append(f"{SOURCES_A_LA_DEMANDE['urbanisme_erreur']}, en partie")
    if any(a.duree_min is None for a in d.acces_routier or []):
        manques.append("temps de trajet (IGN), en partie")
    return manques + [
        f"{nom} (non chargé)" for jeu, nom in SOURCES_CHARGEES.items() if jeu not in d.chargements
    ]


# Sans eux, la carte locale se dessine quand même, à plat ou sans le monde. Une ou deux cases du
# littoral n'ont jamais d'altitude : le relief manque au-delà d'une case sur vingt
def fonds_manquants(donnees: dict[str, Any]) -> list[str]:
    altitudes = [c[4] for c in donnees["cases"] if len(c) == 9]
    a_plat = altitudes.count(None) > len(altitudes) / 20
    return ["relief (IGN)"] * a_plat + ["pays (Natural Earth)"] * (donnees["monde"] is None)


def analyser(exemple: Exemple, settings: Settings) -> Analyse:
    diagnostic = completer_en_ligne(
        lire_diagnostic(
            geocode(exemple.adresse, settings=settings),
            puissance_mw=exemple.puissance_mw,
            settings=settings,
        ),
        settings=settings,
    )
    # Cartofriches porte parfois le nom d'une personne : la page affiche alors la surface seule
    friches = [replace(f, nom="") for f in diagnostic.friches]
    return Analyse(exemple, replace(diagnostic, friches=friches), sources_manquantes(diagnostic))


def _periode(jours: Iterable[date]) -> str:
    premier, dernier = min(jours := list(jours)), max(jours)
    if premier == dernier:
        return f"le {premier:%d/%m/%Y}"
    return f"du {premier:%d/%m/%Y} au {dernier:%d/%m/%Y}"


# Jeu → dernier chargement, pour tout ce que la page affiche
def lire_dates(settings: Settings) -> dict[str, date]:
    dates = {}
    with duckdb.connect(str(settings.duckdb_path), read_only=True) as connection:
        presentes = {
            nom
            for (nom,) in connection.execute(
                "select table_name from information_schema.tables where table_schema = 'bronze'"
            ).fetchall()
        }
        for jeu in (*SOURCES_CHARGEES, *AUTRES_CHARGEMENTS):
            if jeu in presentes:
                (dernier,) = connection.execute(
                    f"select max(ingested_at_utc) from bronze.{jeu}"
                ).fetchone()
                if dernier is not None:
                    dates[jeu] = dernier.astimezone(PARIS_TZ).date()
    for jeu in FONDS:
        if fichier := dernier_geojson(jeu, settings):
            dates[jeu] = date.fromisoformat(fichier.parent.name.removeprefix("ingest_date="))
    return dates


# Ce qui dérive d'une base ODbL est offert sous la même licence
def donnees_odbl(donnees: dict[str, Any]) -> dict[str, Any]:
    return {
        "licence": "ODbL 1.0, https://opendatacommons.org/licenses/odbl/1-0/",
        "sources": [
            "Contours administratifs, data.gouv.fr, d'après IGN Admin Express et"
            " © les contributeurs d'OpenStreetMap",
            "Chantiers de transport combiné, SNCF Réseau",
        ],
        "methode": f"{DEPOT}/blob/main/ingestion/hexagones.py",
        "genere_le": donnees["genereLe"],
        "grilles": donnees["grilles"],
        # Une case française a neuf valeurs, dont le département en quatrième et le centre
        "cases": [
            {"grille": c[0], "colonne": c[1], "ligne": c[2], "departement": c[3]}
            | {"latitude": c[6], "longitude": c[7]}
            for c in donnees["cases"]
            if len(c) == 9
        ],
        "poles_rail_route": [
            {"nom": p["n"], "departement": p["c"], "voies_m": p["ml"], "case": p["case"]}
            | {"manutention": p["eng"]}
            for p in donnees["fret"]
            if p["m"] == "rail"
        ],
    }


def _page(
    donnees: dict[str, Any],
    analyses: list[Analyse],
    dates: dict[str, date],
    *,
    poids: int,
    settings: Settings,
) -> str:
    def lire(nom: str) -> str:
        return (PAGE / nom).read_text(encoding="utf-8")

    grilles = carte._grilles(settings)
    vitrine = carte._json(
        {
            "poids": poids,
            "credit": [CREDIT_IMAGE, f"Carte interactive : {URL}"],
            "exemples": [
                {
                    "id": a.exemple.id,
                    "manques": a.manques,
                    "adresse": carte.construire_adresse(
                        grilles, a.diagnostic.territoire, carte.verdict_carte(a.diagnostic)
                    ),
                }
                for a in analyses
            ],
        }
    )
    contrat_carte.verifier_vitrine(vitrine)
    noms = SOURCES_CHARGEES | AUTRES_CHARGEMENTS | FONDS
    valeurs = {
        "depot": DEPOT,
        "url": URL,
        "consulte": f"{date.fromisoformat(donnees['genereLe']):%d/%m/%Y}",
        "periode": _periode(dates.values()) if dates else "à une date inconnue",
        "eurostat": _periode(j for cle, j in dates.items() if cle.startswith("eurostat"))
        if any(cle.startswith("eurostat") for cle in dates)
        else "à une date inconnue",
        "dates": "".join(
            f"<li>{escape(noms[jeu])} : {jour:%d/%m/%Y}</li>" for jeu, jour in dates.items()
        ),
        "reponses": "Brouillon : certaines n'ont pas répondu, la page nomme lesquelles."
        if any(a.manques for a in analyses)
        else "Toutes ont répondu : un type de tuile absent autour d'une adresse veut dire"
        " « rien trouvé ».",
        "options": "".join(
            f'<option value="{a.exemple.id}">{escape(a.exemple.nom)} ·'
            f" {a.exemple.puissance_mw:g} MW</option>"
            for a in analyses
        ),
    }

    def remplir(nom: str) -> str:
        html = lire(nom)
        for cle, valeur in valeurs.items():
            html = html.replace(f"{{{cle}}}", valeur)
        return html

    corps = (
        f"{remplir('corps.html')}"
        f'<script type="application/json" id="vitrine">{vitrine}</script>\n'
        f'<script type="text/plain" id="finVitrine">\n{lire("fin.js")}</script>\n'
        f'<script type="module">\n{lire("chargement.js")}</script>\n'
    )
    morceaux = (remplir("partage.html"), lire("tete.html"), corps, remplir("barre.html"))
    ajouts = dict(zip(carte.MARQUEURS_VITRINE, morceaux, strict=True))
    return carte.rendre_html(donnees, ajouts=ajouts, embarquer=False)


# Bâti depuis le warehouse et les seuls exemples : rien n'est lu dans `reports_dir`, où la carte
# locale garde la dernière adresse analysée
def construire(
    settings: Settings, output: Path | None = None, *, brouillon: bool = False
) -> tuple[Path, list[Analyse]]:
    donnees = carte.lire_donnees(settings)
    manques = fonds_manquants(donnees)
    analyses = [analyser(exemple, settings) for exemple in EXEMPLES]
    analyses = [replace(a, manques=manques + a.manques) for a in analyses]
    if not brouillon and (incompletes := [a for a in analyses if a.manques]):
        lignes = [f"  {a.exemple.nom} : {' ; '.join(a.manques)}" for a in incompletes]
        raise VitrineIncompleteError(
            "\n".join(
                [
                    "des sources n'ont pas répondu, aucun dossier publiable n'est écrit :",
                    *lignes,
                    "Relancer plus tard, ou --brouillon pour un aperçu marqué comme tel.",
                ]
            )
        )
    fichiers = {
        "carte.glb.gz": carte.modele_compresse(),
        "partage.jpg": (PAGE / "partage.jpg").read_bytes(),
        "sons.json": carte.sons_en_json(SONS_EXCLUS).encode(),
        "donnees-odbl.json": json.dumps(donnees_odbl(donnees), ensure_ascii=False).encode(),
    }
    poids = len(fichiers["carte.glb.gz"]) + len(fichiers["sons.json"])
    fichiers["index.html"] = _page(
        donnees, analyses, lire_dates(settings), poids=poids, settings=settings
    ).encode()

    dossier = output or Path("data") / ("vitrine-brouillon" if brouillon else "vitrine")
    licences = dossier / "licences"
    licences.mkdir(parents=True, exist_ok=True)
    for nom, contenu in fichiers.items():
        (dossier / nom).write_bytes(contenu)
    racine = Path(__file__).resolve().parents[1]
    shutil.copyfile(racine / "LICENSE", licences / "LICENSE-projet.txt")
    shutil.copyfile(carte.VENDOR / "LICENSE-three.txt", licences / "LICENSE-three.txt")
    for police in ("Inter", "Spectral"):
        shutil.copyfile(charte.POLICES / f"OFL-{police}.txt", licences / f"OFL-{police}.txt")
    return dossier, analyses


def resumer(dossier: Path, analyses: list[Analyse]) -> str:
    lignes = []
    for a in analyses:
        lignes.append(
            f"{a.exemple.nom} ({a.exemple.puissance_mw:g} MW) :"
            f" {phrase_verdict(verdict(a.diagnostic))}"
        )
        if a.manques:
            lignes.append(f"  non consulté : {' ; '.join(a.manques)}")
        if a.diagnostic.voisinage and (sites := a.diagnostic.voisinage.seveso):
            noms = ", ".join(s.nom or "sans nom" for s in sites[: carte.NB_PAR_COUCHE])
            lignes.append(f"  raisons sociales à relire, sans nom de personne : {noms}")
    if any(a.manques for a in analyses):
        lignes.append(f"BROUILLON, à ne pas publier : {dossier}")
    else:
        lignes.append(f"Dossier à publier : {dossier}")
    return "\n".join(lignes)
