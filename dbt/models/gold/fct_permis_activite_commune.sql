-- Permis d'industrie et d'entrepôt non annulés, par commune et année d'autorisation
with permis as (
    select
        *,
        year(date_autorisation)::integer as annee,
        surface_activite_m2 >= {{ var('permis_grand_m2', 5000) }} as est_grand
    from {{ ref('permis_activite') }}
    where etat <> 'annulé'
        -- En dessous, surtout des ateliers et hangars d'artisans
        and surface_activite_m2 >= {{ var('permis_surface_min_m2', 500) }}
)

select
    code_insee_commune,
    annee,
    {{ code_departement('code_insee_commune') }} as code_departement,
    count(*)::integer as nb_permis,
    count(*) filter (where est_grand)::integer as nb_grands_permis,
    -- Un chantier s'ouvre souvent un an ou deux après le permis : à ne pas comparer d'une année à l'autre
    count(*) filter (where est_grand and etat in ('commencé', 'terminé'))::integer
        as nb_grands_permis_commences,
    sum(surface_industrie_m2) as surface_industrie_m2,
    sum(surface_entrepot_m2) as surface_entrepot_m2,
    -- L'année en cours se remplit encore
    annee < (select max(annee) from permis) as est_annee_complete
from permis
group by code_insee_commune, annee
