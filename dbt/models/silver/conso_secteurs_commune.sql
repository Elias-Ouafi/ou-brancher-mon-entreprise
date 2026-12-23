-- Consommation des entreprises par secteur, ramenée à la commune en vigueur
with source as (
    select *
    from {{ source('bronze', 'enedis_conso_secteurs_commune') }}
    -- Dernier chargement seulement : Enedis corrige les années passées
    qualify ingested_at_utc = max(ingested_at_utc) over ()
)

select
    cast(source.annee as integer) as annee,
    coalesce(passage.code_insee_commune, source.code_commune) as code_insee_commune,
    source.code_grand_secteur as grand_secteur,
    nullif(source.code_secteur_naf2, '00') as code_naf2,
    sum(source.nb_sites)::integer as nb_sites,
    sum(source.conso_totale_mwh) as consommation_mwh
from source
left join {{ ref('passage_communes') }} as passage
    on passage.code_ancien = source.code_commune
group by all
