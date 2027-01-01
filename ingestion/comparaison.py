from __future__ import annotations

import csv
import io
import json
import textwrap
from collections.abc import Callable
from dataclasses import dataclass

from ingestion.diagnostic import (
    LIBELLES_ACCES,
    RAYON_FRICHES_KM,
    RAYON_RESEAUX_CHALEUR_KM,
    Diagnostic,
    a_un_obstacle,
    cout_raccordement_court,
    diagnostic_en_dict,
    distance_fr,
    euros_arrondis,
    gwh_fr,
    ligne_chargements,
    ligne_cout_raccordement,
    ligne_cout_site,
    ligne_diplomes_par_poste,
    ligne_meme_secteur,
    ligne_proposes,
    ligne_tissu,
    lignes_obligations_solaires,
    lignes_urbanisme,
    liste_risques,
    nombre_court,
    nombre_fr,
    phrase_facteurs,
    phrase_survie,
    phrase_verdict,
    pourcentage,
    prochaine_demarche,
    sections,
    verdict,
)
from ingestion.eau import LIBELLES_NIVEAU
from ingestion.georisques import Exposition
from ingestion.solaire import SEUIL_PARKING_DEFAUT_M2, SEUIL_PARKING_M2
from ingestion.zones_activite import RAYON_KM as RAYON_ZONES_ACTIVITE_KM

# Bornes du nombre d'adresses comparées : au-delà de six, le tableau devient illisible
NB_ADRESSES_MIN = 2
NB_ADRESSES_MAX = 6


@dataclass(frozen=True, slots=True)
class Ligne:
    indicateur: str
    valeurs: list[str]
    limite: str | None = None


def _territoire(d: Diagnostic) -> str:
    return f"{d.territoire.commune} ({d.code_insee_commune}), {d.departement}, {d.region}"


def _geocodage(d: Diagnostic) -> str:
    precision = {"housenumber": "numéro", "street": "rue"}.get(d.territoire.precision)
    if precision is None:
        return f"commune seulement ({d.territoire.precision or 'inconnue'})"
    return f"{precision}, score {nombre_fr(d.territoire.score, 2)}"


def _pression_commune(d: Diagnostic) -> str:
    if not d.commune_a_des_sites:
        return "aucun site raccordé au transport"
    return f"{d.nb_sites_commune} site(s), {gwh_fr(d.conso_industrielle_commune_gwh or 0)}/an"


def _pression_departement(d: Diagnostic) -> str:
    if not d.nb_sites_departement:
        return "aucun site raccordé au transport"
    rang = f", rang {d.rang_pression_departement}/{d.nb_departements_classes}"
    return (
        f"{d.nb_sites_departement} site(s), {gwh_fr(d.conso_industrielle_departement_gwh)}/an"
        + (rang if d.rang_pression_departement else "")
    )


def _couverture(d: Diagnostic) -> str:
    if d.taux_couverture_region is None:
        return "non publiée" + (" (zone non interconnectée)" if d.est_zni else "")
    statut = {"excedentaire": "excédentaire", "deficitaire": "déficitaire"}.get(
        d.statut_equilibre or "", "?"
    )
    return (
        f"{nombre_fr(d.taux_couverture_region * 100)} %, {statut} ; dépendance"
        f" {d.rang_dependance_region}/{d.nb_regions_classees}"
    )


def _contraintes(d: Diagnostic) -> str:
    if d.est_zni and not d.nb_postes_rte:
        return "réseau hors RTE"
    if not d.nb_contraintes_departement:
        return "aucune"
    return (
        f"{d.nb_contraintes_departement}, dont {d.nb_contraintes_frequentes_departement or 0}"
        " plus de 75 fois par an"
    )


def _postes(d: Diagnostic) -> str:
    if not d.nb_postes_rte:
        return "aucun" + (" (réseau hors RTE)" if d.est_zni else "")
    return (
        f"{d.nb_postes_rte} (HTB1 {d.nb_postes_htb1 or 0}, HTB2 {d.nb_postes_htb2 or 0},"
        f" HTB3 {d.nb_postes_htb3 or 0})"
    )


def _zone(d: Diagnostic) -> str:
    if d.est_zni or d.zone_rte is None:
        return "aucune (réseau hors RTE)" if d.est_zni else "aucune"
    z = d.zone_rte
    condition = "dès les autorisations" if z.priorite == "P1" else "si les projets se concrétisent"
    return f"{z.zone}, {distance_fr(z.distance_km)} ; capacité {z.annee_capacite}, {condition}"


def _site(d: Diagnostic) -> str:
    if d.site_cle_en_main is None:
        return "aucun dans ce territoire"
    site = d.site_cle_en_main
    return f"{site.commune}, {distance_fr(site.distance_km)} ; prêt en {site.maturite_site}"


def _risques(d: Diagnostic, famille: str) -> str:
    if d.risques_erreur is not None:
        return "non évalués (Géorisques injoignable)"
    if d.risques is None:
        return "non consultés"
    if d.risques.maille == "commune":
        recenses = d.risques.selon(Exposition.INCONNU, famille)
        return f"commune seulement : {liste_risques(recenses) or 'aucun'}"
    return liste_risques(d.risques.selon(Exposition.EXPOSE, famille)) or "aucun recensé"


def _carbone(d: Diagnostic) -> str:
    if d.carbone is None:
        return "n.d."
    c = d.carbone
    verdict = "oui" if c.est_decarbone else "non"
    return (
        f"{verdict}, {nombre_court(c.intensite_acv_g_co2e_kwh)} gCO₂e/kWh ({c.systeme_electrique})"
    )


def _locaux(d: Diagnostic) -> str:
    p = d.prix_locaux
    if p is None:
        return "non disponible"
    lieu = "" if p.niveau == "commune" else " (département)"
    ligne = f"{nombre_fr(p.prix_m2_median)} €/m²{lieu}, {p.avis}, {nombre_fr(p.nb_ventes)} ventes"
    if d.surface_m2:
        cout = euros_arrondis(p.prix_m2_projet * d.surface_m2)
        ligne += f" ; {cout} pour {nombre_fr(d.surface_m2)} m²"
        if p.estimation:
            ligne += " à cette adresse"
    return ligne


def _toiture_existante(d: Diagnostic) -> str:
    if not d.solaire_consulte:
        return "—"
    return lignes_obligations_solaires(
        d.batiment, code_departement=d.code_departement, solaire_consulte=True
    )[1]


def _parking(d: Diagnostic) -> str:
    seuil = SEUIL_PARKING_M2.get(d.code_departement, SEUIL_PARKING_DEFAUT_M2)
    return "seuil non fixé" if seuil is None else f"plus de {nombre_fr(seuil)} m²"


def _eau(d: Diagnostic) -> str:
    if d.eau_erreur is not None:
        return "non consultées (VigiEau injoignable)"
    if d.eau is None:
        return "—"
    if not d.eau.zones:
        return "aucun arrêté en vigueur"
    ligne = f"{LIBELLES_NIVEAU[d.eau.niveau_max]} en vigueur"
    if fins := [z.date_fin for z in d.eau.zones if z.date_fin]:
        ligne += f" jusqu'au {max(fins):%d/%m/%Y}"
    return ligne + (" ; usages très réduits ou suspendus" if d.eau.est_contraignante else "")


def _solaire(d: Diagnostic) -> str:
    if d.solaire_erreur is not None:
        return "non évalués (BD TOPO ou PVGIS injoignable)"
    if not d.solaire_consulte or d.productible is None:
        return "—"
    b = d.batiment
    if b is None:
        lieu = "aucun bâtiment à moins de 60 m"
    else:
        qui = b.usage.lower() if b.usage else "usage inconnu"
        position = "" if b.contient_adresse else f", à {nombre_fr(b.distance_m)} m"
        lieu = f"{qui}, {nombre_fr(b.emprise_m2)} m² au sol{position}"
    return f"{lieu} ; {nombre_fr(d.productible.kwh_par_kwc_an)} kWh/kWc/an"


def _acces(d: Diagnostic) -> str:
    if d.acces_routier_erreur is not None:
        return "non évalué (calcul d'itinéraire injoignable)"
    if d.acces_routier is None:
        return "—"
    morceaux = []
    for a in d.acces_routier:
        nom = LIBELLES_ACCES[a.type_acces]
        if a.type_acces == "autoroute":
            nom += f" {a.nom}"
        if a.duree_min is None:
            morceaux.append(f"{nom} {distance_fr(a.distance_vol_km)} à vol d'oiseau")
        else:
            morceaux.append(f"{nom} à {nombre_fr(a.duree_min)} min")
    if not any(a.type_acces == "autoroute" for a in d.acces_routier):
        morceaux.insert(0, "pas d'autoroute à moins de 10 km")
    return " ; ".join(morceaux)


def _zones_activite(d: Diagnostic) -> str:
    if d.zones_activite_erreur is not None:
        return "non consultées (BD TOPO injoignable)"
    if d.nb_zones_activite is None:
        return "—"
    rayon = f"à moins de {RAYON_ZONES_ACTIVITE_KM} km"
    if not d.nb_zones_activite:
        return f"aucune {rayon}"
    proche = d.zones_activite[0]
    lieu = "adresse dedans" if proche.contient_adresse else distance_fr(proche.distance_km)
    return f"{d.nb_zones_activite} {rayon} ; {proche.nom} ({lieu})"


def _aires(d: Diagnostic) -> str:
    if d.aires_erreur is not None:
        return "non consultée (BD TOPO injoignable)"
    if d.aires is None:
        return "—"
    if not d.aires:
        return f"aucune à moins de {RAYON_ZONES_ACTIVITE_KM} km"
    proche = d.aires[0]
    lieu = "adresse dedans" if proche.contient_adresse else distance_fr(proche.distance_km)
    return f"{proche.nom} ({lieu})"


def _friches(d: Diagnostic) -> str:
    if d.nb_friches is None:
        return "—"
    rayon = f"de 1 ha ou plus à moins de {RAYON_FRICHES_KM} km"
    if not d.nb_friches:
        return f"aucune référencée {rayon}"
    proche = d.friches[0]
    surface = nombre_fr(proche.surface_m2 / 10_000, 1)
    return (
        f"{d.nb_friches} {rayon} ; la plus proche : {surface} ha, {distance_fr(proche.distance_km)}"
    )


def _reseaux_chaleur(d: Diagnostic) -> str:
    if d.reseaux_chaleur is None:
        return "—"
    if not d.reseaux_chaleur:
        return f"aucun à moins de {RAYON_RESEAUX_CHALEUR_KM} km"
    proche = d.reseaux_chaleur[0]
    return f"{proche.nom}, {distance_fr(proche.distance_km)}"


def _main_oeuvre(d: Diagnostic) -> str:
    if d.main_oeuvre_erreur is not None:
        return "non évaluée (isochrone injoignable)"
    if (m := d.main_oeuvre) is None:
        return "—"
    if not m.nb_communes:
        return "non disponible"
    return (
        f"{m.niveau} : {nombre_fr(round(m.nb_superieur, -2))} du supérieur,"
        f" {nombre_fr(round(m.nb_cap_bep_bac, -2))} CAP-BEP ou bac"
    )


def _diplomes_par_poste(d: Diagnostic) -> str:
    return ligne_diplomes_par_poste(d.diplomes_par_poste, d.postes) if d.postes else "—"


def _recrutements(d: Diagnostic) -> str:
    if (r := d.recrutements) is None:
        return "—"
    if not r.projets or r.part_difficiles is None:
        return "aucun projet déclaré"
    return f"{nombre_fr(r.projets)} projets, {pourcentage(r.part_difficiles)} difficiles"


def _tissu(d: Diagnostic) -> str:
    return "—" if d.tissu is None else ligne_tissu(d.tissu)


def _meme_secteur(d: Diagnostic) -> str:
    if d.tissu is None or d.activite is None:
        return "—"
    return ligne_meme_secteur(d.tissu, d.activite)


def _facteurs(d: Diagnostic) -> str:
    return phrase_facteurs(verdict(d))


def _cout_site(d: Diagnostic) -> str:
    return ligne_cout_site(d.couts_site) if d.couts_site else "—"


def _brancher_ici(d: Diagnostic) -> str:
    return phrase_verdict(verdict(d))


def _demarche(d: Diagnostic) -> str:
    return prochaine_demarche(verdict(d))


def _zonage(d: Diagnostic) -> str:
    if d.urbanisme is None:
        return "non consulté"
    return lignes_urbanisme(d.urbanisme)[0].split(" : ", 1)[1]


def _trafic(d: Diagnostic) -> str:
    return next((c.valeur for c in verdict(d) if c.nom == "Trafic"), "—")


def _plans(d: Diagnostic) -> str:
    return next(c.valeur for c in verdict(d) if c.nom == "Risques")


def _non_evalues(d: Diagnostic) -> str:
    if d.risques is None or d.risques.maille == "commune":
        return "—"
    return liste_risques(d.risques.selon(Exposition.INCONNU)) or "aucun"


CONCLUSION = "Brancher ici ?"


# La réponse, dans l'ordre d'`essentiel` ; une condition bloquante à une seule adresse suffit à
# faire passer la conclusion en premier
EN_TETE = (
    "Survie à 3 ans (Sirene)",
    "Facteurs",
    CONCLUSION,
    "Démarche suivante",
    "Territoire",
    "Géocodage",
    "Zonage d'urbanisme",
    "Plans de prévention",
)
LIGNES_CRITERE = {
    "Compétences": ("Main-d'œuvre à 45 min", "Diplômés par poste", "Recrutements techniques (BMO)"),
    "Prix des locaux": ("Locaux d'activité (vente DVF)",),
    "Accès": ("Accès routier (voiture)",),
    "Tissu économique": ("Tissu économique (Flores)", "Même secteur que le projet"),
    "Trafic": ("Trafic à proximité", "Aire la plus proche"),
    "Carbone": ("Électricité décarbonée",),
}


def lignes(diagnostics: list[Diagnostic]) -> list[Ligne]:

    def ligne(
        indicateur: str, valeur: Callable[[Diagnostic], str], limite: str | None = None
    ) -> Ligne:
        return Ligne(indicateur, [valeur(d) for d in diagnostics], limite)

    def consultee(*attributs: str) -> bool:
        return any(getattr(d, a) is not None for d in diagnostics for a in attributs)

    resultat = [
        ligne("Survie à 3 ans (Sirene)", phrase_survie, "survie_3_ans"),
        ligne("Facteurs", _facteurs),
        ligne(CONCLUSION, _brancher_ici),
        ligne("Démarche suivante", _demarche),
        ligne("Territoire", _territoire),
        ligne("Géocodage", _geocodage),
        ligne("Zonage d'urbanisme", _zonage, "urbanisme"),
        ligne("Plans de prévention", _plans, "plans_prevention"),
        ligne("Industrie : commune", _pression_commune, "pression_industrielle"),
        ligne("Industrie : département", _pression_departement, "pression_industrielle"),
        ligne("Région : couverture", _couverture, "equilibre_regional"),
        ligne("Contraintes RTE (3-5 ans)", _contraintes, "contraintes_prospectives"),
        ligne("Postes RTE du département", _postes, "postes_rte"),
        ligne("Zone prioritaire RTE", _zone, "zones_raccordement_rte"),
        ligne("Site clé en main (France 2030)", _site, "sites_cles_en_main"),
        ligne("Électricité décarbonée", _carbone, "carbone_territoire"),
        ligne("Locaux d'activité (vente DVF)", _locaux, "prix_locaux"),
    ]
    if any(ligne_proposes(d) for d in diagnostics):
        resultat.append(
            ligne("Valeurs proposées", lambda d: ligne_proposes(d) or "—", "ordres_grandeur")
        )
    if any(ligne_cout_raccordement(d) for d in diagnostics):
        resultat.append(ligne("Coût de raccordement", cout_raccordement_court, "cout_raccordement"))
    if any(d.couts_site for d in diagnostics):
        resultat.append(ligne("Coût du site, sans total", _cout_site, "cout_site"))
    # Une ligne par source consultée à la demande : « — » pour l'adresse qui ne l'a pas été
    if consultee("nb_friches"):
        resultat.append(ligne("Friches (Cartofriches)", _friches, "friches"))
    if consultee("reseaux_chaleur"):
        resultat.append(
            ligne("Réseau de chaleur (France Chaleur Urbaine)", _reseaux_chaleur, "reseaux_chaleur")
        )
    if consultee("nb_zones_activite", "zones_activite_erreur"):
        resultat.append(ligne("Zones d'activité (BD TOPO)", _zones_activite, "zones_activite"))
    if consultee("acces_routier", "acces_routier_erreur"):
        resultat.append(ligne("Accès routier (voiture)", _acces, "acces_routier"))
    if consultee("main_oeuvre", "main_oeuvre_erreur"):
        resultat.append(ligne("Main-d'œuvre à 45 min", _main_oeuvre, "main_oeuvre"))
    if consultee("postes"):
        resultat.append(ligne("Diplômés par poste", _diplomes_par_poste, "main_oeuvre"))
    if consultee("recrutements"):
        resultat.append(
            ligne("Recrutements techniques (BMO)", _recrutements, "recrutements_techniques")
        )
    if consultee("tissu"):
        resultat.append(ligne("Tissu économique (Flores)", _tissu, "tissu_economique"))
        if consultee("activite"):
            resultat.append(ligne("Même secteur que le projet", _meme_secteur, "tissu_economique"))
    if any(d.activite == "irve" for d in diagnostics):
        resultat.append(ligne("Trafic à proximité", _trafic, "trafic_routier"))
    if consultee("aires", "aires_erreur"):
        resultat.append(ligne("Aire la plus proche", _aires, "aires_autoroutieres"))
    if any(d.solaire_consulte for d in diagnostics) or consultee("solaire_erreur"):
        resultat.append(ligne("Bâtiment et solaire (PVGIS)", _solaire, "solaire"))
    resultat.append(ligne("Parking à solariser (APER)", _parking, "obligations_solaires"))
    if any(d.solaire_consulte for d in diagnostics):
        resultat.append(
            ligne("Toiture existante (L171-5)", _toiture_existante, "obligations_solaires")
        )
    if consultee("eau", "eau_erreur"):
        resultat.append(ligne("Restrictions d'eau (VigiEau)", _eau, "restrictions_eau"))
    if any(d.risques is not None or d.risques_erreur is not None for d in diagnostics):
        resultat += [
            ligne("Risques naturels", lambda d: _risques(d, "naturel"), "risques_site"),
            ligne("Risques technologiques", lambda d: _risques(d, "technologique"), "risques_site"),
            ligne("Non évalués à l'adresse", _non_evalues, "risques_site"),
        ]
    # Conclusion et conditions, puis ce qui départage dans l'ordre du projet, puis le reste
    rangs = {nom: k for k, nom in enumerate(EN_TETE)}
    if any(a_un_obstacle(verdict(d)) for d in diagnostics):
        rangs[CONCLUSION] = -1
    for critere in verdict(diagnostics[0]):
        for nom in LIGNES_CRITERE.get(critere.nom, ()):
            rangs[nom] = len(rangs)
    rangs["Coût de raccordement"] = len(rangs)
    return sorted(resultat, key=lambda x: rangs.get(x.indicateur, len(rangs)))


# Les lignes de même valeur ne départagent rien : elles sortent du tableau. La conclusion y reste
def partager(tableau: list[Ligne]) -> tuple[list[Ligne], list[Ligne]]:
    differentes, identiques = [], []
    for ligne in tableau:
        meme = len(ligne.valeurs) > 1 and len(set(ligne.valeurs)) == 1
        (identiques if meme and ligne.indicateur != CONCLUSION else differentes).append(ligne)
    return differentes, identiques


# Lignes du raccordement qui dépendent du projet, pas de l'adresse
PREFIXES_COMMUNS = ("Puissance", "Préciser", "Délai", "Coût du retard")


def communs(diagnostics: list[Diagnostic]) -> list[str]:
    reference = next((d for d in diagnostics if not d.est_zni), diagnostics[0])
    blocs = sections(reference)
    # Même warehouse pour toutes les adresses : une seule date
    resultat = [ligne_chargements(reference.chargements)]
    raccordement = next(s for s in blocs if s.titre.startswith("3."))
    resultat += [
        contenu
        for nature, contenu in raccordement.elements
        if nature == "texte" and contenu.startswith(PREFIXES_COMMUNS)
    ]
    # La règle des toitures neuves est nationale ; parking et bâtiment existant sont au tableau
    neuf = lignes_obligations_solaires(
        None, code_departement=reference.code_departement, solaire_consulte=False
    )[0]
    resultat.append(f"Obligation solaire : {neuf}")
    for bloc in blocs:
        if bloc.titre.startswith(("4.", "5.")):
            resultat.append(bloc.titre[3:])
            # Le verdict carbone dépend du territoire : il est dans le tableau
            resultat += [
                f"  {c}"
                for nature, c in bloc.elements
                if nature == "texte" and not c.startswith("Électricité du réseau")
            ]
    if any(d.est_zni for d in diagnostics):
        resultat.append(
            "La Corse et l'outre-mer ont leurs propres barèmes réglementés : les prix ci-dessus"
            " valent pour la métropole continentale."
        )
    return resultat


def limites(diagnostics: list[Diagnostic], tableau: list[Ligne]) -> list[tuple[str, str]]:
    references = diagnostics[0].limites
    codes: list[str] = []
    for ligne in tableau:
        if ligne.limite and ligne.limite not in codes:
            codes.append(ligne.limite)
    codes += [c for c in ("seuil_raccordement", "capacite_raccordement", "prix_entreprise",
                          "cout_profil") if c not in codes]  # fmt: skip
    if any(d.delais for d in diagnostics):
        codes.append("delais_mise_en_service")
    if any(d.marge_mensuelle_eur for d in diagnostics):
        codes.append("cout_retard")
    return [(code, references[code]) for code in codes if code in references]


LARGEUR_INDICATEUR = 26


def formater_comparaison(diagnostics: list[Diagnostic], *, largeur: int = 120) -> str:
    tableau = lignes(diagnostics)
    n = len(diagnostics)
    colonne = max(18, (largeur - LARGEUR_INDICATEUR - 3 * n) // n)
    separateur = "-" * (LARGEUR_INDICATEUR + n * (colonne + 3))

    def rangee(cellules: list[str], indicateur: str = "") -> list[str]:
        replies = [textwrap.wrap(c, colonne) or [""] for c in cellules]
        etiquette = textwrap.wrap(indicateur, LARGEUR_INDICATEUR) or [""]
        hauteur = max(len(etiquette), *(len(r) for r in replies))
        sortie = []
        for i in range(hauteur):
            gauche = etiquette[i] if i < len(etiquette) else ""
            droite = " | ".join((r[i] if i < len(r) else "").ljust(colonne) for r in replies)
            sortie.append(f"{gauche.ljust(LARGEUR_INDICATEUR)} | {droite}".rstrip())
        return sortie

    texte = [f"COMPARAISON DE {n} ADRESSES (sans classement)", ""]
    texte += rangee([f"{i}. {d.territoire.adresse}" for i, d in enumerate(diagnostics, 1)])
    texte.append(separateur)
    differentes, identiques = partager(tableau)
    for ligne in differentes:
        texte += rangee(ligne.valeurs, ligne.indicateur)
        texte.append(separateur)
    texte += ["", "IDENTIQUE POUR TOUTES LES ADRESSES"]
    texte += [f"  {ligne.indicateur} : {ligne.valeurs[0]}" for ligne in identiques]
    texte += [f"  {c}" for c in communs(diagnostics)]
    texte += ["", "LIMITES"]
    texte += [f"  ↳ {limite}" for _, limite in limites(diagnostics, tableau)]
    return "\n".join(texte)


def _cellule_md(texte: str) -> str:
    return texte.replace("|", "\\|")


def comparaison_en_markdown(diagnostics: list[Diagnostic]) -> str:
    tableau = lignes(diagnostics)
    differentes, identiques = partager(tableau)
    entete = ["Indicateur", *(d.territoire.adresse for d in diagnostics)]
    texte = [
        f"# Comparaison de {len(diagnostics)} adresses",
        "",
        "*Sans classement : d'abord ce qui diffère d'une adresse à l'autre, puis ce qui est"
        " identique ; les limites sont en fin de document.*",
        "",
        "| " + " | ".join(_cellule_md(c) for c in entete) + " |",
        "|" + "|".join("---" for _ in entete) + "|",
    ]
    texte += [
        "| " + " | ".join(_cellule_md(c) for c in [ligne.indicateur, *ligne.valeurs]) + " |"
        for ligne in differentes
    ]
    texte += ["", "## Identique pour toutes les adresses", ""]
    texte += [f"- {ligne.indicateur} : {ligne.valeurs[0]}" for ligne in identiques]
    texte += [f"- {c.strip()}" for c in communs(diagnostics)]
    texte += ["", "## Limites", ""]
    texte += [f"- {limite}" for _, limite in limites(diagnostics, tableau)]
    return "\n".join(texte) + "\n"


def comparaison_en_csv(diagnostics: list[Diagnostic]) -> str:
    sortie = io.StringIO()
    ecrivain = csv.writer(sortie, delimiter=";", lineterminator="\n")
    ecrivain.writerow(
        ["indicateur", *(d.territoire.adresse for d in diagnostics), "identique", "limite"]
    )
    differentes, identiques = partager(lignes(diagnostics))
    for groupe, identique in ((differentes, "non"), (identiques, "oui")):
        for ligne in groupe:
            limite = diagnostics[0].limites.get(ligne.limite or "", "")
            ecrivain.writerow([ligne.indicateur, *ligne.valeurs, identique, limite])
    return sortie.getvalue()


def comparaison_en_json(diagnostics: list[Diagnostic]) -> str:
    tableau = lignes(diagnostics)
    differentes, identiques = partager(tableau)
    contenu = {
        "adresses": [d.territoire.adresse for d in diagnostics],
        "tableau": [
            {
                "indicateur": ligne.indicateur,
                "valeurs": ligne.valeurs,
                "limite": ligne.limite,
                "identique": groupe is identiques,
            }
            for groupe in (differentes, identiques)
            for ligne in groupe
        ],
        "communs": [c.strip() for c in communs(diagnostics)],
        "limites": dict(limites(diagnostics, tableau)),
        "diagnostics": [diagnostic_en_dict(d) for d in diagnostics],
    }
    return json.dumps(contenu, ensure_ascii=False, indent=2)
