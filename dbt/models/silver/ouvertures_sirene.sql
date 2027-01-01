-- Une fusion somme ses anciennes communes ; Sirene donne l'arrondissement de Paris, Lyon et Marseille
with source as (
    select
        *,
        case
            when code_commune between '75101' and '75120' then '75056'
            when code_commune between '69381' and '69389' then '69123'
            when code_commune between '13201' and '13216' then '13055'
            else code_commune
        end as commune
    from {{ source('bronze', 'ouvertures_sirene_naf') }}
    -- Dernier chargement seulement : Sirene révise les années passées
    qualify ingested_at_utc = max(ingested_at_utc) over ()
)

select
    coalesce(passage.code_insee_commune, source.commune) as code_insee_commune,
    source.code_naf,
    left(source.code_naf, 2) as code_naf2,
    source.type_ouverture,
    source.annee::integer as annee,
    sum(source.nb_ouvertures)::integer as nb_ouvertures,
    sum(source.nb_actives_3_ans)::integer as nb_actives_3_ans
from source
left join {{ ref('passage_communes') }} as passage
    on passage.code_ancien = source.commune
group by all
