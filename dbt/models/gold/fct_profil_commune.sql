{%- set rayon_km = 30 %}

-- Ce qui dit à quoi ressemble une commune, hors sa répartition par secteur, lue dans
-- `fct_tissu_economique`. France continentale : aucune donnée en base ne mesure l'insularité, qui
-- commande l'accès en Corse et outre-mer
with habitants as (
    select
        c.code_insee_commune,
        c.latitude,
        c.longitude,
        d.nb_15_ans_plus as nb_habitants
    from {{ ref('int_implantation_communes') }} as c
    inner join {{ ref('fct_diplomes_commune') }} as d using (code_insee_commune)
),

-- Accès : les habitants à portée, car une ville isolée ne ressemble pas à une banlieue de même
-- taille. Ni temps de trajet, lu à la demande, ni distance à une autoroute : `fct_trafic_routier`
-- en ignore plusieurs (A22, A25), et mettrait Lille à 23 km d'un grand axe
autour as (
    select c.code_insee_commune, sum(v.nb_habitants) as nb_habitants_30_km
    from habitants as c
    inner join habitants as v
        on v.latitude between c.latitude - {{ rayon_km }} / 111.0 and c.latitude + {{ rayon_km }} / 111.0
        and {{ distance_km('c.latitude', 'c.longitude', 'v.latitude', 'v.longitude') }} <= {{ rayon_km }}
    group by c.code_insee_commune
)

select
    habitants.code_insee_commune,
    zone.code_zone_emploi,
    habitants.nb_habitants,
    tissu.nb_salaries,
    autour.nb_habitants_30_km
from habitants
inner join autour using (code_insee_commune)
inner join {{ ref('zone_emploi_commune') }} as zone using (code_insee_commune)
inner join {{ ref('fct_tissu_economique') }} as tissu
    on tissu.maille = 'commune'
    and tissu.code_secteur = '_T'
    and tissu.code_zone = habitants.code_insee_commune
