"""Contrat des données que `carte.py` envoie à la page : clés, types, unités.

Règle du « non disponible » : une clé est toujours présente et vaut `None` (null) si sa valeur est
inconnue, jamais 0. Une grandeur qui ne peut pas être nulle est donc strictement positive ; là où 0
est permis, c'est une mesure.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    Tag,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from ingestion.diagnostic import DiagnosticIndisponibleError
from ingestion.extract_geo import ALTITUDE_MIN_M

NB_ERREURS_CITEES = 5


# Sous-classe d'un échec prévu : la ligne de commande et l'application en affichent le message
class ContratCarteError(DiagnosticIndisponibleError):
    pass


Texte = Annotated[str, Field(min_length=1)]
Annee = Annotated[int, Field(ge=1990, le=2100)]
Part = Annotated[float, Field(ge=0, le=1)]
Departement = Annotated[str, Field(pattern=r"^(\d{2}|2[AB]|97\d)$")]
Region = Annotated[str, Field(pattern=r"^\d{2}$")]
Semestre = Annotated[str, Field(pattern=r"^\d{4}-S[12]$")]
# Mètres, du plus bas des terres au sommet du mont Blanc
Altitude = Annotated[int, Field(ge=ALTITUDE_MIN_M, le=4810)]
Etat = Literal["obstacle", "attention", "ok", "inconnu", "info"]
Groupe = Literal["condition", "departage", "commun"]

# Rang de la grille, colonne, ligne
Case = tuple[NonNegativeInt, int, int]
CaseVoisine = tuple[NonNegativeInt, int, int, Annotated[int, Field(ge=-1)]]
CaseFrancaise = tuple[
    NonNegativeInt,
    int,
    int,
    Departement,
    Altitude | None,  # moyenne
    Altitude | None,  # la plus haute
    Annotated[float, Field(ge=-90, le=90)],  # latitude
    Annotated[float, Field(ge=-180, le=180)],  # longitude
    NonNegativeInt | None,  # rang dans `survie` ; null : survie non évaluée
]
# La page reconnaît la nature d'une case à sa longueur
CaseDeGrille = Annotated[
    Annotated[Case, Tag("3")]
    | Annotated[CaseVoisine, Tag("4")]
    | Annotated[CaseFrancaise, Tag("9")],
    Discriminator(lambda case: str(len(case))),
]


class _Modele(BaseModel):
    # Clé inconnue refusée, comme un nombre en texte ou non fini
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class GrilleCarte(_Modele):
    nom: Texte
    code: Departement | None  # null : métropole et Corse
    x0: float
    z0: float
    rayonKm: PositiveFloat


class SurvieZone(_Modele):
    code: Texte
    n: Texte
    p: Part  # encore actifs à 3 ans
    pf: Part  # même mélange d'activités, en France
    pos: Literal["au-dessus", "comparable", "en dessous"]
    o: PositiveInt  # ouvertures
    a0: Annee
    a1: Annee


class MesurePays(_Modele):
    k: Texte
    v: Texte  # « n.d. » si non disponible
    d: Texte


class Pays(_Modele):
    n: Texte
    e: Literal[0, 1, 2, 3]  # étendue des données
    # Absentes des pays sans chiffres et de la France
    co2: PositiveFloat | None = None  # g CO₂e/kWh
    an: Annee | None = None
    prix: tuple[PositiveFloat, PositiveFloat] | None = None  # €/kWh, du plus bas au plus haut
    locaux: list[MesurePays] = []


class MondeCarte(_Modele):
    rayon: PositiveFloat
    pays: list[Pays]
    cases: list[tuple[float, float, NonNegativeInt]]  # x, z, rang dans `pays`


class DepartementCarte(_Modele):
    c: Departement
    n: Texte
    r: Region
    rn: Texte
    z: bool  # réseau insulaire
    an: Annee | None
    gwh: NonNegativeFloat | None  # GWh/an des sites raccordés à RTE ; null sur un réseau insulaire
    rk: PositiveInt | None
    nc: PositiveInt | None
    s: NonNegativeInt | None
    tc: PositiveFloat | None  # production / consommation de la région
    p: NonNegativeInt  # postes RTE
    p3: NonNegativeInt  # dont 400 kV
    pp: NonNegativeInt  # en projet
    k: NonNegativeInt  # contraintes RTE prévues
    co2: PositiveFloat | None  # g CO₂e/kWh


class SiteCarte(_Modele):
    id: Texte
    n: Texte
    c: Departement
    m: Annotated[str, Field(pattern=r"^\d{4}")]  # la page lit l'année en tête
    case: Case | None


class ZoneRteCarte(_Modele):
    n: Texte
    pr: Literal["P1", "P2", "P3"]
    a: Annee | None
    case: Case | None


class PoleProduction(_Modele):
    n: Texte
    c: Departement
    f: Texte
    mw: PositiveFloat
    gwh: PositiveFloat | None  # GWh produits sur 12 mois
    ni: PositiveInt
    case: Case | None


class PoleFret(_Modele):
    m: Literal["port", "aeroport", "rail"]
    n: Texte
    c: Departement
    a: Annee | None
    v: PositiveFloat | None  # tonnes par an ; null pour un chantier rail-route
    evp: NonNegativeFloat | None  # conteneurs, en équivalent vingt pieds
    vc: NonNegativeFloat | None  # vols cargo par an
    ml: PositiveFloat | None  # mètres de voies ; null hors chantier rail-route
    eng: Texte | None
    case: Case | None


class PoleFormation(_Modele):
    n: Texte
    a: Annee
    nc: PositiveInt  # communes additionnées
    e: PositiveFloat  # étudiants, dont les trois suivants
    u: NonNegativeFloat
    ec: NonNegativeFloat
    ly: NonNegativeFloat
    case: Case


class VilleCarte(_Modele):
    n: Texte
    case: Case | None


class PrixTranche(_Modele):
    t: Texte
    mn: NonNegativeFloat  # MWh/an
    mx: PositiveFloat | None  # null : sans plafond
    e: PositiveFloat  # €/kWh
    s: Semestre


class SeuilTension(_Modele):
    d: Texte
    mn: NonNegativeFloat  # MW
    mx: PositiveFloat | None  # null : sans plafond


class OrdreGrandeur(_Modele):
    a: Texte
    c: Literal["puissance_mw", "conso_mwh", "surface_m2"]  # champ du formulaire, et son unité
    v: PositiveFloat
    s: Texte


class FichierSource(_Modele):
    # La page en fait un lien : rien d'autre qu'une adresse web
    u: Annotated[str, Field(pattern=r"^https?://")]
    h: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]  # SHA-256
    o: NonNegativeInt  # octets
    d: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T")]


class SourceCarte(_Modele):
    n: Texte
    s: Literal["disponible", "partiel", "non disponible"]
    f: list[FichierSource]


class DonneesCarte(_Modele):
    genereLe: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    rayonScene: PositiveFloat
    grilles: list[GrilleCarte]
    cases: list[CaseDeGrille]
    survie: list[SurvieZone]
    monde: MondeCarte | None
    departements: list[DepartementCarte]
    sites: list[SiteCarte]
    zones: list[ZoneRteCarte]
    production: list[PoleProduction]
    fret: list[PoleFret]
    formation: list[PoleFormation]
    villes: list[VilleCarte]
    prix: list[PrixTranche]
    # Région → g CO₂e/kWh de 0 h à 23 h
    horaire: dict[Region, Annotated[list[PositiveInt], Field(min_length=24, max_length=24)]]
    seuils: list[SeuilTension]
    ordres: list[OrdreGrandeur]
    donnees: Texte | None
    sources: list[SourceCarte]

    # Un rang hors de sa liste donnerait une case sans zone ni pays, sans erreur dans la page
    @model_validator(mode="after")
    def rangs_dans_leurs_listes(self) -> Self:
        pays = len(self.monde.pays) if self.monde else 0
        for rang, case in enumerate(self.cases):
            if case[0] >= len(self.grilles):
                raise ValueError(f"cases.{rang} : grille {case[0]} absente de `grilles`")
            if len(case) == 4 and case[3] >= pays:
                raise ValueError(f"cases.{rang} : pays {case[3]} absent de `monde.pays`")
            if len(case) == 9 and case[8] is not None and case[8] >= len(self.survie):
                raise ValueError(f"cases.{rang} : zone d'emploi {case[8]} absente de `survie`")
        for rang, tuile in enumerate(self.monde.cases if self.monde else []):
            if tuile[2] >= pays:
                raise ValueError(f"monde.cases.{rang} : pays {tuile[2]} absent de `monde.pays`")
        return self


class FacteursCompte(_Modele):
    favorables: list[Texte]
    a_verifier: list[Texte]
    defavorables: list[Texte]
    non_evalues: list[Texte]


class SurvieAdresse(_Modele):
    valeur: Texte
    code: Texte
    zone: Texte
    annees: tuple[Annee, Annee]


class CritereCarte(_Modele):
    nom: Texte
    etat: Etat
    valeur: Texte
    detail: str
    groupe: Groupe
    demarche: str
    avis: Literal["", "atout", "dans la moyenne", "point faible"]  # vide : sans avis
    preuve: Texte | None  # null : non évalué


class ResumeCritere(_Modele):
    nom: Texte
    etat: Etat
    valeur: Texte
    groupe: Groupe


class CarboneAdresse(_Modele):
    g: PositiveFloat  # g CO₂e/kWh
    seuil: PositiveFloat


class PrixAdresse(_Modele):
    eur_kwh: PositiveFloat


class RaccordementAdresse(_Modele):
    mw: PositiveFloat
    domaine: Texte
    gestionnaire: Texte


class Terrain(_Modele):
    n: str | None
    ha: PositiveFloat
    km: NonNegativeFloat
    case: Case


class Seveso(_Modele):
    n: str | None
    s: Texte | None
    km: NonNegativeFloat
    case: Case


class AccesCarte(_Modele):
    t: Literal["autoroute", "port", "aeroport", "rail"]
    n: str | None
    # Absents d'un pôle dont le trajet n'a pas été calculé
    min: NonNegativeFloat | None = None
    route: NonNegativeFloat | None = None  # km
    case: Case


class Couches(_Modele):
    friches: list[Terrain]
    zones: list[Terrain]
    seveso: list[Seveso]
    acces: list[AccesCarte]


class FacteurNiveau(_Modele):
    t: Literal["reseau", "risques", "locaux", "eau"]
    v: Literal[1, 2, 3]
    mot: Texte
    etat: Etat | None = None  # absent pour l'eau, hors du verdict


class FacteurMesure(_Modele):
    # Diplômés à 45 min, établissements de la zone d'emploi, véhicules par jour
    t: Literal["competences", "tissu", "trafic"]
    v: PositiveFloat
    mot: Texte
    etat: Etat


class Bassin(_Modele):
    min: PositiveInt
    sup: NonNegativeFloat  # habitants, arrondis à la centaine, comme les deux suivants
    cap: NonNegativeFloat
    hab: NonNegativeFloat
    an: Texte
    contour: list[list[tuple[float, float]]]  # x, z de scène


class SecteurCommune(_Modele):
    secteur: Texte
    part_salaries: Part


class CommuneComparable(_Modele):
    code_insee_commune: Texte
    commune: Texte
    code_departement: Departement
    nb_habitants: PositiveFloat  # 15 ans et plus
    nb_salaries: PositiveInt
    nb_habitants_30_km: PositiveFloat
    secteurs: list[SecteurCommune]
    ecart_activites: Part | None  # null : commune de l'adresse
    zone_emploi: Texte
    # Survie dans la zone d'emploi, toutes activités
    nb_ouvertures: PositiveInt | None
    part_active: Part | None
    part_active_france: Part | None
    position_france: Literal["au-dessus", "comparable", "en dessous"] | None


class Comparables(_Modele):
    intro: Texte
    limite: Texte | None
    motif: Texte | None  # pourquoi la liste est vide
    communes: list[CommuneComparable]  # celle de l'adresse, puis l'ordre alphabétique


class VerdictCarte(_Modele):
    phrase: Texte
    demarche: Texte
    reponse: list[tuple[Texte, Texte]]
    facteurs_compte: FacteursCompte
    survie: SurvieAdresse | None
    criteres: list[CritereCarte]
    resume: list[ResumeCritere]
    proposes: Texte | None
    cout_raccordement: Texte | None
    carbone: CarboneAdresse | None
    prix: PrixAdresse | None
    raccordement: RaccordementAdresse | None
    zone: Texte | None
    site: Texte | None
    couches: Couches
    facteurs: list[Annotated[FacteurNiveau | FacteurMesure, Field(discriminator="t")]]
    bassin: Bassin | None
    comparables: Comparables | None


class AdresseCarte(_Modele):
    libelle: Texte
    commune: Texte
    departement: Departement
    case: Case | None
    verdict: VerdictCarte | None
    autres: list[AdresseCarte] = []


# Démo en ligne (`vitrine.py`)
class ExempleVitrine(_Modele):
    id: Annotated[str, Field(pattern=r"^[a-z-]+$")]  # dans le lien
    adresse: AdresseCarte
    manques: list[Texte]  # sources non consultées, vide dans un dossier publiable


class Vitrine(_Modele):
    poids: PositiveInt  # octets à télécharger, modèle et sons
    credit: list[Texte]  # lignes de l'image exportée
    exemples: Annotated[list[ExempleVitrine], Field(min_length=1)]


_DONNEES = TypeAdapter(DonneesCarte)
_ADRESSE = TypeAdapter(AdresseCarte | None)
_VITRINE = TypeAdapter(Vitrine)


# Contrôle le JSON tel que la page le lira : une date ou un décimal y est déjà devenu du texte
def _verifier(contrat: TypeAdapter[Any], racine: str, texte: str) -> None:
    try:
        contrat.validate_json(texte)
    except ValidationError as error:
        lignes = []
        for e in error.errors(include_url=False)[:NB_ERREURS_CITEES]:
            cle = ".".join(str(morceau) for morceau in (racine, *e["loc"]))
            recu = "" if e["type"] == "value_error" else f" (reçu : {str(e['input'])[:60]})"
            lignes.append(f"{cle} : {e['msg']}{recu}")
        if (reste := error.error_count() - len(lignes)) > 0:
            lignes.append(f"et {reste} autres")
        raise ContratCarteError(
            "données de la carte non conformes à reporting/contrat_carte.py : " + " ; ".join(lignes)
        ) from None


def verifier_donnees(texte: str) -> None:
    _verifier(_DONNEES, "DATA", texte)


def verifier_adresse(texte: str) -> None:
    _verifier(_ADRESSE, "DATA.adresse", texte)


def verifier_vitrine(texte: str) -> None:
    _verifier(_VITRINE, "VITRINE", texte)
