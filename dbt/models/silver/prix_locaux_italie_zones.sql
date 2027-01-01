select
    code_cadastral,
    section,
    zone,
    semestre,
    case code_type
        when '6' then 'bureaux'
        when '5' then 'commerces'
        when '7' then 'hangars et ateliers'
        when '8' then 'locaux industriels'
    end as type_local,
    vente_min_eur_m2,
    vente_max_eur_m2,
    -- Un loyer au m² net ne se mêle pas aux loyers au m² brut
    case when loyer_est_brut then loyer_min_eur_m2_mois end as loyer_min_eur_m2_mois,
    case when loyer_est_brut then loyer_max_eur_m2_mois end as loyer_max_eur_m2_mois
from (
    select *, surface_loyer = 'L' and loyer_min_eur_m2_mois > 0 as loyer_est_brut
    from {{ source('bronze', 'omi_prix_locaux') }}
)
where etat_dominant = 'P'
    and code_type in ('5', '6', '7', '8')
    -- 0 veut dire « non coté », surtout dans les communes touchées par un séisme
    and vente_min_eur_m2 > 0
    and vente_max_eur_m2 > 0
qualify semestre = max(semestre) over ()
