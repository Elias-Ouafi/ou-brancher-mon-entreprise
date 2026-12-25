-- Surfaces d'activité par commune en vigueur et par année, commencées ou non
with source as (
    select *
    from {{ source('bronze', 'surfaces_activite_commune') }}
    -- Dernier chargement seulement : la source révise les années passées
    qualify ingested_at_utc = max(ingested_at_utc) over ()
)

select
    coalesce(passage.code_insee_commune, source.code_commune) as code_insee_commune,
    cast(source.annee as integer) as annee,
    -- Un projet n'est que dans l'une des deux : à l'année du permis, puis à celle du chantier
    sum(source.surface_non_commencee_m2 + source.surface_commencee_m2) as surface_activite_m2
from source
left join {{ ref('passage_communes') }} as passage
    on passage.code_ancien = source.code_commune
group by all
