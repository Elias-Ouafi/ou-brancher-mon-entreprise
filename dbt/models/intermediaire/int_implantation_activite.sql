{%- set recul_surfaces = 15 %}

-- Total de la commune : deux permis moyens la même année y pèsent autant qu'un grand
with surfaces as (
    select
        s.code_insee_commune,
        f.annee_debut,
        sum(s.surface_activite_m2) as surface_m2,
        count(*) filter (
            where s.surface_activite_m2 >= {{ var('permis_grand_m2', 5000) }}
        )::integer as nb_grandes_annees
    from {{ ref('surfaces_activite_commune') }} as s
    inner join {{ ref('int_implantation_fenetres') }} as f
        on s.annee between f.annee_debut - {{ recul_surfaces }} and f.annee_debut - 1
    group by s.code_insee_commune, f.annee_debut
),

surfaces_voisins as (
    select
        voisinage.code_insee_commune,
        surfaces.annee_debut,
        sum(surfaces.surface_m2) as surface_m2
    from {{ ref('int_implantation_voisinage') }} as voisinage
    inner join surfaces on surfaces.code_insee_commune = voisinage.code_voisine
    group by voisinage.code_insee_commune, surfaces.annee_debut
),

-- Au 31 décembre de l'année précédente
salaries as (
    select
        s.code_insee_commune,
        f.annee_debut,
        s.salaries_industrie,
        s.salaries_logistique
    from {{ ref('salaries_activite_commune') }} as s
    inner join {{ ref('int_implantation_fenetres') }} as f on s.annee = f.annee_debut - 1
),

salaries_voisins as (
    select
        voisinage.code_insee_commune,
        salaries.annee_debut,
        sum(salaries.salaries_industrie) as salaries_industrie,
        sum(salaries.salaries_logistique) as salaries_logistique
    from {{ ref('int_implantation_voisinage') }} as voisinage
    inner join salaries on salaries.code_insee_commune = voisinage.code_voisine
    group by voisinage.code_insee_commune, salaries.annee_debut
)

select
    c.code_insee_commune,
    f.annee_debut,
    coalesce(surfaces.surface_m2, 0) as surface_15_ans_m2,
    coalesce(surfaces.nb_grandes_annees, 0) as grandes_annees_15_ans,
    coalesce(surfaces_voisins.surface_m2, 0) as surface_15_ans_m2_15_km,
    coalesce(salaries.salaries_industrie, 0) as salaries_industrie,
    coalesce(salaries.salaries_logistique, 0) as salaries_logistique,
    coalesce(salaries_voisins.salaries_industrie, 0) as salaries_industrie_15_km,
    coalesce(salaries_voisins.salaries_logistique, 0) as salaries_logistique_15_km
from {{ ref('int_implantation_communes') }} as c
-- Pas de `cross join` : DuckDB relit mal une vue où il précède un `left join`
inner join {{ ref('int_implantation_fenetres') }} as f on true
left join surfaces
    on surfaces.code_insee_commune = c.code_insee_commune and surfaces.annee_debut = f.annee_debut
left join surfaces_voisins
    on surfaces_voisins.code_insee_commune = c.code_insee_commune
    and surfaces_voisins.annee_debut = f.annee_debut
left join salaries
    on salaries.code_insee_commune = c.code_insee_commune and salaries.annee_debut = f.annee_debut
left join salaries_voisins
    on salaries_voisins.code_insee_commune = c.code_insee_commune
    and salaries_voisins.annee_debut = f.annee_debut
