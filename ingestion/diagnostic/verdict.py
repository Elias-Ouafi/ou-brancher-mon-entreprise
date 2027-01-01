"""Verdict « brancher ici ? » : les conditions à remplir, puis ce qui départage deux adresses."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ingestion.diagnostic.formats import (
    distance_fr,
    euros_arrondis,
    nombre_court,
    nombre_fr,
    pourcentage,
)
from ingestion.diagnostic.lignes_facture import (
    duree_delai,
    extension_courte,
    heures_carbone,
    ligne_locaux,
    prix_court,
)
from ingestion.diagnostic.lignes_site import (
    ligne_acces,
    ligne_diplomes_par_poste,
    ligne_meme_secteur,
    ligne_recharge,
    ligne_survie,
    ligne_tissu,
    liste_plans,
    risques_recenses,
    survie_courte,
    voisinage_court,
)
from ingestion.diagnostic.modeles import LIBELLES_ACCISE, Diagnostic
from ingestion.diagnostic.requetes import DISTANCE_ZONE_UTILE_KM, RAYON_FRICHES_KM
from ingestion.main_oeuvre import VIVIER_ATOUT, VIVIER_FAIBLE
from ingestion.urbanisme import MARGE_M, plans_tous_publies


@dataclass(frozen=True, slots=True)
class Critere:
    nom: str
    # `obstacle`, `attention` (à vérifier avant de s'engager), `ok`, `inconnu` (donnée manquante),
    # `info`
    etat: str
    valeur: str
    detail: str
    # `condition` (à remplir avant toute comparaison), `departage`, ou `commun` : même valeur
    # partout sur le réseau du territoire, donc sans effet sur le choix de l'adresse
    groupe: str = "condition"
    # Ce qui lève le doute, et auprès de qui
    demarche: str = ""
    # Ce qu'un critère pour information change au projet : `atout`, `point faible` ou rien. À part
    # de l'état, qui seul pèse sur la conclusion
    avis: str = ""
    # Maille de la donnée qui fonde la réponse (clé de `PREUVES`) ; par défaut rien n'a été lu
    preuve: str = "inconnu"


GROUPES = {
    "condition": "Conditions à remplir",
    "departage": "Ce qui départage deux adresses",
    "commun": "Identique partout sur ce réseau",
}

ETATS_CRITERE = {
    "obstacle": "obstacle relevé",
    "ok": "favorable",
    "attention": "à vérifier",
    "inconnu": "non évalué",
    "info": "pour information",
}

PREUVES = {
    "adresse": "mesuré à l'adresse",
    "zone": "mesuré à la commune ou à la zone",
    "national": "repère national",
    "inconnu": "non évalué",
}


# Ordre de lecture de ce qui départage, selon le projet : jugement de synthèse d'après les critères
# d'implantation du plan, pas un classement mesuré
# « Survie à 3 ans » vient en dernier : à activité égale, le lieu y compte peu
ORDRE_DEFAUT = ("Compétences", "Prix des locaux", "Accès", "Tissu économique", "Survie à 3 ans")
ORDRES = {
    "industrie": ORDRE_DEFAUT,
    "data-center": (
        "Prix des locaux",
        "Compétences",
        "Tissu économique",
        "Accès",
        "Survie à 3 ans",
    ),
    "logistique": ("Accès", "Prix des locaux", "Compétences", "Tissu économique", "Survie à 3 ans"),
    "irve": (
        "Trafic",
        "Accès",
        "Prix des locaux",
        "Compétences",
        "Tissu économique",
        "Survie à 3 ans",
    ),
}


def verdict(diagnostic: Diagnostic) -> list[Critere]:
    d = diagnostic
    conditions = [_critere_raccordement(d), _critere_terrain(d), _critere_risques(d)]
    departage = [DEPARTAGE[nom](d) for nom in ORDRES.get(d.activite or "", ORDRE_DEFAUT)]
    communs = [_critere_delai(d)]
    carbone = _critere_carbone(d)
    # Un réseau insulaire a son propre carbone : il départage alors deux adresses
    (departage if carbone.groupe == "departage" else communs).append(carbone)
    return [*conditions, *departage, *communs, _critere_facture(d)]


# Le gestionnaire se déduit de la puissance et des seuils nationaux ; la capacité sur place n'est
# pas publique, même quand le détail donne la distance au réseau
def _critere_raccordement(d: Diagnostic) -> Critere:
    if d.seuil is None:
        return Critere(
            "Raccordement",
            "inconnu",
            "puissance non précisée",
            "Préciser la puissance du projet (en MW) pour savoir qui raccorde : Enedis ou RTE.",
            demarche="préciser la puissance du projet, puis demander une étude au gestionnaire",
        )
    demarche = (
        f"demander une étude de raccordement à {d.seuil.gestionnaire}, seule à dire la puissance"
        " disponible et le délai"
    )
    valeur = f"{d.seuil.domaine_tension}, {d.seuil.gestionnaire}"
    if d.seuil.est_zni and (d.seuil.domaine_turpe == "htb1" or "grise" in d.seuil.domaine_tension):
        return Critere(
            "Raccordement",
            "attention",
            valeur,
            f"Réseau insulaire géré par {d.seuil.gestionnaire}, sans RTE : à cette puissance, son"
            " étude fixe la capacité disponible et le délai ; elle est indispensable.",
            demarche=demarche,
            preuve="national",
        )
    if "RTE" not in d.seuil.gestionnaire:
        return Critere(
            "Raccordement",
            "ok",
            valeur,
            "Raccordement courant au réseau de distribution ; délai et coût fixés par l'étude"
            f" du gestionnaire.{extension_courte(d)}",
            demarche=demarche,
            preuve="national",
        )
    zone = d.zone_rte
    if zone is not None and zone.distance_km <= DISTANCE_ZONE_UTILE_KM:
        annee = f" dès {zone.annee_capacite}" if zone.annee_capacite else ""
        detail = (
            f"Zone prioritaire RTE {zone.zone} {distance_fr(zone.distance_km)} :"
            f" capacité supplémentaire prévue{annee}. Étude RTE indispensable."
        )
    else:
        detail = (
            f"Aucune zone prioritaire RTE à moins de {DISTANCE_ZONE_UTILE_KM} km : délais de 2 à"
            " 7 ans annoncés, étude RTE indispensable."
        )
    detail += extension_courte(d)
    return Critere(
        "Raccordement", "attention", valeur, detail, demarche=demarche, preuve="national"
    )


# Plans cités dans le verdict ; le diagnostic complet les donne tous
NB_PLANS_CITES = 3


# Sans numéro, le point est au milieu d'une rue parfois longue de plusieurs kilomètres : ni un
# obstacle ni un « hors périmètre » ne s'affirment sur ce point
def _au_numero(d: Diagnostic) -> bool:
    return d.territoire.precision == "housenumber"


# Une limite de zone se joue à quelques mètres : il faut le numéro
def _preuve_au_point(d: Diagnostic) -> str:
    return "adresse" if _au_numero(d) else "zone"


# Un trajet change peu le long d'une voie ; sans elle, le point est souvent la mairie
def _preuve_a_la_voie(d: Diagnostic) -> str:
    return "adresse" if d.territoire.est_precis else "zone"


SANS_NUMERO = " Point lu au milieu de la voie : préciser le numéro pour une réponse sûre."

DEMARCHE_RISQUES = (
    "lire le règlement et la carte du plan de prévention, en mairie ou sur georisques.gouv.fr"
)


# Risques : à vérifier quand un plan en vigueur peut toucher l'adresse, car son règlement peut
# interdire ou conditionner une construction ; un risque seulement recensé informe
def _critere_risques(d: Diagnostic) -> Critere:
    plans, urbanisme = d.plans_prevention, d.urbanisme
    if urbanisme is not None and urbanisme.touches:
        plan = urbanisme.touches[0]
        nom = "un plan de prévention" if plan.nom == "plan sans nom" else plan.nom
        if plan.distance_m == 0:
            valeur, lieu = "dans le périmètre d'un plan", f"L'adresse est dans : {nom}."
        else:
            valeur = "au bord du périmètre d'un plan"
            lieu = f"À moins de {MARGE_M} m de : {nom}."
        return Critere(
            "Risques",
            "attention",
            valeur,
            f"{lieu} Selon la zone du plan, construire y est interdit, limité ou libre."
            f"{voisinage_court(d.voisinage)}",
            demarche=DEMARCHE_RISQUES,
            preuve=_preuve_au_point(d),
        )
    if plans is None:
        return Critere(
            "Risques",
            "inconnu",
            "plans de prévention non chargés",
            "Lancer refresh pour charger l'export GASPAR.",
        )
    if not plans:
        au_rapport = d.risques is not None and d.risques.maille == "adresse"
        return Critere(
            "Risques",
            "info",
            "aucun plan de prévention dans la commune",
            risques_recenses(d.risques) + voisinage_court(d.voisinage),
            preuve=_preuve_au_point(d) if au_rapport else "zone",
        )
    nombre = f"{len(plans)} plan{'s' if len(plans) > 1 else ''} de prévention dans la commune"
    if (
        urbanisme is not None
        and _au_numero(d)
        and all(p.etat == "approuvé" for p in plans)
        and plans_tous_publies(
            [(p.type_plan, p.libelle_plan, p.risques or "") for p in plans], urbanisme
        )
    ):
        return Critere(
            "Risques",
            "info",
            "hors du périmètre publié des plans",
            f"{nombre}, à plus de {MARGE_M} m de l'adresse : {liste_plans(plans, NB_PLANS_CITES)}."
            f" À confirmer en mairie.{voisinage_court(d.voisinage)}",
            demarche=DEMARCHE_RISQUES,
            preuve="adresse",
        )
    return Critere(
        "Risques",
        "attention",
        nombre,
        f"{liste_plans(plans, NB_PLANS_CITES)}. Le règlement du plan peut interdire ou"
        " conditionner la construction selon la zone : le consulter en mairie avant de"
        f" s'engager.{voisinage_court(d.voisinage)}",
        demarche=DEMARCHE_RISQUES,
        preuve="zone",
    )


def _critere_carbone(d: Diagnostic) -> Critere:
    c = d.carbone
    if c is None:
        return Critere("Carbone", "inconnu", "non disponible", "Lancer refresh.", "commun")
    detail = (
        f"{c.systeme_electrique} : {'sous le' if c.est_decarbone else 'au-dessus du'} seuil de"
        f" {nombre_court(c.seuil_decarbone_g_co2e_kwh)} gCO₂e/kWh de la taxonomie européenne."
    )
    if heures := heures_carbone(c):
        detail += f" {heures[0].upper()}{heures[1:]}."
    return Critere(
        "Carbone",
        "ok" if c.est_decarbone else "attention",
        f"{nombre_court(c.intensite_acv_g_co2e_kwh)} gCO₂e/kWh",
        detail,
        "departage" if d.est_zni else "commun",
        preuve="zone" if d.est_zni else "national",
    )


def _critere_facture(d: Diagnostic) -> Critere:
    p = d.prix
    if p is None:
        return Critere("Facture", "inconnu", "prix non disponible", prix_court(d), "commun")
    prix = f"{nombre_fr(p.prix_reference_eur_kwh, 4)} €/kWh HTVA ({p.code_tranche})"
    if p.conso_mwh is None:
        return Critere(
            "Facture",
            "info",
            prix,
            "Préciser la consommation (en MWh par an) pour la facture annuelle.",
            "commun",
            preuve="national",
        )
    detail = f"{prix}, identique partout en France."
    if (a := d.acheminement) is not None:
        detail += f" Dont acheminement {nombre_fr(a.prix_eur_mwh, 1)} €/MWh (TURPE 7)."
    if (part := d.part_chiffre_affaires) is not None:
        detail += f" {pourcentage(part.part)} du chiffre d'affaires."
    if (r := d.accise_reduite) is not None:
        detail += (
            f" Accise réduite possible ({LIBELLES_ACCISE[r.categorie]}) : environ"
            f" {euros_arrondis(r.economie_eur)} de moins par an, sous conditions."
        )
    return Critere(
        "Facture",
        "info",
        f"{euros_arrondis(p.facture_eur(p.prix_reference_eur_kwh))} HTVA par an",
        detail,
        "commun",
        preuve="national",
    )


# Moyennes nationales : elles cadrent le calendrier, sans départager deux adresses
def _critere_delai(d: Diagnostic) -> Critere:
    raccordement = next((x for x in d.delais if x.chaine == "raccordement"), None)
    if raccordement is None:
        return Critere(
            "Délai",
            "inconnu",
            "non disponible",
            "Aucun délai de raccordement publié pour cette puissance ou ce territoire.",
            "commun",
        )
    return Critere(
        "Délai",
        "info",
        f"raccordement : {duree_delai(raccordement)}",
        "Repère national, jamais une prévision pour l'adresse : le délai dépend de la file"
        " d'attente et de la saturation du poste.",
        "commun",
        preuve="national",
    )


# Zone agricole ou naturelle : les constructions industrielles y sont en principe interdites, et
# seule une évolution du plan d'urbanisme lève l'obstacle
def _critere_terrain(d: Diagnostic) -> Critere:
    mairie = f"la mairie {_de(d.territoire.commune)}"
    autour = _foncier_autour(d) if _au_numero(d) else SANS_NUMERO + _foncier_autour(d)
    zones = d.urbanisme.zones if d.urbanisme is not None else None
    demarche = f"demander à {mairie} un certificat d'urbanisme opérationnel pour le projet"
    if not zones:
        valeur = "zonage non lu" if zones is None else "aucun zonage publié"
        return Critere(
            "Terrain",
            "inconnu",
            valeur,
            f"Règles de construction à demander à {mairie}.{autour}",
            demarche=demarche,
        )
    preuve = _preuve_au_point(d)
    valeur = " et ".join(z.description for z in zones)
    fermees = [z for z in zones if z.est_fermee]
    if len(fermees) == len(zones) and not _au_numero(d):
        return Critere(
            "Terrain",
            "attention",
            valeur,
            "Une activité industrielle ou logistique n'y est en principe pas constructible."
            f"{autour}",
            demarche=demarche,
            preuve=preuve,
        )
    if len(fermees) == len(zones):
        return Critere(
            "Terrain",
            "obstacle",
            valeur,
            "Une activité industrielle ou logistique n'y est en principe pas constructible sans"
            f" évolution du plan d'urbanisme.{autour}",
            demarche=f"demander à {mairie} si le plan d'urbanisme peut évoluer, ou changer de"
            " terrain",
            preuve=preuve,
        )
    if fermees:
        return Critere(
            "Terrain",
            "attention",
            valeur,
            f"L'adresse est à la limite de deux zones.{autour}",
            demarche=demarche,
            preuve=preuve,
        )
    return Critere(
        "Terrain",
        "info",
        valeur,
        "Constructible en principe ; le règlement de la zone dit si l'activité y est admise."
        f"{autour}",
        demarche=demarche,
        preuve=preuve,
    )


def _de(commune: str) -> str:
    if commune.startswith("Le "):
        return f"du {commune[3:]}"
    if commune.startswith("Les "):
        return f"des {commune[4:]}"
    return f"d'{commune}" if commune[:1] in "AEIOUYÉÈÎ" else f"de {commune}"


def _foncier_autour(d: Diagnostic) -> str:
    detail = ""
    if d.zones_activite and d.zones_activite[0].contient_adresse:
        detail += f" Adresse dans la zone d'activité {d.zones_activite[0].nom}."
    if (site := d.site_cle_en_main) is not None:
        detail += (
            f" Site clé en main le plus proche : {site.commune}, {distance_fr(site.distance_km)},"
            f" annoncé prêt en {site.maturite_site}."
        )
    if d.nb_friches is not None:
        detail += f" {d.nb_friches} friche(s) de 1 ha ou plus à moins de {RAYON_FRICHES_KM} km."
    return detail


COMPLET = "Lu par le diagnostic complet (diagnose)."


def _critere_competences(d: Diagnostic) -> Critere:
    m = d.main_oeuvre
    if m is None or not m.nb_communes:
        detail = "Calcul du trajet indisponible." if d.main_oeuvre_erreur else COMPLET
        return Critere("Compétences", "inconnu", "non évalué", detail, "departage")
    diplomes = nombre_fr(round(m.nb_diplomes, -2))
    detail = (
        f"Dont {nombre_fr(round(m.nb_superieur, -2))} du supérieur et"
        f" {nombre_fr(round(m.nb_cap_bep_bac, -2))} de niveau CAP, BEP ou bac. Des habitants,"
        " retraités compris, pas des candidats. Repère : un quart des établissements français en"
        f" ont moins de {nombre_fr(VIVIER_FAIBLE)} autour d'eux, un quart plus de"
        f" {nombre_fr(VIVIER_ATOUT)}."
    )
    if d.postes:
        detail += f" Par poste : {ligne_diplomes_par_poste(d.diplomes_par_poste, d.postes)}."
    valeur = f"{diplomes} diplômés à {m.minutes} min, {m.niveau}"
    # `info` même pour un point faible : `attention` le ferait peser sur la conclusion
    return Critere(
        "Compétences",
        "info",
        valeur,
        detail,
        "departage",
        avis=m.niveau,
        preuve=_preuve_a_la_voie(d),
    )


def _critere_locaux(d: Diagnostic) -> Critere:
    p = d.prix_locaux
    if p is None:
        return Critere(
            "Prix des locaux",
            "inconnu",
            "non disponible",
            "Trop peu de ventes publiées, ou source non chargée.",
            "departage",
        )
    valeur = f"{nombre_fr(p.prix_m2_median)} €/m²"
    if p.niveau != "commune":
        valeur += " (département)"
    valeur += f", {p.avis}"
    return Critere(
        "Prix des locaux",
        "info",
        valeur,
        f"{ligne_locaux(p, d.surface_m2, d.territoire.commune)}.",
        "departage",
        avis=p.avis,
        # L'estimation ne se calcule qu'à partir d'une voie connue
        preuve="adresse" if p.estimation else "zone",
    )


def _critere_acces(d: Diagnostic) -> Critere:
    if d.acces_routier is None:
        detail = "Calcul d'itinéraire indisponible." if d.acces_routier_erreur else COMPLET
        return Critere("Accès", "inconnu", "non évalué", detail, "departage")
    route = next((a for a in d.acces_routier if a.type_acces == "autoroute"), None)
    if route is None:
        valeur = "aucune autoroute à moins de 10 km"
    elif route.duree_min is None:
        valeur = f"autoroute {route.nom} {distance_fr(route.distance_vol_km)}"
    else:
        valeur = f"autoroute {route.nom} à {nombre_fr(route.duree_min)} min"
    detail = ligne_acces(d.acces_routier)
    return Critere(
        "Accès",
        "info",
        valeur,
        f"{detail[0].upper()}{detail[1:]}.",
        "departage",
        preuve=_preuve_a_la_voie(d),
    )


def _critere_tissu(d: Diagnostic) -> Critere:
    t = d.tissu
    if t is None:
        return Critere(
            "Tissu économique",
            "inconnu",
            "non disponible",
            "Aucune donnée pour cette commune, ou source non chargée.",
            "departage",
        )
    detail = ligne_tissu(t)
    detail = f"{detail[0].upper()}{detail[1:]}."
    if d.activite is not None:
        detail += f" Même secteur que le projet : {ligne_meme_secteur(t, d.activite)}."
    return Critere(
        "Tissu économique",
        "info",
        f"{nombre_fr(t.zone.nb_etablissements)} établissements dans la zone d'emploi",
        detail,
        "departage",
        preuve="zone",
    )


def _critere_survie(d: Diagnostic) -> Critere:
    s = d.survie
    if s is None:
        return Critere(
            "Survie à 3 ans",
            "inconnu",
            "non évalué",
            "Trop peu d'ouvertures dans la zone d'emploi, ou source non chargée.",
            "departage",
        )
    detail = ligne_survie(s, d.activite)
    # `info` même sous la France : un constat sur d'autres entreprises, pas un avis sur celle-ci
    return Critere(
        "Survie à 3 ans",
        "info",
        survie_courte(s),
        f"{detail[0].upper()}{detail[1:]}. Un constat sur le passé, pas la probabilité que le"
        " projet vive : l'activité pèse davantage que le lieu, dont l'effet n'est pas établi pour"
        " une antenne.",
        "departage",
        preuve="zone",
    )


def _critere_trafic(d: Diagnostic) -> Critere:
    if d.recharge is None and d.trafic is None:
        return Critere("Trafic", "inconnu", "non disponible", "Lancer refresh.", "departage")
    t = d.trafic
    valeur = (
        "aucun comptage à proximité"
        if t is None
        else f"{nombre_fr(t.vehicules_par_jour)} véhicules par jour, {t.route}"
    )
    detail = ligne_recharge(d.recharge, t)
    if d.aires:
        a = d.aires[0]
        lieu = "l'adresse est dedans" if a.contient_adresse else distance_fr(a.distance_km)
        detail += f" Aire la plus proche : {a.nom} ({lieu})."
    # Le comptage est celui de la route nationale la plus proche, pas celui de la rue
    return Critere(
        "Trafic",
        "info",
        valeur,
        f"{detail[0].upper()}{detail[1:]}",
        "departage",
        preuve="zone",
    )


DEPARTAGE = {
    "Compétences": _critere_competences,
    "Prix des locaux": _critere_locaux,
    "Accès": _critere_acces,
    "Tissu économique": _critere_tissu,
    "Survie à 3 ans": _critere_survie,
    "Trafic": _critere_trafic,
}


def phrase_survie(d: Diagnostic) -> str:
    if d.survie is None:
        return "non évalué, trop peu d'ouvertures dans la zone d'emploi ou source non chargée"
    return ligne_survie(d.survie, d.activite)


# Un compte par sens, jamais une note : ni total, ni pondération. La survie, dite à part, n'y entre
# pas, ni ce qui est identique partout ; un critère sans avis (accès, tissu) se lit dans la fiche
def facteurs(criteres: list[Critere]) -> dict[str, list[str]]:
    comptes = [c for c in criteres if c.groupe != "commun" and c.nom != "Survie à 3 ans"]

    def noms(garder: Callable[[Critere], bool]) -> list[str]:
        return [c.nom.lower() for c in comptes if garder(c)]

    return {
        "favorables": noms(lambda c: c.etat == "ok" or c.avis == "atout"),
        "a_verifier": noms(lambda c: c.etat == "attention"),
        "defavorables": noms(lambda c: c.etat == "obstacle" or c.avis == "point faible"),
        "non_evalues": noms(lambda c: c.etat == "inconnu"),
    }


def phrase_facteurs(criteres: list[Critere]) -> str:
    f = facteurs(criteres)

    def compte(cle: str, singulier: str, pluriel: str) -> str:
        n = len(f[cle])
        return f"{n} {pluriel if n > 1 else singulier}" + (f" ({', '.join(f[cle])})" if n else "")

    return (
        f"{compte('favorables', 'favorable', 'favorables')},"
        f" {compte('a_verifier', 'à vérifier', 'à vérifier')},"
        f" {compte('defavorables', 'défavorable', 'défavorables')} ;"
        f" {compte('non_evalues', 'non évalué', 'non évalués')}"
    )


def a_un_obstacle(criteres: list[Critere]) -> bool:
    return any(c.etat == "obstacle" for c in criteres)


# La réponse dans son ordre de lecture, commun à toutes les sorties : le constat sur la zone, le
# compte, la conclusion, la démarche. Un obstacle passe devant, quel que soit le compte
def reponse(d: Diagnostic, criteres: list[Critere]) -> list[tuple[str, str]]:
    conclusion = ("Brancher ici ?", phrase_verdict(criteres))
    constats = [
        ("Survie à 3 ans", f"{phrase_survie(d)}."),
        ("Facteurs", f"{phrase_facteurs(criteres)}."),
    ]
    suite = ("Démarche suivante", f"{prochaine_demarche(criteres)}.")
    if a_un_obstacle(criteres):
        return [conclusion, *constats, suite]
    return [*constats, conclusion, suite]


# Une seule ligne de texte par élément ; la question se passe de deux-points
def lignes_reponse(d: Diagnostic, criteres: list[Critere]) -> list[str]:
    return [
        f"{nom}{'' if nom.endswith('?') else ' :'} {texte}" for nom, texte in reponse(d, criteres)
    ]


# Seules les conditions pèsent sur la conclusion, plus le carbone d'un réseau insulaire au-dessus du
# seuil ; une donnée manquante parmi ce qui départage se lit dans son critère
def phrase_verdict(criteres: list[Critere]) -> str:
    def noms(etat: str) -> str:
        return ", ".join(c.nom.lower() for c in criteres if c.etat == etat)

    obstacles, a_lever = noms("obstacle"), noms("attention")
    inconnus = ", ".join(
        c.nom.lower() for c in criteres if c.etat == "inconnu" and c.groupe == "condition"
    )
    if obstacles:
        phrase = f"Obstacle relevé : {obstacles}"
        if a_lever:
            phrase += f" ; à lever aussi : {a_lever}"
    elif a_lever:
        phrase = f"À lever d'abord : {a_lever}"
    else:
        lu = "ce qui a pu être lu" if inconnus else "les données publiques"
        phrase = f"Poursuivre l'étude : rien de bloquant dans {lu}"
    if inconnus:
        phrase += f" (non évalué : {inconnus})"
    return phrase + "."


# Celle du point le plus grave ; sans point à lever, l'étude de raccordement reste à demander
def prochaine_demarche(criteres: list[Critere]) -> str:
    for etat in ("obstacle", "attention"):
        for c in criteres:
            if c.etat == etat and c.demarche:
                return c.demarche
    return next((c.demarche for c in criteres if c.demarche), "")
