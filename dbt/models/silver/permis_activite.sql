-- Permis créant de l'industrie ou de l'entrepôt, à la commune en vigueur
with permis as (
    select *
    from {{ source('bronze', 'permis_activite') }}
    -- Dernier chargement seulement : un permis retiré de la source resterait sinon au bronze
    qualify ingested_at_utc = max(ingested_at_utc) over ()
)

select
    permis.type_autorisation,
    permis.numero,
    case permis.etat
        when '2' then 'autorisé'
        when '4' then 'annulé'
        when '5' then 'commencé'
        when '6' then 'terminé'
    end as etat,
    permis.code_commune as code_commune_publie,
    coalesce(passage.code_insee_commune, permis.code_commune) as code_insee_commune,
    cast(permis.date_autorisation as date) as date_autorisation,
    cast(permis.date_ouverture_chantier as date) as date_ouverture_chantier,
    cast(permis.date_achevement as date) as date_achevement,
    permis.surface_industrie_m2,
    permis.surface_entrepot_m2,
    permis.surface_industrie_m2 + permis.surface_entrepot_m2 as surface_activite_m2
from permis
left join {{ ref('passage_communes') }} as passage
    on passage.code_ancien = permis.code_commune
