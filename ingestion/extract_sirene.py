from __future__ import annotations

import hashlib
import logging
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import httpx

from ingestion.config import Settings, get_settings
from ingestion.extract_geo import _retrying, _verifier
from ingestion.extract_odre import ExtractionError

logger = logging.getLogger(__name__)

# Identifiants permanents des ressources data.gouv.fr ; l'adresse des fichiers change chaque mois
RESSOURCES = {
    "etablissements": "a29c1297-1f92-4e2a-8f6b-8c902ce96c5f",
    "historique": "2b3a0c79-f97b-46b8-ac02-8be6c1f01a8c",
    "unites_legales": "350182c9-148a-46e0-8389-76c2ec1374a3",
    "successions": "6ea8c0d2-a4b9-4ea2-ba63-7ec89c2dd4f4",
}
# Avant 2008, l'activité est codée dans une autre nomenclature
PREMIERE_COHORTE = 2008
SURVIE_ANS = 3
# Une fermeture s'enregistre après coup : sur celles de 2025, 4 % ont été traitées plus de 11 mois
# après leur date. Une cohorte n'est lue qu'une fois ce recul passé
RECUL_MOIS = 11
# Un lien de succession porte rarement la date exacte de l'ouverture ou de la fermeture
ECART_LIEN_JOURS = 92
ECART_DEMENAGEMENT_JOURS = 31
# Autant d'ouvertures le même jour par une société : une réorganisation, pas des implantations
OUVERTURES_EN_BLOC = 20
SUCCESSIONS_SUIVIES = 5
_BLOC_OCTETS = 1 << 20


class SireneError(ExtractionError):
    pass


def derniere_cohorte(publication: date) -> int:
    mois = publication.year * 12 + publication.month - 1 - RECUL_MOIS
    return mois // 12 - 1 - SURVIE_ANS


# Les fichiers portent des noms de personnes : ils ne quittent pas ce calcul, dont il ne sort que
# des comptes par commune, division d'activité, type et année
def compter_ouvertures(fichiers: dict[str, Path], cohorte_max: int) -> list[dict[str, Any]]:
    with duckdb.connect() as c:
        c.execute("set memory_limit = '6GB'")
        c.execute("set preserve_insertion_order = false")
        c.execute("set temp_directory = ?", [str(fichiers["etablissements"].parent / "tmp")])
        for nom, fichier in fichiers.items():
            c.read_parquet(str(fichier)).create_view(nom)
        c.execute(_ETABLISSEMENTS_SQL)
        c.execute(_OUVERTURES_SQL, {"debut": PREMIERE_COHORTE, "fin": cohorte_max})
        c.execute(_FERMETURES_SQL)
        # Un déménagement ou une reprise n'est pas une mort : on suit le successeur jusqu'au terme
        for _ in range(SUCCESSIONS_SUIVIES):
            c.execute(_SUIVRE_SQL)
        resultat = c.execute(_COMPTES_SQL)
        colonnes = [d[0] for d in resultat.description]
        return [dict(zip(colonnes, ligne, strict=True)) for ligne in resultat.fetchall()]


# Sociétés commerciales seulement (catégorie juridique 5) : ni micro-entrepreneur, ni personne
# physique, ni société civile, ni association, ni administration
_ETABLISSEMENTS_SQL = """
create table societes as
select
    e.siret,
    e.siren,
    e.codeCommuneEtablissement as commune,
    e.dateCreationEtablissement as ouverture,
    u.dateCreationUniteLegale as creation_societe
from etablissements as e
inner join unites_legales as u using (siren)
where u.categorieJuridiqueUniteLegale between 5000 and 5999
"""

# Caractère employeur et activité lus dans la première période connue : la valeur d'aujourd'hui
# dépendrait de ce que l'établissement est devenu
_OUVERTURES_SQL = f"""
create table ouvertures as
with premiere_periode as (
    select
        siret,
        arg_min(caractereEmployeurEtablissement, dateDebut) as employeur,
        arg_min(activitePrincipaleEtablissement, dateDebut) as activite,
        arg_min(nomenclatureActivitePrincipaleEtablissement, dateDebut) as nomenclature
    from historique
    where siret in (select siret from societes)
    group by siret
),

fermees as (
    select societes.siren, societes.siret, societes.commune, min(h.dateDebut) as fermeture
    from historique as h
    inner join societes using (siret)
    where h.etatAdministratifEtablissement = 'F'
    group by all
),

candidates as (
    select
        s.*,
        left(p.activite, 2) as code_naf2,
        if(s.ouverture <= s.creation_societe + {ECART_DEMENAGEMENT_JOURS}, 'entreprise', 'antenne')
            as type_ouverture
    from societes as s
    inner join premiere_periode as p using (siret)
    where year(s.ouverture) between $debut and $fin
        and p.employeur = 'O'
        and p.nomenclature = 'NAFRev2'
        and s.commune is not null
),

-- Établissement qui prend la suite d'un autre : reprise ou déménagement, pas une ouverture
suites as (
    select c.siret
    from candidates as c
    inner join successions as l on l.siretEtablissementSuccesseur = c.siret
    where abs(l.dateLienSuccession - c.ouverture) <= {ECART_LIEN_JOURS}
    union
    select c.siret
    from candidates as c
    inner join fermees as f
        on f.siren = c.siren and f.siret <> c.siret and left(f.commune, 2) = left(c.commune, 2)
    where abs(f.fermeture - c.ouverture) <= {ECART_DEMENAGEMENT_JOURS}
)

select *, ouverture + interval {SURVIE_ANS} year as terme, siret as courant, null::boolean as active
from candidates
where siret not in (select siret from suites)
qualify type_ouverture = 'entreprise'
    or count(*) over (partition by siren, ouverture, type_ouverture) < {OUVERTURES_EN_BLOC}
"""

_FERMETURES_SQL = """
create table fermetures as
select siret, dateDebut as debut, coalesce(dateFin, date '9999-12-31') as fin
from historique
where etatAdministratifEtablissement = 'F'
"""

# Fermé au terme : le successeur prend le relais, déclaré avec continuité économique, ou à défaut
# ouvert par la même société dans le même département au moment de la fermeture
_SUIVRE_SQL = f"""
create or replace table ouvertures as
with etat as (
    select o.siret, max(f.debut) as fermeture
    from ouvertures as o
    inner join fermetures as f
        on f.siret = o.courant and f.debut <= o.terme and f.fin >= o.terme
    where o.active is null
    group by o.siret
),

suivants as (
    select
        e.siret,
        l.siretEtablissementSuccesseur as suivant,
        0 as rang,
        l.dateLienSuccession as jour
    from etat as e
    inner join ouvertures as o using (siret)
    inner join successions as l on l.siretEtablissementPredecesseur = o.courant
    where l.continuiteEconomique
        and l.siretEtablissementSuccesseur <> o.courant
        and l.dateLienSuccession <= o.terme
        and abs(l.dateLienSuccession - e.fermeture) <= {ECART_LIEN_JOURS}
    union all
    select e.siret, s.siret as suivant, 1 as rang, s.ouverture as jour
    from etat as e
    inner join ouvertures as o using (siret)
    inner join societes as s
        on s.siren = left(o.courant, 9) and left(s.commune, 2) = left(o.commune, 2)
    where s.siret <> o.courant
        and s.ouverture <= o.terme
        and abs(s.ouverture - e.fermeture) <= {ECART_DEMENAGEMENT_JOURS}
),

choisis as (
    select siret, arg_min(suivant, (rang, jour, suivant)) as suivant from suivants group by siret
)

select
    o.* replace (
        coalesce(c.suivant, o.courant) as courant,
        case
            when o.active is not null then o.active
            when e.siret is null then true
            when c.siret is null then false
        end as active
    )
from ouvertures as o
left join etat as e using (siret)
left join choisis as c using (siret)
"""

# Une chaîne de successions trop longue pour être suivie jusqu'au bout reste une activité reprise
_COMPTES_SQL = """
select
    commune as code_commune,
    code_naf2,
    type_ouverture,
    year(ouverture)::varchar as annee,
    count(*)::double as nb_ouvertures,
    count(*) filter (where coalesce(active, true))::double as nb_actives_3_ans
from ouvertures
group by all
order by all
"""


def _empreinte(fichier: Path) -> str:
    sha1 = hashlib.sha1(usedforsecurity=False)
    with fichier.open("rb") as flux:
        while bloc := flux.read(_BLOC_OCTETS):
            sha1.update(bloc)
    return sha1.hexdigest()


def _telecharger_fichier(http: httpx.Client, ressource: dict[str, Any], cible: Path) -> None:
    empreinte = ressource["checksum"]["value"]
    if cible.exists() and _empreinte(cible) == empreinte:
        logger.info("Sirene : fichier deja telecharge %s", cible)
        return
    with http.stream("GET", ressource["url"]) as reponse, cible.open("wb") as sortie:
        _verifier(reponse)
        for bloc in reponse.iter_bytes(_BLOC_OCTETS):
            sortie.write(bloc)
    if _empreinte(cible) != empreinte:
        cible.unlink()
        raise SireneError(f"Sirene : {cible.name} incomplet")


# 4 Go à lire pour une cohorte de plus par an : rien n'est téléchargé tant que la dernière cohorte
# complète est celle du warehouse, et les fichiers sont effacés après le calcul
def telecharger_ouvertures(
    cohorte_chargee: int | None,
    *,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> list[dict[str, Any]] | None:
    settings = settings or get_settings()
    # En-têtes par défaut de httpx : ni projet ni personne n'y est nommé
    http = client or httpx.Client(
        timeout=max(settings.http_timeout_seconds, 120), follow_redirects=True
    )
    dossier = Path(settings.sirene_dir)
    try:
        fiche = _retrying(settings)(lambda: _verifier(http.get(settings.sirene_jeu_url))).json()
        ressources = {r.get("id"): r for r in fiche.get("resources", [])}
        if absentes := [nom for nom, cle in RESSOURCES.items() if cle not in ressources]:
            raise SireneError(f"Sirene : fichiers absents {absentes}")
        publication = date.fromisoformat(
            ressources[RESSOURCES["etablissements"]]["last_modified"][:10]
        )
        cohorte = derniere_cohorte(publication)
        if cohorte_chargee is not None and cohorte <= cohorte_chargee:
            logger.info("Sirene : cohorte %d deja chargee", cohorte)
            return None
        dossier.mkdir(parents=True, exist_ok=True)
        fichiers = {nom: dossier / f"{nom}.parquet" for nom in RESSOURCES}
        for nom, fichier in fichiers.items():
            ressource = ressources[RESSOURCES[nom]]
            _retrying(settings)(_telecharger_fichier, http, ressource, fichier)
    finally:
        if client is None:
            http.close()
    lignes = compter_ouvertures(fichiers, cohorte)
    if not lignes:
        raise SireneError("Sirene : aucune ouverture lue")
    for fichier in fichiers.values():
        fichier.unlink()
    logger.info("Sirene communes x activites x annees=%d", len(lignes))
    return lignes
