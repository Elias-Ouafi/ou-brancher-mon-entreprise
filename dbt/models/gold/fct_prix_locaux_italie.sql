-- L'adresse n'est pas située dans sa zone : la fourchette dit l'étendue des prix dans la commune
with zones as (
    select
        code_cadastral,
        semestre,
        case code_type
            when '6' then 'bureaux'
            when '5' then 'commerces'
            when '7' then 'hangars et ateliers'
            when '8' then 'locaux industriels'
        end as type_local,
        vente_min_eur_m2,
        vente_max_eur_m2,
        case when surface_loyer = 'L' and loyer_min_eur_m2_mois > 0 then loyer_min_eur_m2_mois end as loyer_min,
        case when surface_loyer = 'L' and loyer_min_eur_m2_mois > 0 then loyer_max_eur_m2_mois end as loyer_max
    from {{ source('bronze', 'omi_prix_locaux') }}
    where etat_dominant = 'P'
        and code_type in ('5', '6', '7', '8')
        -- 0 veut dire « non coté », surtout dans les communes touchées par un séisme
        and vente_min_eur_m2 > 0
        and vente_max_eur_m2 > 0
    qualify semestre = max(semestre) over ()
),

pays as (
    select
        type_local,
        median((vente_min_eur_m2 + vente_max_eur_m2) / 2) as vente_mediane_pays_eur_m2,
        median((loyer_min + loyer_max) / 2) as loyer_median_pays_eur_m2_mois
    from zones
    group by type_local
)

select
    zones.code_cadastral,
    zones.type_local,
    any_value(zones.semestre) as semestre,
    cast(count(*) as integer) as nb_zones,
    min(zones.vente_min_eur_m2) as vente_min_eur_m2,
    max(zones.vente_max_eur_m2) as vente_max_eur_m2,
    median((zones.vente_min_eur_m2 + zones.vente_max_eur_m2) / 2) as vente_mediane_eur_m2,
    min(zones.loyer_min) as loyer_min_eur_m2_mois,
    max(zones.loyer_max) as loyer_max_eur_m2_mois,
    median((zones.loyer_min + zones.loyer_max) / 2) as loyer_median_eur_m2_mois,
    any_value(pays.vente_mediane_pays_eur_m2) as vente_mediane_pays_eur_m2,
    any_value(pays.loyer_median_pays_eur_m2_mois) as loyer_median_pays_eur_m2_mois
from zones
inner join pays using (type_local)
group by zones.code_cadastral, zones.type_local
