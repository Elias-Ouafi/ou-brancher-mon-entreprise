"""Lecture du warehouse pour une adresse : assemble un `Diagnostic` à partir des requêtes."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb

from ingestion.config import Settings, get_settings
from ingestion.courbe import Courbe, bilan_courbe
from ingestion.diagnostic.chargements import lire_chargements
from ingestion.diagnostic.formats import nombre_fr
from ingestion.diagnostic.modeles import (
    ACTIVITES,
    DOMAINES_TURPE,
    PROFIL_DEFAUT,
    TRANCHE_DEFAUT,
    Accise,
    BaremeHta,
    Carbone,
    CommunesComparables,
    Continuite,
    ContrainteOuvrage,
    CoutProfil,
    Delai,
    Diagnostic,
    DiagnosticIndisponibleError,
    DonneesAbsentesError,
    EntreprisesAdresse,
    EntreprisesCommune,
    Franchissement,
    Friche,
    Palier,
    PermisActivite,
    PlanPrevention,
    PrixEntreprise,
    PrixLocaux,
    ProfilCommune,
    QuotePart,
    Recharge,
    ReseauChaleur,
    SecteurTissu,
    Seuil,
    SiteCleEnMain,
    Survie,
    Tissu,
    TissuEconomique,
    Trafic,
    ZoneRepartition,
    ZoneRte,
    code_departement,
)
from ingestion.diagnostic.requetes import (
    ACCISE_REDUITS_SQL,
    ACCISE_SQL,
    BAREME_HTA_SQL,
    BORNES_SQL,
    CARBONE_HORAIRE_SQL,
    CARBONE_SQL,
    COMPARABLES_SQL,
    CONTINUITE_SQL,
    CONTRAINTES_SQL,
    COUT_SQL,
    DELAIS_SQL,
    DIAGNOSTIC_SQL,
    DISTANCE_ZONE_UTILE_KM,
    ENTREPRISES_ADRESSE_SQL,
    ENTREPRISES_COMMUNE_SQL,
    FRICHES_SQL,
    LOCAUX_SQL,
    NB_CONTRAINTES_AFFICHEES,
    NB_FRICHES_AFFICHEES,
    PERMIS_SQL,
    PLANS_SQL,
    POLES_PROCHES_SQL,
    PRIX_DEFAUT_SQL,
    PRIX_SQL,
    PROFIL_CHARGE_SQL,
    QUOTE_PART_SQL,
    RAYON_TRAFIC_KM,
    RECRUTEMENTS_SQL,
    RESEAUX_CHALEUR_SQL,
    SEUIL_SQL,
    SEUILS_HAUTS_SQL,
    SITE_SQL,
    SURVIE_SQL,
    TISSU_SQL,
    TRAFIC_SQL,
    ZONES_SQL,
    ZRE_SQL,
)
from ingestion.ecretage import ecreter_courbe
from ingestion.extract_sismique import contient
from ingestion.geocode import Territoire, adresse_normalisee, code_commune_parent
from ingestion.main_oeuvre import (
    Recrutements,
)
from ingestion.prix_locaux import estimer
from ingestion.turpe import DOMAINES_PAR_CLASSE, Acheminement, lire_acheminement, lire_souscription
from ingestion.zones_activite import _distance_segment, _plan


def _trafic_proche(
    connection: duckdb.DuckDBPyConnection, *, latitude: float, longitude: float
) -> Trafic | None:
    position = {"latitude": latitude, "longitude": longitude}
    proche = None
    for route, annee, vehicules, poids_lourds, lat_d, lon_d, lat_f, lon_f in connection.execute(
        TRAFIC_SQL, position
    ).fetchall():
        distance = _distance_segment(
            _plan(lon_d, lat_d, longitude, latitude), _plan(lon_f, lat_f, longitude, latitude)
        )
        if distance <= RAYON_TRAFIC_KM and (proche is None or distance < proche.distance_km):
            proche = Trafic(route, annee, vehicules, poids_lourds, distance)
    return proche


def lire_diagnostic(
    territoire: Territoire,
    *,
    puissance_mw: float | None = None,
    conso_mwh: float | None = None,
    ca_eur: float | None = None,
    va_eur: float | None = None,
    surface_m2: float | None = None,
    postes: int | None = None,
    marge_mensuelle_eur: float | None = None,
    activite: str | None = None,
    courbe: Courbe | None = None,
    montee: list[tuple[int, float]] | None = None,
    settings: Settings | None = None,
    database: Path | None = None,
) -> Diagnostic:
    path = database or (settings or get_settings()).duckdb_path
    # La courbe réelle donne la consommation et la pointe quand elles ne sont pas déclarées
    if courbe is not None:
        conso_mwh = round(courbe.conso_annuelle_mwh, 1) if conso_mwh is None else conso_mwh
        if puissance_mw is None and not montee:
            puissance_mw = courbe.puissance_max_kw / 1000
    # Le réseau doit tenir le pic : c'est lui que juge le verdict
    if montee:
        puissance_mw = max(p for _, p in montee)
    if not Path(path).exists():
        raise DonneesAbsentesError(f"warehouse introuvable : {path}")

    commune = code_commune_parent(territoire.code_insee_commune)
    departement = code_departement(commune)
    try:
        with duckdb.connect(str(path), read_only=True) as connection:
            ligne = _une_ligne(
                connection, DIAGNOSTIC_SQL, {"commune": commune, "departement": departement}
            )
            seuil = (
                _seuil(connection, puissance_mw, departement) if puissance_mw is not None else None
            )
            delais = _delais(connection, seuil)
            profil_charge = ACTIVITES[activite].profil_charge if activite else None
            journee_type = (
                {
                    (type_jour, heure): kw
                    for type_jour, heure, kw in connection.execute(
                        PROFIL_CHARGE_SQL, {"profil": profil_charge}
                    ).fetchall()
                }
                if profil_charge
                else None
            )

            def acheminer(palier: Seuil, conso: float | None) -> Acheminement | None:
                if palier.domaine_turpe not in DOMAINES_TURPE or not conso:
                    return None
                return lire_acheminement(
                    connection,
                    palier.domaine_turpe,
                    puissance_kva=palier.puissance_mw * 1000,
                    conso_mwh=conso,
                    points=None if courbe is None else courbe.points,
                    journee_type=journee_type,
                    code_region=territoire.code_insee_region,
                )

            # À facteur de charge constant : la consommation suit la puissance du palier
            def conso_a(mw: float) -> float | None:
                return conso_mwh * mw / puissance_mw if conso_mwh and puissance_mw else None

            acheminement = None if seuil is None else acheminer(seuil, conso_mwh)
            paliers = []
            for annee, mw in montee or []:
                palier = _seuil(connection, mw, departement)
                if palier is not None:
                    paliers.append(
                        Palier(annee, palier, conso_a(mw), acheminer(palier, conso_a(mw)))
                    )
            franchissements = []
            if seuil is not None and seuil.puissance_mw >= PUISSANCE_PROJET_MIN_MW:
                for (mw,) in connection.execute(SEUILS_HAUTS_SQL).fetchall():
                    avant = _seuil(connection, mw - 0.001, departement)
                    apres = _seuil(connection, mw, departement)
                    if avant is None or apres is None:
                        continue
                    avant = replace(avant, puissance_mw=mw)
                    franchissements.append(
                        Franchissement(
                            avant,
                            apres,
                            acheminer(avant, conso_a(mw)),
                            acheminer(apres, conso_a(mw)),
                        )
                    )
            souscription = (
                lire_souscription(
                    connection,
                    seuil.domaine_turpe,
                    courbe,
                    conso_mwh=conso_mwh,
                    code_region=territoire.code_insee_region,
                )
                if seuil is not None and courbe is not None and conso_mwh
                else None
            )
            prix = (
                _prix(connection, conso_mwh) if conso_mwh is not None else _prix_defaut(connection)
            )
            zone_rte, zone_rte_p3 = _zones_rte(connection, territoire)
            bareme_hta = (
                [BaremeHta(*x) for x in connection.execute(BAREME_HTA_SQL).fetchall()]
                if seuil is not None and seuil.domaine_turpe == "hta" and not seuil.est_zni
                else []
            )
            quote_part = (
                _quote_part(connection, territoire)
                if seuil is not None and seuil.domaine_turpe == "htb1" and not seuil.est_zni
                else None
            )
            site = _une_ligne(
                connection,
                SITE_SQL,
                {
                    "latitude": territoire.latitude,
                    "longitude": territoire.longitude,
                    "departement": departement,
                    "est_zni": bool(ligne and ligne["est_zni"]),
                },
            )
            contraintes = [
                ContrainteOuvrage(*ligne)
                for ligne in connection.execute(
                    CONTRAINTES_SQL,
                    {"departement": departement, "limite": NB_CONTRAINTES_AFFICHEES},
                ).fetchall()
            ]
            cout_ligne = _une_ligne(connection, COUT_SQL, {"profil": PROFIL_DEFAUT})
            carbone = (
                None
                if ligne is None
                else _une_ligne(connection, CARBONE_SQL, {"region": ligne["code_insee_region"]})
            )
            if carbone is not None:
                heures = connection.execute(
                    CARBONE_HORAIRE_SQL, {"region": ligne["code_insee_region"]}
                ).fetchall()
                carbone["profil_horaire"] = tuple((h, i) for _, h, i in heures)
                carbone["annee_profil"] = heures[0][0] if heures else None
            bilan = (
                None
                if courbe is None or ligne is None
                else bilan_courbe(
                    courbe,
                    connection,
                    profil_horaire=carbone["profil_horaire"] if carbone else (),
                    code_region=ligne["code_insee_region"],
                )
            )
            limites = dict(
                connection.execute(
                    "select indicateur, limite from gold.limites_methodologiques"
                ).fetchall()
            )
            chargements = lire_chargements(connection)
            accise = (
                None
                if va_eur is None and activite is None
                else _une_ligne(connection, ACCISE_SQL, {})
            )
            if accise is not None:
                accise["reduits"] = dict(connection.execute(ACCISE_REDUITS_SQL).fetchall())
            entreprises_commune = _une_ligne(
                connection, ENTREPRISES_COMMUNE_SQL, {"commune": commune}
            )
            # Seule une adresse au numéro près se compare à celles d'Enedis
            entreprises_adresse = (
                _une_ligne(
                    connection,
                    ENTREPRISES_ADRESSE_SQL,
                    {"commune": commune, "adresse": adresse_normalisee(territoire.voie)},
                )
                if territoire.voie and territoire.precision == "housenumber"
                else None
            )
            plans = (
                _plans(connection, {territoire.code_insee_commune, commune})
                if "gaspar_plans" in chargements
                else None
            )
            continuite = (
                _une_ligne(connection, CONTINUITE_SQL, {"departement": departement})
                if "enedis_continuite_alimentation" in chargements
                else None
            )
            prix_locaux = (
                _une_ligne(connection, LOCAUX_SQL, {"commune": commune, "departement": departement})
                if "ventes_locaux" in chargements
                else None
            )
            # Le centre d'une commune n'est pas une adresse : il faut au moins la voie
            if prix_locaux is not None and surface_m2 and territoire.est_precis:
                prix_locaux["estimation"] = estimer(
                    connection, territoire.latitude, territoire.longitude, surface_m2
                )
            recrutements = (
                _une_ligne(connection, RECRUTEMENTS_SQL, {"departement": departement})
                if "recrutements_bmo" in chargements
                else None
            )
            tissu = _tissu(connection, commune) if "tissu_economique" in chargements else None
            survie = (
                _une_ligne(connection, SURVIE_SQL, {"commune": commune, "activite": activite or ""})
                if "ouvertures_sirene_naf" in chargements
                else None
            )
            communes_comparables = (
                _communes_comparables(connection, commune, est_zni=bool(ligne and ligne["est_zni"]))
                if {"tissu_economique", "diplomes_commune", "ouvertures_sirene_naf"}
                <= chargements.keys()
                else None
            )
            poles_proches = connection.execute(
                POLES_PROCHES_SQL,
                {
                    "latitude": territoire.latitude,
                    "longitude": territoire.longitude,
                    "departement": departement,
                    "est_zni": bool(ligne and ligne["est_zni"]),
                },
            ).fetchall()
            position = {"latitude": territoire.latitude, "longitude": territoire.longitude}
            permis_activite = (
                _une_ligne(connection, PERMIS_SQL, {"commune": commune, **position})
                if "permis_activite" in chargements
                else None
            )
            recharge = (
                Recharge(*connection.execute(BORNES_SQL, position).fetchone())
                if "bornes_recharge" in chargements
                else None
            )
            trafic = (
                _trafic_proche(connection, **position) if "trafic_routier" in chargements else None
            )
            friches_proches = (
                [
                    Friche(*ligne)
                    for ligne in connection.execute(
                        FRICHES_SQL,
                        {"latitude": territoire.latitude, "longitude": territoire.longitude},
                    ).fetchall()
                ]
                if "friches" in chargements
                else None
            )
            reseaux_chaleur = (
                [
                    ReseauChaleur(*ligne)
                    for ligne in connection.execute(
                        RESEAUX_CHALEUR_SQL,
                        {"latitude": territoire.latitude, "longitude": territoire.longitude},
                    ).fetchall()
                ]
                if "reseaux_chaleur" in chargements
                else None
            )
            zones_repartition = (
                [
                    ZoneRepartition(nom, ressource)
                    for nom, ressource, geometrie in connection.execute(
                        ZRE_SQL,
                        {"latitude": territoire.latitude, "longitude": territoire.longitude},
                    ).fetchall()
                    if contient(json.loads(geometrie), territoire.longitude, territoire.latitude)
                ]
                if "zones_repartition_eaux" in chargements
                else None
            )
    # Table ou colonne absente : un warehouse antérieur au code
    except (duckdb.CatalogException, duckdb.BinderException) as error:
        raise DonneesAbsentesError(
            f"couche gold incomplete : {str(error).splitlines()[0]}"
        ) from error

    if ligne is None:
        raise DiagnosticIndisponibleError(
            f"departement {departement!r} absent de gold.fct_diagnostic_territoire"
        )
    return Diagnostic(
        territoire=territoire,
        code_insee_commune=commune,
        seuil=seuil,
        conso_mwh=conso_mwh,
        ca_eur=ca_eur,
        va_eur=va_eur,
        prix=prix,
        contraintes=contraintes,
        zone_rte=zone_rte,
        zone_rte_p3=zone_rte_p3,
        site_cle_en_main=None if site is None else SiteCleEnMain(**site),
        cout=None if cout_ligne is None else CoutProfil(**cout_ligne),
        carbone=None if carbone is None else Carbone(**carbone),
        limites=limites,
        chargements=chargements,
        courbe=bilan,
        plans_prevention=plans,
        accise=None if accise is None else Accise(**accise),
        entreprises_commune=None
        if entreprises_commune is None
        else EntreprisesCommune(**entreprises_commune),
        entreprises_adresse=None
        if entreprises_adresse is None
        else EntreprisesAdresse(**entreprises_adresse),
        acheminement=acheminement,
        delais=delais,
        bareme_hta=bareme_hta,
        quote_part=quote_part,
        montee=paliers,
        franchissements=franchissements,
        souscription=souscription,
        ecretage=[] if courbe is None else ecreter_courbe(courbe),
        continuite=None if continuite is None else Continuite(**continuite),
        prix_locaux=None if prix_locaux is None else PrixLocaux(**prix_locaux),
        surface_m2=surface_m2,
        postes=postes,
        marge_mensuelle_eur=marge_mensuelle_eur,
        activite=activite,
        poles_proches=poles_proches,
        permis_activite=None if permis_activite is None else PermisActivite(**permis_activite),
        recharge=recharge,
        trafic=trafic,
        nb_friches=None if friches_proches is None else len(friches_proches),
        friches=(friches_proches or [])[:NB_FRICHES_AFFICHEES],
        reseaux_chaleur=reseaux_chaleur,
        zones_repartition=zones_repartition,
        tissu=tissu,
        survie=None if survie is None else Survie(**survie),
        communes_comparables=communes_comparables,
        recrutements=None if recrutements is None else Recrutements(**recrutements),
        **ligne,
    )


def _plans(connection: duckdb.DuckDBPyConnection, codes: set[str]) -> list[PlanPrevention]:
    resultat = connection.execute(PLANS_SQL, {"codes": sorted(codes)})
    colonnes = [d[0] for d in resultat.description]
    plans: dict[str, PlanPrevention] = {}
    for row in resultat.fetchall():
        plan = PlanPrevention(**dict(zip(colonnes, row, strict=True)))
        plans.setdefault(plan.code_procedure, plan)
    return list(plans.values())


def _une_ligne(
    connection: duckdb.DuckDBPyConnection, sql: str, parametres: dict[str, Any]
) -> dict[str, Any] | None:
    result = connection.execute(sql, parametres)
    row = result.fetchone()
    if row is None:
        return None
    return dict(zip([d[0] for d in result.description], row, strict=True))


def _seuil(
    connection: duckdb.DuckDBPyConnection, puissance_mw: float, departement: str | None = None
) -> Seuil | None:
    if puissance_mw < 0:
        raise ValueError("la puissance du projet doit etre positive")
    ligne = _une_ligne(
        connection, SEUIL_SQL, {"puissance": puissance_mw, "departement": departement}
    )
    return None if ligne is None else Seuil(puissance_mw=puissance_mw, **ligne)


def _tissu(connection: duckdb.DuckDBPyConnection, commune: str) -> TissuEconomique | None:
    lignes = connection.execute(TISSU_SQL, {"commune": commune}).fetchall()

    def maille(nom: str) -> Tissu | None:
        siennes = [ligne[3:] for ligne in lignes if ligne[0] == nom]
        total = next((ligne for ligne in siennes if ligne[0] == "_T"), None)
        if total is None:
            return None
        secteurs = [SecteurTissu(*ligne[1:]) for ligne in siennes if ligne[0] != "_T"]
        return Tissu(total[3], total[4], secteurs)

    zone = maille("zone_emploi")
    if zone is None:
        return None
    _, libelle, millesime, *_ = lignes[0]
    return TissuEconomique(libelle, millesime, zone, maille("commune"))


def _communes_comparables(
    connection: duckdb.DuckDBPyConnection, commune: str, *, est_zni: bool
) -> CommunesComparables:
    resultat = connection.execute(COMPARABLES_SQL, {"commune": commune})
    colonnes = [d[0] for d in resultat.description]
    profils = [
        ProfilCommune(**dict(zip(colonnes, ligne, strict=True))) for ligne in resultat.fetchall()
    ]
    adresse, communes = (profils[0], profils[1:]) if profils else (None, [])
    if communes:
        motif = None
    elif est_zni:
        motif = "aucune donnée en base ne mesure l'accès d'un territoire insulaire"
    elif adresse is None:
        motif = "données incomplètes pour cette commune"
    elif adresse.nb_salaries < 100:
        motif = "moins de 100 salariés dans la commune, sa répartition par secteur ne dit rien"
    elif not adresse.secteurs:
        motif = "répartition par secteur sous secret statistique dans la commune"
    else:
        motif = "moins de cinq communes assez proches, dans des zones d'emploi différentes"
    return CommunesComparables(adresse, communes, motif)


def _delais(connection: duckdb.DuckDBPyConnection, seuil: Seuil | None) -> list[Delai]:
    if seuil is None or seuil.domaine_turpe not in DOMAINES_PAR_CLASSE:
        return []
    # Les délais publiés sont ceux d'Enedis et de RTE, absents des réseaux insulaires ; en zone
    # grise, l'un ou l'autre peut raccorder
    domaines = [
        domaine
        for domaine, gestionnaire in (("hta", "Enedis"), ("htb1", "RTE"))
        if gestionnaire in seuil.gestionnaire
    ]
    lignes = connection.execute(DELAIS_SQL, {"domaines": domaines}).fetchall()
    return [Delai(*ligne) for ligne in lignes]


def _prix(connection: duckdb.DuckDBPyConnection, conso_mwh: float) -> PrixEntreprise | None:
    if conso_mwh <= 0:
        raise ValueError("la consommation annuelle doit etre strictement positive")
    ligne = _une_ligne(connection, PRIX_SQL, {"conso": conso_mwh})
    return None if ligne is None else PrixEntreprise(conso_mwh=conso_mwh, **ligne)


def _prix_defaut(connection: duckdb.DuckDBPyConnection) -> PrixEntreprise | None:
    ligne = _une_ligne(connection, PRIX_DEFAUT_SQL, {"code": TRANCHE_DEFAUT})
    return None if ligne is None else PrixEntreprise(conso_mwh=None, **ligne)


# En dessous, les seuils de 20 et 40 MW ne concernent pas le projet
PUISSANCE_PROJET_MIN_MW = 1


# « 2027:5,2028:12 » : puissance en MW atteinte chaque année
def lire_montee(texte: str) -> list[tuple[int, float]]:
    paliers = []
    for morceau in texte.replace(" ", "").split(";" if ";" in texte else ","):
        try:
            annee, mw = morceau.split(":")
            paliers.append((int(annee), float(mw.replace(",", "."))))
        except ValueError:
            raise ValueError(
                f"montée en charge illisible : {morceau!r} (ex. 2027:5,2028:12 ; décimales avec"
                " un point, ou paliers séparés par « ; »)"
            ) from None
    annees = [annee for annee, _ in paliers]
    if annees != sorted(set(annees)) or any(mw <= 0 for _, mw in paliers):
        raise ValueError("montée en charge : années croissantes et puissances positives attendues")
    return paliers


# 8 784 heures dans une année bissextile : au-delà, la puissance ne permet pas la consommation
HEURES_AN_MAX = 8784


def incoherence_projet(puissance_mw: float | None, conso_mwh: float | None) -> str | None:
    if puissance_mw is None or conso_mwh is None:
        return None
    plafond = puissance_mw * HEURES_AN_MAX
    if conso_mwh <= plafond:
        return None
    return (
        f"consommation de {nombre_fr(conso_mwh)} MWh par an impossible avec {puissance_mw:g} MW :"
        f" au plus {nombre_fr(plafond)} MWh"
    )


# Zone P1 ou P2 la plus proche, et une zone P3 seulement si elle l'est davantage
def _quote_part(connection: duckdb.DuckDBPyConnection, territoire: Territoire) -> QuotePart | None:
    ligne = connection.execute(
        QUOTE_PART_SQL, {"latitude": territoire.latitude, "longitude": territoire.longitude}
    ).fetchone()
    quote = None if ligne is None else QuotePart(*ligne)
    return quote if quote is not None and quote.distance_km <= DISTANCE_ZONE_UTILE_KM else None


def _zones_rte(
    connection: duckdb.DuckDBPyConnection, territoire: Territoire
) -> tuple[ZoneRte | None, ZoneRte | None]:
    zones = [
        ZoneRte(*ligne)
        for ligne in connection.execute(
            ZONES_SQL, {"latitude": territoire.latitude, "longitude": territoire.longitude}
        ).fetchall()
    ]
    prioritaire = next((z for z in zones if z.priorite in ("P1", "P2")), None)
    p3 = next((z for z in zones if z.priorite == "P3"), None)
    if prioritaire is not None and p3 is not None and p3.distance_km >= prioritaire.distance_km:
        p3 = None
    return prioritaire, p3
