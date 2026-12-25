-- Salariés de l'industrie et de la logistique par commune en vigueur et par année
with source as (
    select *
    from {{ source('bronze', 'salaries_activite_commune') }}
    -- Dernier chargement seulement : la source révise les années passées
    qualify ingested_at_utc = max(ingested_at_utc) over ()
)

select
    coalesce(passage.code_insee_commune, source.code_commune) as code_insee_commune,
    cast(source.annee as integer) as annee,
    sum(source.salaries_industrie) as salaries_industrie,
    sum(source.salaries_logistique) as salaries_logistique
from source
left join {{ ref('passage_communes') }} as passage
    on passage.code_ancien = source.code_commune
group by all
