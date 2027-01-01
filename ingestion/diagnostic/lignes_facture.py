"""Lignes de sortie sur la facture, le raccordement et l'activité du projet."""

from __future__ import annotations

from ingestion.courbe import BilanCourbe
from ingestion.diagnostic.formats import (
    distance_fr,
    euros_arrondis,
    gwh_fr,
    libelle_semestre,
    nombre_court,
    nombre_fr,
    pourcentage,
)
from ingestion.diagnostic.modeles import (
    ACTIVITES,
    CATEGORIES_PALIER,
    DOMAINES_TURPE,
    LIBELLES_ACCISE,
    Carbone,
    Continuite,
    Delai,
    Diagnostic,
    EntreprisesAdresse,
    EntreprisesCommune,
    PartChiffreAffaires,
    PartValeurAjoutee,
    PosteCout,
    PrixLocaux,
    Seuil,
    ZoneRte,
)
from ingestion.ecretage import Ecretage
from ingestion.turpe import (
    DOMAINES_PAR_CLASSE,
    PROFIL_ACTIVITE,
    PROFIL_COURBE,
    Acheminement,
)

_GRANDS_SECTEURS = {
    "INDUSTRIE": "industrie",
    "TERTIAIRE": "tertiaire",
    "AGRICULTURE": "agriculture",
    "INCONNU": "secteur inconnu",
}


def ligne_entreprises_adresse(e: EntreprisesAdresse) -> str:
    secteur = _GRANDS_SECTEURS.get(e.grand_secteur, e.grand_secteur.lower())
    activite = f", {e.libelle_naf2}" if e.libelle_naf2 else ""
    return (
        f"{e.nb_sites} site(s) d'entreprise consommant {nombre_fr(e.consommation_mwh, 1)} MWh"
        f" en {e.annee} ({secteur}{activite} ; Enedis)"
    )


def ligne_entreprises_commune(e: EntreprisesCommune) -> str:
    phrase = (
        f"{e.nb_sites} site(s), {gwh_fr(e.consommation_gwh)}/an en {e.annee}, dont industrie"
        f" {gwh_fr(e.consommation_industrie_gwh)} ({e.nb_sites_industrie} site(s))"
    )
    if e.consommation_industrie_gwh > 0:
        phrase += (
            f" — rang {e.rang_industrie_departement} sur {e.nb_communes_departement} communes"
            " du département"
        )
    if e.libelle_naf2_principal:
        phrase += (
            f" ; premier secteur : {e.libelle_naf2_principal}"
            f" ({gwh_fr(e.consommation_naf2_principal_gwh or 0)})"
        )
    return phrase


def ligne_courbe(b: BilanCourbe) -> str:
    phrase = (
        f"du {b.debut:%d/%m/%Y} au {b.fin:%d/%m/%Y}, {nombre_fr(b.conso_annuelle_mwh, 1)} MWh"
        f" par an, pointe de {nombre_fr(b.puissance_max_kw)} kW,"
        f" {nombre_fr(b.part_hc * 100)} % en heures creuses (22 h – 6 h)"
    )
    if b.cout_htva_eur_an is not None:
        cout = euros_arrondis(b.cout_htva_eur_an)
        phrase += f" ; environ {cout} HTVA par an au tarif HP/HC actuel"
    else:
        # Au-delà de 36 kVA, aucun prix horaire public : l'énergie reste au prix de la tranche
        phrase += (
            " ; énergie au prix moyen de la tranche (aucun prix horaire public au-delà de"
            " 36 kVA), acheminement chiffré sur cette courbe"
        )
    if b.intensite_courbe_g_kwh is not None and b.intensite_reseau_g_kwh:
        ecart = b.intensite_courbe_g_kwh / b.intensite_reseau_g_kwh - 1
        sens = "de plus" if ecart >= 0 else "de moins"
        phrase += (
            f" ; cette consommation émet {nombre_fr(abs(ecart) * 100)} % {sens} que le réseau aux"
            f" mêmes heures ({b.source_carbone})"
        )
    return phrase


def ligne_acheminement(a: Acheminement) -> str:
    source = {
        PROFIL_COURBE: "votre courbe de charge",
        PROFIL_ACTIVITE: "journée type mesurée par Enedis pour l'industrie",
    }.get(a.profil, "puissance constante")
    phrase = (
        f"environ {euros_arrondis(a.total_eur)} HTVA par an, soit"
        f" {nombre_fr(a.prix_eur_mwh, 1)} €/MWh, déjà compris dans le prix moyen (TURPE 7"
        f" {DOMAINES_TURPE[a.domaine_turpe]}, {a.utilisation} utilisation, la moins chère ici ;"
        f" {nombre_fr(a.puissance_kva)} kVA souscrits, {source})"
    )
    if a.a_reverifier():
        phrase += (
            ". Grille TURPE peut-être périmée (nouvelle chaque 1er août) : mettre à jour les"
            " seeds turpe_soutirage et turpe_gestion_comptage"
        )
    return phrase


def _palier(seuil: Seuil, a: Acheminement | None) -> str:
    phrase = f"{seuil.domaine_tension}, {seuil.gestionnaire}"
    if a is not None:
        phrase += f", acheminement {euros_arrondis(a.total_eur)} par an"
    return phrase


def lignes_montee(d: Diagnostic) -> list[str]:
    if not d.montee:
        return []
    lignes = [
        f"{p.annee} : {nombre_court(p.seuil.puissance_mw)} MW → {_palier(p.seuil, p.acheminement)}"
        for p in d.montee
    ]
    note = (
        "Le gestionnaire juge ce calendrier, et non le seul pic : le déclarer avec la demande. Le"
        " raccordement se dimensionne en général sur la puissance finale : un palier sous un seuil"
        " ne garantit ni ce gestionnaire ni ce tarif les premières années."
    )
    if any(p.acheminement for p in d.montee):
        note += " Acheminement à facteur de charge constant (consommation suivant la puissance)."
    return [*lignes, note]


def lignes_franchissements(d: Diagnostic) -> list[str]:
    lignes = []
    for f in d.franchissements:
        mw = nombre_court(f.apres.puissance_mw)
        lignes.append(
            f"Seuil indicatif de {mw} MW — en dessous : {_palier(f.avant, f.acheminement_avant)} ;"
            f" à partir de {mw} MW : {_palier(f.apres, f.acheminement_apres)}"
        )
    if lignes and any(f.acheminement_apres for f in d.franchissements):
        lignes.append(
            "Acheminement calculé à la puissance du seuil, au même facteur de charge que le projet."
        )
    return lignes


_CLASSES_LIBELLES = {
    "pointe": "pointe",
    "hph": "pleines d'hiver",
    "hch": "creuses d'hiver",
    "hpb": "pleines d'été",
    "hcb": "creuses d'été",
}


# Offres qui échangent un raccordement plus rapide contre des limitations de puissance. Aucun
# gain de délai ni volume de coupure n'est publié : ils sont fixés au cas par cas
def ligne_flexible(d: Diagnostic) -> str | None:
    if d.seuil is None or d.seuil.domaine_turpe not in DOMAINES_PAR_CLASSE:
        return None
    if d.est_zni:
        offre = (
            "EDF SEI devra proposer des offres de raccordement flexibles en HTA et en HTB à partir"
            " du 1er janvier 2028 (CRE, délibération 2026-16)"
        )
    elif d.seuil.domaine_turpe == "htb1":
        offre = (
            "à demander à RTE : une offre de raccordement optimisée, plus rapide ou moins chère"
            " (CRE, délibération 2026-32)"
        )
    else:
        offre = (
            "Enedis doit proposer une offre de raccordement alternative à modulation de puissance à"
            " tout utilisateur HTA qui la demande, au plus tard le 1er août 2027 (CRE, délibération"
            " 2025-78) ; chez une entreprise locale de distribution, à lui demander"
        )
    return (
        f"{offre}. En échange, le soutirage peut être limité selon des conditions écrites au"
        " contrat : le délai gagné et les limitations ne sont connus qu'à l'étude."
    )


def ligne_souscription(d: Diagnostic) -> str | None:
    if d.courbe is None or d.seuil is None or d.seuil.domaine_turpe not in DOMAINES_PAR_CLASSE:
        return None
    if (s := d.souscription) is None:
        return (
            "non disponible : il faut au moins un an de courbe de charge, au pas d'une heure ou"
            " moins"
        )
    puissances = ", ".join(
        f"{_CLASSES_LIBELLES[c]} {nombre_fr(kw)} kW" for c, kw in s.puissances_kw.items()
    )
    return (
        f"{puissances} ({s.utilisation} utilisation) : {euros_arrondis(s.total_eur)} HTVA par an"
        f" d'acheminement, dont {euros_arrondis(s.depassements_eur)} de dépassements, soit"
        f" {euros_arrondis(s.economie_eur)} de moins qu'avec {nombre_fr(s.puissance_unique_kw)} kW"
        " partout. Calculé sur la courbe passée : un profil qui change déplace l'optimum"
    )


def _stockage(ecretage: list[Ecretage]) -> str:
    morceaux = []
    for e in ecretage:
        debut = f"de {nombre_fr(e.reduction * 100)} % (à {nombre_fr(e.pointe_visee_kw)} kW),"
        if e.capacite_kwh is None:
            morceaux.append(f"{debut} impossible : la pointe dure trop longtemps")
        else:
            morceaux.append(
                f"{debut} au moins {nombre_fr(e.capacite_kwh)} kWh utiles et"
                f" {nombre_fr(e.puissance_batterie_kw)} kW de batterie"
            )
    return " ; ".join(morceaux)


def lignes_ecretage(d: Diagnostic) -> list[str]:
    if not d.ecretage:
        return []
    lignes = [f"Réduire la pointe {_stockage(d.ecretage)} (pertes non comptées)."]
    if (s := d.solaire_courbe) is not None:
        lignes.append(
            f"Avec {nombre_fr(s.puissance_kwc)} kWc de solaire ({nombre_fr(s.production_mwh)} MWh"
            f" par an), la pointe passe de {nombre_fr(s.pointe_kw)} à"
            f" {nombre_fr(s.pointe_nette_kw)} kW ; réduire cette pointe nette"
            f" {_stockage(s.ecretage)}."
        )
    elif d.solaire_courbe_erreur is not None:
        lignes.append(f"Solaire non évalué : {d.solaire_courbe_erreur}")
    return lignes


def ligne_activite(code: str, *, courbe_fournie: bool = False) -> str:
    a = ACTIVITES[code]
    # La courbe du site prime sur le profil de l'activité, comme dans l'acheminement
    if courbe_fournie:
        charge = "votre courbe de charge"
    elif a.profil_charge:
        charge = "journée type mesurée par Enedis (points de plus de 250 kVA)"
    else:
        charge = "puissance constante, faute de courbe publiée"
    return f"{a.libelle}, profil de charge : {charge}. Régime d'accise : {a.accise}."


def ligne_accise(d: Diagnostic) -> str | None:
    if d.accise is None or d.prix is None or d.prix.conso_mwh is None:
        return None
    normal = nombre_fr(d.accise.tarif_eur_mwh, 2)
    if (r := d.accise_reduite) is None:
        va = d.part_valeur_ajoutee
        if d.activite == "data-center" and va is not None:
            return (
                f"électro-intensité de {pourcentage(va.electro_intensite)}, sous les 2,25 %"
                " exigés des centres de stockage de données : tarif normal de"
                f" {normal} €/MWh"
            )
        if d.activite == "data-center":
            return (
                "consommation sous 1 GWh par an : tarif normal de"
                f" {normal} €/MWh, le tarif réduit ne vise que la fraction au-delà"
            )
        return None
    tarif = nombre_fr(r.tarif_eur_mwh, 2 if r.tarif_eur_mwh % 1 else 0)
    assiette = (
        f" sur {nombre_fr(r.mwh_reduits)} MWh (au-delà du premier GWh)"
        if r.categorie == "centre_stockage_donnees"
        else ""
    )
    condition = (
        "si les huit conditions de L312-70 sont remplies"
        if r.categorie == "centre_stockage_donnees"
        else "si l'activité principale relève de l'industrie, de l'énergie ou de l'eau"
        " (sections B à E de la NACE)"
    )
    return (
        f"environ {euros_arrondis(r.accise_reduite_eur)} par an au tarif réduit de"
        f" {tarif} €/MWh ({LIBELLES_ACCISE[r.categorie]}){assiette}, au lieu de"
        f" {euros_arrondis(r.accise_normale_eur)} au tarif normal de {normal} €/MWh, soit"
        f" {euros_arrondis(r.economie_eur)} de moins, {condition}, sur attestation au fournisseur"
    )


def ligne_proposes(d: Diagnostic) -> str | None:
    valeurs = {
        "puissance_mw": ("puissance", d.seuil and d.seuil.puissance_mw, "MW"),
        "conso_mwh": ("consommation", d.conso_mwh, "MWh/an"),
        "surface_m2": ("surface", d.surface_m2, "m²"),
    }
    morceaux = [
        f"{nom} {nombre_fr(valeur, 2 if valeur < 1 else 0)} {unite}"
        for champ, (nom, valeur, unite) in valeurs.items()
        if champ in d.proposes and valeur
    ]
    if not morceaux:
        return None
    return (
        f"Proposé d'après l'activité, non saisi : {', '.join(morceaux)}."
        " Ordre de grandeur, à remplacer par les chiffres du projet."
    )


def ligne_locaux(p: PrixLocaux, surface_m2: float | None, commune: str) -> str:
    lieu = commune if p.niveau == "commune" else "le département (peu de ventes dans la commune)"
    ligne = (
        f"{nombre_fr(p.prix_m2_median)} €/m² à la vente"
        f"{' à ' if p.niveau == 'commune' else ' dans '}{lieu}"
        f" (médiane de {nombre_fr(p.nb_ventes)} ventes, quartiles {nombre_fr(p.prix_m2_q1)} à"
        f" {nombre_fr(p.prix_m2_q3)} ; dernière vente en {p.derniere_vente:%m/%Y} ; DVF),"
        f" {p.avis} face à la médiane nationale de {nombre_fr(p.prix_m2_france)} €/m²"
    )
    if surface_m2 and (e := p.estimation):
        ligne += (
            f". Pour {nombre_fr(surface_m2)} m² à cette adresse : environ"
            f" {nombre_fr(round(e.prix_m2, -1))} €/m² d'après les ventes voisines, soit"
            f" {euros_arrondis(e.prix_m2 * surface_m2)} à l'achat (une vente sur deux entre"
            f" {euros_arrondis(e.prix_m2_bas * surface_m2)} et"
            f" {euros_arrondis(e.prix_m2_haut * surface_m2)})"
        )
    elif surface_m2:
        bas, haut = p.prix_m2_q1 * surface_m2, p.prix_m2_q3 * surface_m2
        ligne += (
            f". Pour {nombre_fr(surface_m2)} m² : environ"
            f" {euros_arrondis(p.prix_m2_median * surface_m2)} à l'achat"
            f" (de {euros_arrondis(bas)} à {euros_arrondis(haut)})"
        )
    return ligne


def ligne_continuite(c: Continuite) -> str:
    def pct(valeur: float) -> str:
        return f"{nombre_fr(valeur, 1)} %"

    ligne = (
        f"Qualité de fourniture (Enedis, {c.derniere_annee}) : {pct(c.part_mal_alimentes_pct)}"
        " des clients du département au-delà des seuils de coupure"
    )
    if c.mediane_nationale_pct is not None:
        ligne += f" (médiane des départements : {pct(c.mediane_nationale_pct)})"
    ligne += (
        ", au-dessus du seuil réglementaire de 3 %"
        if c.depasse_seuil
        else ", sous le seuil réglementaire de 3 %"
    )
    if c.moyenne_5_ans_pct is not None:
        ligne += f" ; {pct(c.moyenne_5_ans_pct)} en moyenne sur cinq ans"
        if c.annees_au_dela_seuil_5_ans:
            ligne += f", seuil dépassé {c.annees_au_dela_seuil_5_ans} année(s) sur cinq"
    return ligne + "."


def part_va(va: PartValeurAjoutee) -> str:
    tarif = nombre_fr(va.accise.tarif_eur_mwh, 2)
    phrase = (
        f"facture {pourcentage(va.part_facture)} ; électro-intensité"
        f" {pourcentage(va.electro_intensite)} (accise au tarif normal de {tarif} €/MWh"
        f" depuis le {va.accise.date_debut:%d/%m/%Y}, rapportée à la valeur ajoutée)"
    )
    if va.palier is None:
        phrase += ", sous le palier de 0,5 % : pas de taux réduit d'accise à ce titre"
    else:
        palier = nombre_fr(va.palier * 100, 3).rstrip("0")
        categorie = CATEGORIES_PALIER[va.palier]
        reduit = va.accise.reduits.get(categorie)
        montant = "" if reduit is None else f", {nombre_fr(reduit, 2)} €/MWh au lieu de {tarif}"
        phrase += (
            f", au-dessus du palier de {palier} % : taux réduit d'accise possible"
            f" ({LIBELLES_ACCISE[categorie]}{montant}) si l'activité principale relève de"
            " l'industrie, de l'énergie ou de l'eau (sections B à E de la NACE)"
        )
    if va.accise.a_reverifier():
        phrase += (
            ". Barème d'accise peut-être périmé (indexé chaque 1er février) : mettre à jour le"
            " seed accise_electricite"
        )
    return phrase


def part_ca(part: PartChiffreAffaires) -> str:
    phrase = (
        f"{pourcentage(part.part)} ({euros_arrondis(part.facture_eur)} sur"
        f" {euros_arrondis(part.chiffre_affaires_eur)})"
    )
    if part.part_bas is not None and part.part_haut is not None:
        phrase += (
            f", de {pourcentage(part.part_bas)} à {pourcentage(part.part_haut)}"
            " avec les scénarios à 3 ans"
        )
    # Une facture au-delà du chiffre d'affaires trahit presque toujours une erreur d'unité
    if part.part > 1:
        phrase += (
            ". Facture supérieure au chiffre d'affaires : le saisir en euros,"
            " et la consommation en MWh"
        )
    return phrase


def prix_court(d: Diagnostic) -> str:
    p = d.prix
    if p is None and d.conso_mwh is not None:
        return f"non publié par Eurostat pour {nombre_court(d.conso_mwh)} MWh/an"
    if p is None:
        return "non disponible (lancer la commande prix, puis dbt build)"
    debut = libelle_semestre(p.dernier_semestre, precedent=True)
    periode = f"{debut} – {libelle_semestre(p.dernier_semestre)}"
    prix = f"{nombre_fr(p.prix_reference_eur_kwh, 4)} €/kWh HTVA"
    if p.conso_mwh is None:
        return (
            f"{prix} pour une petite entreprise (tranche {p.code_tranche}, {p.libelle_tranche} ;"
            f" Eurostat, {periode}). Préciser la consommation pour la tranche et la facture de"
            " l'entreprise"
        )
    return (
        f"{prix}, soit environ {euros_arrondis(p.facture_eur(p.prix_reference_eur_kwh))} par an"
        f" pour {nombre_court(p.conso_mwh)} MWh (tranche {p.code_tranche} ; Eurostat, {periode})"
    )


# Au-dessus, le barème ne s'applique que si seul du réseau HTA est créé (Enedis V8, § 7)
PUISSANCE_BAREME_SIMPLE_MW = 0.5

SANS_ENEDIS = (
    "aucune entreprise raccordée à Enedis dans la commune : une entreprise locale de distribution"
    " la dessert sans doute, avec son propre barème"
)


def _montants_extension(d: Diagnostic) -> str:
    connus = [cout for _, cout in d.couts_extension if cout is not None]
    if len(connus) < len(d.couts_extension):
        return f"{euros_arrondis(connus[0])} HT, ou sur devis dans une grande agglomération"
    return f"{euros_arrondis(connus[0])} à {euros_arrondis(connus[-1])} HT"


def _distance_reseau(d: Diagnostic) -> str:
    assert d.reseau_hta is not None and d.reseau_hta.distance_m is not None
    genre = "aérienne" if d.reseau_hta.est_aerien else "souterraine"
    return f"ligne HTA {genre} d'Enedis à {nombre_fr(max(round(d.reseau_hta.distance_m), 1))} m"


# La ligne la plus proche n'a pas toujours la capacité : le montant ne doit pas rassurer à tort
def _depart_poste_source(d: Diagnostic) -> str:
    if d.seuil is None or d.seuil.puissance_mw <= PUISSANCE_BAREME_SIMPLE_MW:
        return ""
    bareme, _ = d.couts_extension[0]
    au_km = (bareme.metre_au_dela_eur or 0) * 1000 * (1 - bareme.refaction)
    return (
        f" ; si elle doit partir du poste source, environ {euros_arrondis(au_km)} par kilomètre"
        " hors grande agglomération"
    )


# Une phrase pour le critère, que reprennent l'application et le PDF
def extension_courte(d: Diagnostic) -> str:
    if d.quote_part is not None:
        quote = cout_raccordement_court(d)
        return f" {quote[:1].upper()}{quote[1:]}, ouvrages propres en plus."
    if d.reseau_hta is None or not d.bareme_hta:
        return ""
    if not d.couts_extension:
        return f" {SANS_ENEDIS[:1].upper()}{SANS_ENEDIS[1:]}."
    ligne = _distance_reseau(d)
    return (
        f" {ligne[:1].upper()}{ligne[1:]} à vol d'oiseau : au moins {_montants_extension(d)} pour"
        f" la rejoindre{_depart_poste_source(d)}."
    )


# `None` quand le projet n'est ni en HTA ni en HTB
def ligne_cout_raccordement(d: Diagnostic) -> str | None:
    if d.seuil is None or d.seuil.domaine_turpe not in DOMAINES_PAR_CLASSE:
        return None
    if d.est_zni:
        return f"non chiffré, seule l'étude du gestionnaire ({d.seuil.gestionnaire}) le donne"
    if d.seuil.domaine_turpe == "htb1":
        q = d.quote_part
        if q is None:
            return "non chiffré : RTE ne publie pas de barème, seule son étude le donne"
        if q.htb1_eur_mw:
            montant = (
                f"{nombre_fr(q.htb1_eur_mw)} €/MW en 63 ou 90 kV, soit environ"
                f" {euros_arrondis(q.htb1_eur_mw * d.seuil.puissance_mw)} ici"
            )
        else:
            montant = "nulle en 63 ou 90 kV"
        return (
            f"quote-part des ouvrages mutualisés de RTE dans la zone {q.zone}"
            f" ({distance_fr(q.distance_km)}) : {montant} ; {nombre_fr(q.htb2_eur_mw)} €/MW en"
            " 225 kV ou plus. Réfaction de 30 % déduite. Due seulement si le raccordement passe par"
            f" un poste de la zone ({q.postes}). Les ouvrages propres au projet s'y ajoutent"
            f" ({q.source})"
        )
    if d.reseau_hta is None:
        cause = d.reseau_hta_erreur or "réseau d'Enedis non consulté"
        return f"non chiffré ({cause}), seule l'étude du gestionnaire le donne"
    if not d.couts_extension:
        return f"non chiffré, {SANS_ENEDIS}"
    bareme, _ = d.couts_extension[0]
    return (
        f"au moins {_montants_extension(d)} pour rejoindre la {_distance_reseau(d)} à vol d'oiseau"
        f"{_depart_poste_source(d)}. Réfaction de {nombre_fr(bareme.refaction * 100)} % déduite."
        " Le poste de livraison, les renforcements et le poste source s'y ajoutent, sur devis"
        f" ({bareme.source})"
    )


def cout_raccordement_court(d: Diagnostic) -> str:
    if d.couts_extension:
        return f"{_distance_reseau(d)} ; au moins {_montants_extension(d)}{_depart_poste_source(d)}"
    if (q := d.quote_part) is not None and d.seuil is not None:
        return (
            f"quote-part {q.zone} : environ {euros_arrondis(q.htb1_eur_mw * d.seuil.puissance_mw)}"
            " en 63 ou 90 kV, si un poste de la zone le raccorde"
        )
    return (ligne_cout_raccordement(d) or "préciser la puissance").split(", seule")[0]


def duree_delai(delai: Delai) -> str:
    bas, haut = nombre_fr(delai.mois_min), nombre_fr(delai.mois_max)
    return f"environ {bas} mois" if bas == haut else f"{bas} à {haut} mois"


# En dessous, la limite dépasse 20 km de réseau : elle n'écarte presque aucune adresse
PUISSANCE_DISTANCE_MIN_MW = 5


# Puissance limite d'un consommateur en HTA : la plus petite valeur entre 40 MW et 100/d, où d est
# la distance en km au poste source, comptée le long du réseau (arrêté du 9 juin 2020)
def ligne_distance_poste_source(d: Diagnostic) -> str | None:
    if d.seuil is None or d.est_zni or d.seuil.domaine_turpe != "hta":
        return None
    if d.seuil.puissance_mw < PUISSANCE_DISTANCE_MIN_MW:
        return None
    return (
        f"{nombre_court(d.seuil.puissance_mw)} MW se raccordent en HTA jusqu'à"
        f" {nombre_court(round(100 / d.seuil.puissance_mw, 1))} km de réseau du poste source"
        " le plus proche ; au-delà, la tension de référence est la HTB et un raccordement en HTA"
        " perd la réfaction. Distance à demander au gestionnaire (barème d'Enedis, version 7.2,"
        " p. 23 et 61)"
    )


# Volume national : il situe la demande adressée à RTE, sans rien dire du poste voisin
def ligne_file_attente(d: Diagnostic) -> str | None:
    if d.seuil is None or d.est_zni or "RTE" not in d.seuil.gestionnaire:
        return None
    return (
        "en France, environ 37 GW de projets industriels et numériques ont un contrat d'accès au"
        " réseau de transport fin août 2026, et 29 GW de plus sont en cours d'instruction (RTE,"
        " Futurs énergétiques, point d'étape de décembre 2026, p. 9)"
    )


def lignes_delais(d: Diagnostic) -> list[str]:
    lignes = []
    if d.seuil is not None and d.seuil.est_zni:
        lignes.append(f"Délai de raccordement par {d.seuil.gestionnaire} : non disponible")
    for delai in d.delais:
        lignes.append(f"{delai.libelle} : {duree_delai(delai)} ({delai.detail})")
    return lignes


def lignes_cout_retard(d: Diagnostic) -> list[str]:
    if d.marge_mensuelle_eur is None:
        return []
    return [
        f"Coût du retard : {euros_arrondis(d.marge_mensuelle_eur)} de marge non réalisée par mois"
        " (marge déclarée)",
        *(
            f"Coût du retard, {c.libelle[:1].lower()}{c.libelle[1:]} : environ"
            f" {euros_arrondis(c.cout_eur)} pour {nombre_court(round(c.mois, 1))} mois ({c.ecart})"
            for c in d.couts_retard
        ),
    ]


# Jamais de total : un coût annuel et un achat ne s'additionnent pas, et des postes manquent
def ligne_cout_site(postes: list[PosteCout]) -> str:
    chiffres = [
        f"{p.libelle}, environ {euros_arrondis(p.montant_eur)}"
        f" {'par an' if p.est_annuel else 'une fois'} ({p.detail})"
        for p in postes
        if p.montant_eur is not None
    ]
    manquants = [f"{p.libelle} ({p.detail})" for p in postes if p.montant_eur is None]
    return (
        f"{' ; '.join(chiffres) or 'aucun poste chiffré'}. Non chiffrés, donc pas de total :"
        f" {', '.join(manquants)}"
    )


# Pièces exigées par la procédure de RTE (CRE, délibération 2026-32 du 4 février 2026, § 2)
def _pieces_rte(puissance_mw: float) -> list[str]:
    forfait = euros_arrondis(puissance_mw * 1000)
    return [
        "Dossier de raccordement RTE, pièces à rassembler (CRE, délibération 2026-32) :",
        "  - à la demande de proposition technique et financière : 42 000 € HT (déduits du premier"
        " acompte) et un calendrier prévisionnel (décision d'investissement, début et fin des"
        " travaux, mise en service, dépôt et obtention de l'autorisation environnementale et du"
        " permis de construire quand ils sont obligatoires) ;",
        "  - pour entrer dans la file d'attente : justificatif d'avancement du projet (à défaut"
        f" 1 000 €/MW, soit {forfait} ici), justificatif de maîtrise foncière de la parcelle du"
        " point de raccordement, premier acompte ;",
        "  - pour y rester : ces deux justificatifs chaque année (le versement de remplacement,"
        " deux fois au plus) ; un calendrier non tenu peut allonger le délai.",
    ]


# Au-delà de 5 MW demandés, le distributeur doit consulter RTE avant de faire son offre (procédure
# approuvée par la CRE, délibération 2026-173, § 6.1)
SEUIL_ETUDE_INSERTION_MW = 5


# Procédure Enedis-NMO-RAC_005E (v2, 3 septembre 2026, § 7.1 et 7.2) et formulaire HTA
# Enedis-MOP-RAC_023E (v1, 3 juillet 2025, rubrique F)
def _pieces_enedis(puissance_mw: float) -> list[str]:
    if puissance_mw > SEUIL_ETUDE_INSERTION_MW:
        etude = "au-delà de 5 MW, Enedis doit d'abord consulter RTE (étude d'insertion)"
    else:
        etude = (
            "Enedis doit d'abord consulter RTE (étude d'insertion) si les demandes cumulées au"
            " poste source dépassent 5 MW ou 10 % de sa puissance de raccordement"
        )
    return [
        "Dossier de raccordement Enedis en HTA, pièces à rassembler (procédure"
        " Enedis-NMO-RAC_005E, formulaire Enedis-MOP-RAC_023E) :",
        "  - à la demande, sur le portail Enedis : formulaire signé (puissance, calendrier, paliers"
        " de puissance, fiches techniques des équipements perturbateurs), plan de situation, plan"
        " de masse avec le poste de livraison et le comptage, plan cadastral, photographie du"
        " site ;",
        "  - selon le cas : copie de l'autorisation d'urbanisme si le projet y est soumis, mandat"
        " si un tiers dépose la demande, accord du propriétaire si le terrain n'est pas à vous ;",
        "  - pour entrer dans la file d'attente : un dossier complet, dont la date fixe le rang."
        " Sans l'autorisation d'urbanisme, une demande anticipée (payante) donne une première"
        " proposition, valable trois mois ;",
        f"  - l'offre : trois mois au plus après la qualification de la demande ; {etude}."
        " Acompte à l'acceptation : 5 % de la contribution si l'offre est estimative, 30 % si elle"
        " est définitive ;",
        "  - pour rester dans la file : une autorisation d'urbanisme toujours valide et pas plus de"
        " douze mois de report de la mise à disposition du raccordement.",
    ]


# Une liste à rassembler, jamais une note du projet. En zone grise (20 à 40 MW), le gestionnaire
# n'est connu qu'à l'étude : les deux listes sont données
def lignes_pieces_dossier(d: Diagnostic) -> list[str]:
    if d.seuil is None or d.seuil.domaine_turpe not in DOMAINES_PAR_CLASSE:
        return []
    if d.est_zni:
        return [
            f"Dossier de raccordement {d.seuil.gestionnaire} : liste des pièces non disponible"
            " ici, à demander au gestionnaire ; les procédures d'Enedis et de RTE ne s'y"
            " appliquent pas."
        ]
    lignes = []
    if "Enedis" in d.seuil.gestionnaire:
        lignes += _pieces_enedis(d.seuil.puissance_mw)
    if "RTE" in d.seuil.gestionnaire:
        lignes += _pieces_rte(d.seuil.puissance_mw)
    return lignes


def heures_carbone(c: Carbone) -> str | None:
    if not c.profil_horaire:
        return None
    bas = min(c.profil_horaire, key=lambda heure: heure[1])
    haut = max(c.profil_horaire, key=lambda heure: heure[1])
    return (
        f"le moins carboné vers {bas[0]} h ({nombre_fr(bas[1])} gCO₂e/kWh), le plus vers"
        f" {haut[0]} h ({nombre_fr(haut[1])}), heure locale ; profil EDF SEI {c.annee_profil}"
    )


def calendrier_zone(z: ZoneRte) -> str:
    if z.priorite == "P1":
        return (
            f"capacité supplémentaire annoncée à partir de {z.annee_capacite}, travaux lancés"
            " dès l'obtention des autorisations"
        )
    return (
        f"capacité supplémentaire possible à partir de {z.annee_capacite}, si les projets"
        " industriels de la zone se concrétisent"
    )
