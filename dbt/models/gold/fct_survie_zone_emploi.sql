-- Part des établissements ouverts dans la zone d'emploi encore actifs trois ans après, sur les cinq
-- dernières cohortes : le fait observé, par activité de projet et toutes activités (`ensemble`)
with ouvertures as (
    select
        zone.code_zone_emploi,
        zone.libelle_zone_emploi,
        o.*,
        -- Même rapprochement que le tissu économique (`dim_secteur_a17`)
        case
            when o.code_naf2 between '10' and '33' then 'industrie'
            when o.code_naf2 between '49' and '53' then 'logistique'
            when o.code_naf2 between '58' and '63' then 'data-center'
        end as activite
    from {{ ref('ouvertures_sirene') }} as o
    inner join {{ ref('zone_emploi_commune') }} as zone using (code_insee_commune)
    where o.annee > (select max(annee) from {{ ref('ouvertures_sirene') }}) - 5
),

france as (
    select annee, code_naf2, type_ouverture, sum(nb_actives_3_ans) / sum(nb_ouvertures) as taux
    from ouvertures
    group by annee, code_naf2, type_ouverture
),

-- La France avec les mêmes activités, types et années que la zone : un écart ne vient pas de ce
-- qu'on y ouvre plus de restaurants
par_activite as (
    select o.*, f.taux
    from ouvertures as o
    inner join france as f using (annee, code_naf2, type_ouverture)
),

mailles as (
    select * from par_activite where activite is not null
    union all by name
    select * replace ('ensemble' as activite) from par_activite
),

zones as (
    select
        code_zone_emploi,
        any_value(libelle_zone_emploi) as libelle_zone_emploi,
        activite,
        min(annee) as premiere_annee,
        max(annee) as derniere_annee,
        sum(nb_ouvertures)::integer as nb_ouvertures,
        sum(nb_actives_3_ans)::integer as nb_actives_3_ans,
        sum(nb_actives_3_ans) / sum(nb_ouvertures) as part_active,
        sum(nb_ouvertures * taux) / sum(nb_ouvertures) as part_active_france,
        sqrt(sum(nb_ouvertures * taux * (1 - taux))) / sum(nb_ouvertures) as erreur_type
    from mailles
    group by code_zone_emploi, activite
)

select
    * exclude (erreur_type),
    -- Deux erreurs types : en deçà, le hasard du petit nombre suffit à expliquer l'écart
    case
        when part_active - part_active_france > 2 * erreur_type then 'au-dessus'
        when part_active - part_active_france < -2 * erreur_type then 'en dessous'
        else 'comparable'
    end as position_france
from zones
-- Sous 100 ouvertures, la part varie de plusieurs points d'une année à l'autre sans raison
where nb_ouvertures >= 100
