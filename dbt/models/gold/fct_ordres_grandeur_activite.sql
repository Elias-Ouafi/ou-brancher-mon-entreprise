-- Une valeur absente reste absente : aucune source officielle sous licence ouverte ne donne la puissance
-- d'un site logistique, la consommation d'une station de recharge ni un data center courant
with communes as (
    select
        case when grand_secteur = 'INDUSTRIE' then 'industrie' else 'logistique' end as activite,
        code_insee_commune,
        sum(consommation_mwh) / sum(nb_sites) as mwh_par_site
    from {{ ref('conso_secteurs_commune') }}
    -- 52 : entreposage et services auxiliaires des transports
    where (grand_secteur = 'INDUSTRIE' or code_naf2 = '52')
        and annee = (select max(annee) from {{ ref('conso_secteurs_commune') }})
        and nb_sites > 0
    group by all
),

-- Sans plancher, la médiane serait celle des petites extensions
permis as (
    select
        case when usage = 'surface_industrie_m2' then 'industrie' else 'logistique' end as activite,
        surface_m2
    from (
        unpivot (
            select surface_industrie_m2, surface_entrepot_m2
            from {{ ref('permis_activite') }}
            where type_autorisation = 'PC' and etat <> 'annulé'
                and year(date_autorisation) > (select max(year(date_autorisation)) from {{ ref('permis_activite') }}) - 6
                and year(date_autorisation) < (select max(year(date_autorisation)) from {{ ref('permis_activite') }})
        )
        on surface_industrie_m2, surface_entrepot_m2
        into name usage value surface_m2
    )
    where surface_m2 >= {{ var('ordre_grandeur_permis_min_m2', 1000) }}
),

valeurs as (
    select
        'irve' as activite,
        'puissance_mw' as champ,
        median(puissance_kw) / 1000 as valeur,
        'base IRVE : médiane des stations à recharge rapide' as source
    from {{ ref('fct_bornes_recharge') }}
    where nb_pdc_rapides > 0
    union all
    select activite, 'conso_mwh', median(mwh_par_site), 'Enedis : médiane des communes, par site raccordé'
    from communes
    group by activite
    union all
    select activite, 'surface_m2', median(surface_m2), 'Sitadel : médiane des permis de 1 000 m² et plus, sur cinq ans'
    from permis
    group by activite
)

-- Deux chiffres significatifs : un ordre de grandeur, pas une mesure
select
    activite,
    champ,
    round(valeur, 1 - floor(log10(valeur))::integer) as valeur,
    source
from valeurs
where valeur > 0
