"""Lignes de sortie sur le site : risques, foncier, eau, solaire, main-d'œuvre, desserte."""

from __future__ import annotations

from datetime import date

from ingestion.acces_routier import Acces
from ingestion.diagnostic.formats import MOIS, distance_fr, nombre_fr, pourcentage
from ingestion.diagnostic.modeles import (
    SEUIL_AUTORISATION_ZRE_M3H,
    Friche,
    PermisActivite,
    PlanPrevention,
    ProfilCommune,
    Recharge,
    ReseauChaleur,
    SecteurTissu,
    Survie,
    Tissu,
    TissuEconomique,
    Trafic,
    ZoneRepartition,
)
from ingestion.diagnostic.requetes import (
    RAYON_BORNES_KM,
    RAYON_FRICHES_KM,
    RAYON_PERMIS_KM,
    RAYON_RESEAUX_CHALEUR_KM,
    RAYON_TRAFIC_KM,
)
from ingestion.eau import LIBELLES_NIVEAU, LIBELLES_TYPE, SituationEau
from ingestion.georisques import (
    RAYON_ICPE_KM,
    RAYON_SEVESO_KM,
    RAYON_SOLS_M,
    Exposition,
    Risque,
    RisquesSite,
    Voisinage,
)
from ingestion.image_site import ImageSite
from ingestion.main_oeuvre import (
    DiplomesParPoste,
    MainOeuvre,
    Recrutements,
)
from ingestion.solaire import (
    ECHEANCE_EXISTANTS,
    ECHEANCE_GRAND_PARKING,
    ECHEANCE_PARKING,
    EMPRISE_TOITURE_M2,
    PERTES_PCT,
    SEUIL_GRAND_PARKING_M2,
    SEUIL_PARKING_DEFAUT_M2,
    SEUIL_PARKING_M2,
    USAGES_SOUMIS,
    Batiment,
    Productible,
    part_toiture,
)
from ingestion.urbanisme import MARGE_M, Urbanisme
from ingestion.zones_activite import (
    RAYON_KM as RAYON_ZONES_ACTIVITE_KM,
)
from ingestion.zones_activite import ZoneActivite


# Le voisinage informe sans changer l'état du critère : un Seveso seuil haut impose un plan de
# prévention technologique, que les plans de la commune donnent déjà
def voisinage_court(v: Voisinage | None) -> str:
    if v is None:
        return ""
    if v.seveso:
        s = v.seveso[0]
        phrase = f" Seveso le plus proche : {s.nom} ({s.seveso}) {distance_fr(s.distance_km)}."
    else:
        phrase = f" Aucun établissement Seveso en exploitation à moins de {RAYON_SEVESO_KM} km."
    if v.sis:
        phrase += (
            f" Secteurs d'information sur les sols à moins de {RAYON_SOLS_M} m : {len(v.sis)}."
        )
    return phrase


def lignes_voisinage(v: Voisinage) -> list[str]:
    argiles = (
        f"Argiles (retrait-gonflement) à l'adresse : {v.argiles.lower()}"
        if v.argiles
        else "Argiles (retrait-gonflement) : territoire non couvert par la carte d'exposition"
    )
    cavites = f"Cavités souterraines à moins de {RAYON_SOLS_M} m : {v.nb_cavites or 'aucune'}"
    seveso = f"Seveso en exploitation à moins de {RAYON_SEVESO_KM} km : " + (
        "; ".join(
            f"{s.nom} ({s.seveso}, {s.commune}) {distance_fr(s.distance_km)}" for s in v.seveso
        )
        or "aucun"
    )
    icpe = (
        f"Installations classées en exploitation à moins de {RAYON_ICPE_KM} km : {v.nb_icpe}"
        f" (dont {v.nb_icpe_autorisation} sous autorisation, le reste sous enregistrement)"
    )
    sols = [
        f"secteurs d'information sur les sols {len(v.sis)}"
        + (f" ({', '.join(v.sis)})" if v.sis else ""),
        f"servitudes d'utilité publique {v.nb_sup}",
        f"sites pollués en cours d'instruction {v.nb_instructions_en_cours}",
        f"anciens sites industriels ou de service (CASIAS) {v.nb_casias}",
    ]
    return [
        argiles,
        cavites,
        seveso,
        icpe,
        f"Sols pollués à moins de {RAYON_SOLS_M} m : " + " ; ".join(sols),
    ]


def risques_recenses(r: RisquesSite | None) -> str:
    if r is None:
        return "Risques recensés non consultés : à vérifier sur georisques.gouv.fr."
    if r.maille == "adresse":
        exposes = r.selon(Exposition.EXPOSE)
        if not exposes:
            return "Aucun risque recensé à l'adresse (rapport Géorisques)."
        return f"Recensés à l'adresse : {liste_risques(exposes)}."
    recenses = r.selon(Exposition.INCONNU)
    if not recenses:
        return "Aucun risque recensé dans la commune (export GASPAR)."
    return f"Recensés dans la commune, sans plan de prévention : {liste_risques(recenses)}."


# « PPRI de Paris (inondation, approuvé en 2007) », les premiers seulement si `limite`
def lignes_urbanisme(u: Urbanisme) -> list[str]:
    if u.zones is None:
        zonage = "non lu"
    else:
        zonage = " et ".join(z.description for z in u.zones) or "aucun publié à cette adresse"
    lignes = [f"Zonage d'urbanisme : {zonage}"]
    if u.touches:
        plans = ", ".join(
            f"{p.nom} (à {nombre_fr(p.distance_m)} m)"
            if p.distance_m
            else f"{p.nom} (adresse dedans)"
            for p in u.touches
        )
        lignes.append(f"Périmètres de plans de prévention à moins de {MARGE_M} m : {plans}")
    elif u.familles_lues:
        lignes.append(f"Périmètres de plans de prévention à moins de {MARGE_M} m : aucun publié")
    return lignes


def liste_plans(plans: list[PlanPrevention], limite: int | None = None) -> str:
    cites = plans if limite is None else plans[:limite]
    texte = ", ".join(_plan_court(p) for p in cites)
    if (reste := len(plans) - len(cites)) > 0:
        texte += f" et {reste} autre{'s' if reste > 1 else ''}"
    return texte


def _plan_court(p: PlanPrevention) -> str:
    date_etat = p.date_approbation if p.etat == "approuvé" else p.date_prescription
    etat = f"{p.etat} en {date_etat.year}" if date_etat else p.etat
    familles = f"{p.risques.lower()}, " if p.risques else ""
    return f"{p.libelle_plan} ({familles}{etat})"


def ligne_zones_repartition(zones: list[ZoneRepartition]) -> str:
    if not zones:
        return (
            "hors zone de répartition des eaux : aucun déficit structurel de la ressource reconnu"
            " par arrêté à cette adresse"
        )
    noms = ", ".join(
        f"{z.nom} ({z.ressource})" if z.nom else f"zone sans nom publié ({z.ressource})"
        for z in zones
    )
    return (
        "en zone de répartition des eaux, ressource reconnue insuffisante face aux besoins :"
        f" {noms} ; un prélèvement non domestique dans la ressource visée est soumis à"
        " autorisation dès"
        f" {SEUIL_AUTORISATION_ZRE_M3H} m³/h, à déclaration en dessous (R214-1, rubrique 1.3.1.0)"
    )


def ligne_main_oeuvre(m: MainOeuvre) -> str:
    if not m.nb_communes:
        return (
            f"non disponible : aucune commune recensée par l'Insee à moins de {m.minutes} min"
            " en voiture"
        )
    communes = "commune" if m.nb_communes == 1 else f"{m.nb_communes} communes"
    return (
        f"{nombre_fr(round(m.nb_superieur, -2))} diplômés du supérieur et"
        f" {nombre_fr(round(m.nb_cap_bep_bac, -2))} titulaires d'un CAP-BEP ou d'un bac, parmi"
        f" {nombre_fr(round(m.nb_15_ans_plus, -2))} habitants de 15 ans ou plus ({communes} à"
        f" moins de {m.minutes} min en voiture, recensement {m.millesime})"
    )


def ligne_diplomes_par_poste(r: DiplomesParPoste | None, postes: int) -> str:
    if r is None:
        return "non disponible, faute de diplômés comptés autour de l'adresse"
    superieur, cap_bep_bac = (
        nombre_fr(v, 1 if v < 10 else 0) for v in (r.superieur, r.cap_bep_bac)
    )
    pluriel = "s" if postes > 1 else ""
    return (
        f"{superieur} du supérieur, {cap_bep_bac} CAP-BEP ou bac, pour {nombre_fr(postes)}"
        f" poste{pluriel}"
    )


# Zone d'emploi, commune, puis les secteurs qui y pèsent le plus
NB_SECTEURS_CITES = 3


def ligne_tissu(t: TissuEconomique) -> str:
    commune = (
        "aucun établissement employeur dans la commune"
        if t.commune is None
        else f"dont {_effectifs(t.commune)} dans la commune"
    )
    secteurs = ", ".join(
        f"{s.libelle} ({pourcentage(s.part_salaries)})"
        for s in t.zone.secteurs[:NB_SECTEURS_CITES]
        if s.part_salaries
    )
    return (
        f"zone d'emploi {t.zone_emploi}, {_effectifs(t.zone)} fin {t.millesime}, {commune} ;"
        f" premiers secteurs de la zone : {secteurs}"
    )


def _effectifs(t: Tissu | SecteurTissu) -> str:
    if not t.nb_etablissements:
        return "aucun établissement"
    return (
        f"{nombre_fr(t.nb_etablissements)} établissement{'s' if t.nb_etablissements > 1 else ''}"
        f" et {nombre_fr(t.nb_salaries)} salarié{'s' if t.nb_salaries > 1 else ''}"
    )


# Les 17 secteurs sont larges : la ligne nomme celui auquel l'activité est rapprochée
def ligne_meme_secteur(t: TissuEconomique, activite: str) -> str:
    if activite not in SECTEURS_ACTIVITE:
        return "aucun des 17 secteurs de l'Insee n'isole cette activité"
    zone = _cumul(t.zone, activite)
    morceaux = [f"{SECTEURS_ACTIVITE[activite]}, {_effectifs(zone)} dans la zone d'emploi"]
    if zone.part_salaries is not None and zone.part_salaries_france is not None:
        morceaux.append(
            f"soit {pourcentage(zone.part_salaries)} de ses salariés"
            f" ({pourcentage(zone.part_salaries_france)} en France)"
        )
    if t.commune is not None and t.commune.secteurs:
        morceaux.append(f"dont {_effectifs(_cumul(t.commune, activite))} dans la commune")
    return ", ".join(morceaux)


SECTEURS_ACTIVITE = {
    "data-center": "information et communication",
    "industrie": "industrie manufacturière",
    "logistique": "transports et entreposage",
}


POSITIONS_SURVIE = {
    "au-dessus": "plus qu'en France",
    "comparable": "comme en France",
    "en dessous": "moins qu'en France",
}


def survie_courte(s: Survie) -> str:
    return f"{pourcentage(s.part_active)} encore actifs, {POSITIONS_SURVIE[s.position_france]}"


def ligne_survie(s: Survie, activite: str | None) -> str:
    if s.activite != "ensemble":
        perimetre = SECTEURS_ACTIVITE[s.activite]
    elif activite in SECTEURS_ACTIVITE:
        perimetre = f"toutes activités, faute d'assez d'ouvertures en {SECTEURS_ACTIVITE[activite]}"
    else:
        perimetre = "toutes activités"
    return (
        f"{pourcentage(s.part_active)} des {nombre_fr(s.nb_ouvertures)} établissements ouverts"
        f" de {s.premiere_annee} à {s.derniere_annee} dans la zone d'emploi {s.zone_emploi}"
        f" ({perimetre}) étaient encore actifs 3 ans après,"
        f" {POSITIONS_SURVIE[s.position_france]} à activités égales"
        f" ({pourcentage(s.part_active_france)})"
    )


INTRO_COMPARABLES = (
    "par ordre alphabétique, sans classement. Critères : de la moitié au double des habitants de"
    " 15 ans et plus, des salariés et des habitants à 30 km à vol d'oiseau ; au plus 30 % des"
    " salariés à changer de secteur pour retrouver la même répartition ; une seule commune par zone"
    " d'emploi, hors celle de l'adresse"
)


def ligne_profil_commune(p: ProfilCommune) -> str:
    morceaux = [
        f"{nombre_fr(p.nb_habitants)} habitants de 15 ans et plus",
        f"{nombre_fr(p.nb_salaries)} salariés, d'abord "
        + " et ".join(f"{s['secteur']} ({pourcentage(s['part_salaries'])})" for s in p.secteurs),
        f"{nombre_fr(p.nb_habitants_30_km)} habitants à 30 km",
    ]
    if p.ecart_activites is not None:
        morceaux.append(f"écart d'activités de {pourcentage(p.ecart_activites)}")
    survie = (
        "survie non évaluée"
        if p.part_active is None
        else f"{pourcentage(p.part_active)} encore actifs 3 ans après,"
        f" {POSITIONS_SURVIE[p.position_france]}"
    )
    morceaux.append(f"zone d'emploi {p.zone_emploi}, toutes activités : {survie}")
    return f"{p.commune} ({p.code_departement}) : {' ; '.join(morceaux)}"


# L'industrie couvre cinq des 17 secteurs
def _cumul(t: Tissu, activite: str) -> SecteurTissu:
    siens = [s for s in t.secteurs if s.activite == activite]
    return SecteurTissu(
        SECTEURS_ACTIVITE[activite],
        activite,
        sum(s.nb_etablissements for s in siens),
        sum(s.nb_salaries for s in siens),
        sum(s.part_salaries or 0 for s in siens) if siens else None,
        sum(s.part_salaries_france or 0 for s in siens) if siens else None,
    )


def ligne_recrutements(r: Recrutements) -> str:
    if not r.projets:
        ligne = (
            f"aucun projet de recrutement déclaré en {r.annee} pour les métiers de l'électricité,"
            " du froid et de la maintenance dans le département"
        )
    else:
        difficiles = (
            ""
            if r.part_difficiles is None
            else f", dont {pourcentage(r.part_difficiles)} jugés difficiles par les employeurs"
        )
        ligne = (
            f"{nombre_fr(r.projets)} projets de recrutement en {r.annee} pour les métiers de"
            f" l'électricité, du froid et de la maintenance dans le département{difficiles}"
        )
    if r.nb_lignes_secretes:
        ligne += (
            f" ; {nombre_fr(r.nb_lignes_secretes)} des {nombre_fr(r.nb_lignes)} croisements"
            " bassin-métier sont sous secret statistique et ne sont pas comptés"
        )
    return ligne


def ligne_eau(eau: SituationEau) -> str:
    if not eau.zones:
        return "aucun arrêté de restriction des usages de l'eau en vigueur à cette adresse"
    zones = ", ".join(
        f"{LIBELLES_TYPE.get(z.type_zone, z.type_zone)} ({LIBELLES_NIVEAU[z.niveau]})"
        for z in sorted(eau.zones, key=lambda z: -z.rang)
    )
    fins = [z.date_fin for z in eau.zones if z.date_fin]
    phrase = f"niveau {LIBELLES_NIVEAU[eau.niveau_max]} en vigueur : {zones}"
    if fins:
        phrase += f", jusqu'au {max(fins):%d/%m/%Y}"
    if eau.est_contraignante:
        phrase += (
            " ; à ce niveau, les usages de l'eau des entreprises peuvent être très réduits"
            " ou suspendus selon l'arrêté"
        )
    else:
        phrase += (
            " ; à ce niveau, l'arrêté appelle surtout à la sobriété : en lire les usages encadrés"
        )
    return phrase


LIBELLES_ACCES = {
    "autoroute": "autoroute",
    "port": "port",
    "aeroport": "aéroport",
    "rail": "rail-route",
}


def ligne_acces(acces: list[Acces]) -> str:
    morceaux = []
    for a in acces:
        nom = f"{LIBELLES_ACCES[a.type_acces]} {a.nom}"
        if a.duree_min is None or a.distance_route_km is None:
            morceaux.append(
                f"{nom} {distance_fr(a.distance_vol_km)} à vol d'oiseau (trajet non calculé)"
            )
        else:
            morceaux.append(
                f"{nom} à {nombre_fr(a.duree_min)} min ({nombre_fr(a.distance_route_km)} km)"
            )
    if not any(a.type_acces == "autoroute" for a in acces):
        morceaux.insert(0, "aucune autoroute à moins de 10 km")
    return " ; ".join(morceaux)


def ligne_solaire(batiment: Batiment | None, productible: Productible) -> str:
    if batiment is None:
        lieu = "aucun bâtiment de la BD TOPO à moins de 60 m de l'adresse"
    else:
        qui = batiment.usage.lower() if batiment.usage else "usage inconnu"
        taille = f"{nombre_fr(batiment.emprise_m2)} m² au sol"
        if batiment.hauteur_m:
            taille += f", {nombre_fr(batiment.hauteur_m, 1)} m de haut"
        position = (
            "sur l'adresse"
            if batiment.contient_adresse
            else f"à {nombre_fr(batiment.distance_m)} m"
        )
        lieu = f"bâtiment {qui} {position} ({taille})"
    angles = ""
    if productible.inclinaison_deg is not None:
        angles = f", inclinaison {nombre_fr(productible.inclinaison_deg)}° optimale"
    return (
        f"{lieu} ; productible de {nombre_fr(productible.kwh_par_kwc_an)} kWh par kWc et par an"
        f" (panneaux fixes{angles}, pertes de {PERTES_PCT} %, PVGIS)"
    )


def _jour(j: date) -> str:
    return f"{'1er' if j.day == 1 else j.day} {MOIS[j.month - 1]} {j.year}"


def lignes_obligations_solaires(
    batiment: Batiment | None,
    *,
    code_departement: str,
    solaire_consulte: bool,
    aujourd_hui: date | None = None,
) -> list[str]:
    jour = aujourd_hui or date.today()
    part, suivante = part_toiture(jour)
    neuf = (
        f"bâtiment neuf, extension ou rénovation lourde de plus de {EMPRISE_TOITURE_M2} m² au sol"
        f" (industrie, entrepôt, commerce, bureaux) : énergie renouvelable ou végétalisation sur"
        f" {part} % de la toiture au moins"
    )
    if suivante:
        neuf += f", {suivante[1]} % à compter du {_jour(suivante[0])}"
    resultat = [neuf + " (CCH L171-4)"]
    if solaire_consulte:
        if batiment is None:
            resultat.append("bâtiment existant non identifié : obligation de 2028 non évaluée")
        elif batiment.usage not in USAGES_SOUMIS:
            qui = batiment.usage.lower() if batiment.usage else "inconnu"
            resultat.append(
                f"bâtiment existant d'usage {qui} selon la BD TOPO : hors de la liste de L171-5"
                if batiment.usage and batiment.usage != "Indifférencié"
                else "bâtiment existant d'usage inconnu : obligation de 2028 à vérifier"
            )
        elif batiment.emprise_m2 < EMPRISE_TOITURE_M2:
            resultat.append(
                f"bâtiment existant de {nombre_fr(batiment.emprise_m2)} m² au sol, sous le seuil de"
                f" {EMPRISE_TOITURE_M2} m² de L171-5"
            )
        else:
            resultat.append(
                f"bâtiment existant de {nombre_fr(batiment.emprise_m2)} m² au sol : même obligation"
                f" au {_jour(ECHEANCE_EXISTANTS)}, sur une surface de toiture fixée par décret"
                " (CCH L171-5)"
            )
    seuil = SEUIL_PARKING_M2.get(code_departement, SEUIL_PARKING_DEFAUT_M2)
    if seuil is None:
        resultat.append(
            "parc de stationnement extérieur : seuil non fixé par décret pour ce territoire"
            " (loi APER, art. 40 VI)"
        )
    else:
        resultat.append(
            f"parc de stationnement extérieur de plus de {nombre_fr(seuil)} m² : ombrières"
            " d'énergie renouvelable sur la moitié de sa surface (ou ombrières sur 35 % de"
            " cette moitié, le reste végétalisé), au plus tard le"
            f" {_jour(ECHEANCE_GRAND_PARKING)} dès {nombre_fr(SEUIL_GRAND_PARKING_M2)} m², le"
            f" {_jour(ECHEANCE_PARKING)} en dessous (loi APER, art. 40, modifiée le 26 novembre"
            " 2025)"
        )
    return resultat


def ligne_zones_activite(nb: int, zones: list[ZoneActivite]) -> str:
    if not nb:
        return (
            f"aucune zone d'activité ou industrielle à moins de {RAYON_ZONES_ACTIVITE_KM} km"
            " (BD TOPO)"
        )
    details = [
        f"{z.nom} ({nombre_fr(z.surface_ha, 1 if z.surface_ha < 10 else 0)} ha, "
        + ("l'adresse est dedans" if z.contient_adresse else distance_fr(z.distance_km))
        + ")"
        for z in zones
    ]
    pluriel = "s" if nb > 1 else ""
    return (
        f"{nb} zone{pluriel} d'activité ou industrielle{pluriel} à moins de"
        f" {RAYON_ZONES_ACTIVITE_KM} km ; les plus proches : {' ; '.join(details)}"
    )


def ligne_friches(nb: int, friches: list[Friche]) -> str:
    if not nb:
        return (
            f"aucune friche de 1 ha ou plus référencée à moins de {RAYON_FRICHES_KM} km"
            " (inventaire déclaratif : une friche non référencée n'y figure pas)"
        )
    pluriel = "s" if nb > 1 else ""
    details = []
    for f in friches:
        zone = f", zone {f.type_zone_urbanisme}" if f.type_zone_urbanisme else ""
        statut = f", {f.statut}" if f.statut else ""
        details.append(
            f"{f.nom} à {f.commune or 'commune inconnue'} ({f.type_friche}, "
            f"{nombre_fr(f.surface_m2 / 10_000, 1)} ha{zone}{statut}) {distance_fr(f.distance_km)}"
        )
    return (
        f"{nb} friche{pluriel} de 1 ha ou plus à moins de {RAYON_FRICHES_KM} km ; les plus"
        f" proches : {' ; '.join(details)}"
    )


def ligne_permis_activite(p: PermisActivite) -> str:
    objet = "permis d'industrie ou d'entrepôt de 5 000 m² ou plus"
    periode = f"de {p.annee_debut} à {p.annee_fin}"
    total = p.nb_commune + p.nb_autour
    if not total:
        return f"aucun {objet} {periode} dans la commune ni à moins de {RAYON_PERMIS_KM} km"
    return (
        f"{nombre_fr(total)} {objet} {periode}, dont {nombre_fr(p.nb_commune)} dans la commune et"
        f" {nombre_fr(p.nb_autour)} dans les autres communes à moins de {RAYON_PERMIS_KM} km ;"
        f" chantier déjà ouvert pour {nombre_fr(p.nb_chantiers)}"
    )


def ligne_reseaux_chaleur(reseaux: list[ReseauChaleur]) -> str:
    if not reseaux:
        return f"aucun réseau recensé à moins de {RAYON_RESEAUX_CHALEUR_KM} km"
    details = []
    for r in reseaux:
        lieu = f" ({r.communes})" if r.communes and r.communes != r.nom else ""
        precisions = [] if r.a_trace else ["tracé non publié, centre de la commune"]
        if r.taux_enr_pct is not None:
            precisions.append(
                f"{nombre_fr(r.taux_enr_pct)} % d'énergies renouvelables et de récupération"
            )
        if r.classe:
            precisions.append("classé")
        suite = f", {', '.join(precisions)}" if precisions else ""
        details.append(f"{r.nom}{lieu} {distance_fr(r.distance_km)}{suite}")
    return f"le plus proche, {' ; puis '.join(details)}"


def liste_risques(risques: list[Risque]) -> str:
    return ", ".join(f"{r.libelle} ({r.niveau})" if r.niveau else r.libelle for r in risques)


def libelle_prise_de_vue(debut: date, fin: date) -> str:
    if debut == fin:
        return f"le {debut.day} {MOIS[debut.month - 1]} {debut.year}"
    if (debut.month, debut.year) == (fin.month, fin.year):
        return f"du {debut.day} au {fin.day} {MOIS[fin.month - 1]} {fin.year}"
    return (
        f"du {debut.day} {MOIS[debut.month - 1]} {debut.year}"
        f" au {fin.day} {MOIS[fin.month - 1]} {fin.year}"
    )


def ligne_image_site(image: ImageSite) -> str:
    prise = libelle_prise_de_vue(image.debut, image.fin)
    return (
        f"vue aérienne de {image.cote_m} m de côté, prise de vue {prise}"
        f" (BD ORTHO de l'IGN) : {image.url}"
    )


PROCEDURE_AIRES = (
    "sur une autoroute concédée, seule la société d'autoroute demande le raccordement des bornes à"
    " Enedis, pour une aire inscrite au schéma directeur de l'État (procédure Enedis-NMO-RAC_017E,"
    " septembre 2026)"
)


# Une aire a rarement une adresse à elle : le point tombe à côté, d'où la règle dite aussi de loin
def ligne_aires(aires: list[ZoneActivite]) -> str:
    if not aires:
        return f"aucune à moins de {RAYON_ZONES_ACTIVITE_KM} km."
    if aires[0].contient_adresse:
        return f"l'adresse est sur : {aires[0].nom} ; {PROCEDURE_AIRES}."
    proches = ", ".join(f"{a.nom} ({distance_fr(a.distance_km)})" for a in aires)
    return (
        f"{proches}. Si le projet est sur l'une d'elles : {PROCEDURE_AIRES}. Sinon, la procédure"
        " ordinaire s'applique ; l'État prévoit d'équiper 917 aires du réseau national d'ici 2035,"
        " des bornes peuvent donc s'y ajouter."
    )


def ligne_recharge(r: Recharge | None, t: Trafic | None) -> str:
    morceaux = []
    if r is not None:
        morceaux.append(
            f"{nombre_fr(r.nb_points)} points de charge ouverts au public à moins de"
            f" {RAYON_BORNES_KM} km ({nombre_fr(r.nb_emplacements)} emplacements,"
            f" {nombre_fr(r.puissance_mw, 1)} MW installés), dont"
            f" {nombre_fr(r.nb_points_rapides)} de 150 kW ou plus"
        )
    if t is not None:
        lourds = (
            ""
            if t.part_poids_lourds_pct is None
            else f", dont {nombre_fr(t.part_poids_lourds_pct)} % de poids lourds"
        )
        morceaux.append(
            f"route nationale ou autoroute la plus proche : {t.route} {distance_fr(t.distance_km)},"
            f" {nombre_fr(t.vehicules_par_jour)} véhicules par jour en {t.annee}{lourds}"
        )
    else:
        morceaux.append(
            f"aucun comptage publié sur le réseau national à moins de {RAYON_TRAFIC_KM} km"
        )
    return " ; ".join(morceaux) + "."
