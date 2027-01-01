-- L'adresse n'est pas située dans sa zone : la fourchette dit l'étendue des prix dans la commune
with zones as (
    select
        *,
        (vente_min_eur_m2 + vente_max_eur_m2) / 2 as vente_eur_m2
    from {{ ref('prix_locaux_italie_zones') }}
),

pays as (
    select type_local, median(vente_eur_m2) as vente_mediane_pays_eur_m2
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
    median(zones.vente_eur_m2) as vente_mediane_eur_m2,
    min(zones.loyer_min_eur_m2_mois) as loyer_min_eur_m2_mois,
    max(zones.loyer_max_eur_m2_mois) as loyer_max_eur_m2_mois,
    any_value(pays.vente_mediane_pays_eur_m2) as vente_mediane_pays_eur_m2
from zones
inner join pays using (type_local)
group by zones.code_cadastral, zones.type_local
