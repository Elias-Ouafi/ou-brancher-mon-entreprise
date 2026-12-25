-- Une ligne par commune continentale et par fenêtre de 3 ans : la cible, et ce qui était connu avant
{%- set premiere_annee_sitadel = 2013 %}
{%- set rayon_km = 15 %}
{%- set recul_surfaces = 15 %}

with fenetres as (
    select unnest([2017, 2020, 2023])::integer as annee_debut
),

-- Corse et outre-mer : réseaux insulaires, hors champ du modèle
communes as (
    select
        code_commune as code_insee_commune,
        {{ code_departement('code_commune') }} as code_departement,
        latitude,
        longitude
    from {{ source('bronze', 'communes_centres') }}
    where left(code_commune, 2) not in ('2A', '2B', '97', '98')
),

permis as (
    select
        code_insee_commune,
        annee,
        nb_grands_permis,
        nb_permis - nb_grands_permis as nb_petits_permis
    from {{ ref('fct_permis_activite_commune') }}
),

-- La commune elle-même est exclue de son voisinage
voisinage as (
    select
        c.code_insee_commune,
        v.code_insee_commune as code_voisine
    from communes as c
    inner join communes as v
        on v.latitude between c.latitude - {{ rayon_km }} / 111.0 and c.latitude + {{ rayon_km }} / 111.0
        and v.code_insee_commune <> c.code_insee_commune
        and {{ distance_km('c.latitude', 'c.longitude', 'v.latitude', 'v.longitude') }} <= {{ rayon_km }}
),

permis_voisins as (
    select
        voisinage.code_insee_commune,
        permis.annee,
        sum(permis.nb_grands_permis) as nb_grands_permis,
        sum(permis.nb_petits_permis) as nb_petits_permis
    from voisinage
    inner join permis on permis.code_insee_commune = voisinage.code_voisine
    group by voisinage.code_insee_commune, permis.annee
),

{% for nom, table, suffixe in [
    ('historique_commune', 'permis', ''), ('historique_voisins', 'permis_voisins', '_15_km')
] -%}
{{ nom }} as (
    select
        p.code_insee_commune,
        f.annee_debut
        {%- for duree in [4, 7] %}{% for taille in ['grands', 'petits'] %},
        coalesce(
            sum(p.nb_{{ taille }}_permis) filter (where p.annee >= f.annee_debut - {{ duree }}), 0
        )::integer as {{ taille }}_permis_{{ duree }}_ans{{ suffixe }}
        {%- endfor %}{% endfor %}
    from {{ table }} as p
    inner join fenetres as f on p.annee < f.annee_debut
    group by p.code_insee_commune, f.annee_debut
),

{% endfor -%}
-- Total de la commune : deux permis moyens la même année y pèsent autant qu'un grand
surfaces as (
    select
        s.code_insee_commune,
        f.annee_debut,
        sum(s.surface_activite_m2) as surface_m2,
        count(*) filter (
            where s.surface_activite_m2 >= {{ var('permis_grand_m2', 5000) }}
        )::integer as nb_grandes_annees
    from {{ ref('surfaces_activite_commune') }} as s
    inner join fenetres as f
        on s.annee between f.annee_debut - {{ recul_surfaces }} and f.annee_debut - 1
    group by s.code_insee_commune, f.annee_debut
),

surfaces_voisins as (
    select
        voisinage.code_insee_commune,
        surfaces.annee_debut,
        sum(surfaces.surface_m2) as surface_m2
    from voisinage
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
    inner join fenetres as f on s.annee = f.annee_debut - 1
),

salaries_voisins as (
    select
        voisinage.code_insee_commune,
        salaries.annee_debut,
        sum(salaries.salaries_industrie) as salaries_industrie,
        sum(salaries.salaries_logistique) as salaries_logistique
    from voisinage
    inner join salaries on salaries.code_insee_commune = voisinage.code_voisine
    group by voisinage.code_insee_commune, salaries.annee_debut
),

cible as (
    select
        permis.code_insee_commune,
        fenetres.annee_debut,
        sum(permis.nb_grands_permis)::integer as nb_grands_permis_fenetre
    from permis
    inner join fenetres
        on permis.annee between fenetres.annee_debut and fenetres.annee_debut + 2
    group by permis.code_insee_commune, fenetres.annee_debut
),

-- Un recensement s'appuie sur cinq ans d'enquête, jusqu'à deux ans après son millésime
population as (
    select
        p.code_commune as code_insee_commune,
        f.annee_debut,
        max(p.millesime)::integer as millesime_population,
        arg_max(p.nb_15_ans_plus, p.millesime) as population_15_ans_plus
    from {{ source('bronze', 'population_commune') }} as p
    inner join fenetres as f on p.millesime::integer + 2 < f.annee_debut
    group by p.code_commune, f.annee_debut
),

-- Route et fret : état actuel seulement, sans historique publié ; le réseau bouge peu
distances as (
    select
        c.code_insee_commune,
        (
            select min({{ distance_segment_km(
                'c.latitude', 'c.longitude',
                'r.latitude_debut', 'r.longitude_debut', 'r.latitude_fin', 'r.longitude_fin'
            ) }})
            from {{ ref('fct_trafic_routier') }} as r
        ) as distance_route_km,
        (
            select min({{ distance_km('c.latitude', 'c.longitude', 'p.latitude', 'p.longitude') }})
            from {{ ref('fct_poles_fret') }} as p
        ) as distance_fret_km
    from communes as c
)

select
    c.code_insee_commune,
    c.code_departement,
    f.annee_debut,
    coalesce(cible.nb_grands_permis_fenetre, 0) as nb_grands_permis_fenetre,
    coalesce(cible.nb_grands_permis_fenetre, 0) > 0 as est_positive,
    {%- for table, suffixe in [('hc', ''), ('hv', '_15_km')] %}
    coalesce({{ table }}.grands_permis_4_ans{{ suffixe }}, 0) as grands_permis_4_ans{{ suffixe }},
    coalesce({{ table }}.petits_permis_4_ans{{ suffixe }}, 0) as petits_permis_4_ans{{ suffixe }},
    -- Sitadel commence en 2013 : sept ans de recul n'existent pas pour la première fenêtre
    case when f.annee_debut - 7 >= {{ premiere_annee_sitadel }}
        then coalesce({{ table }}.grands_permis_7_ans{{ suffixe }}, 0) end as grands_permis_7_ans{{ suffixe }},
    case when f.annee_debut - 7 >= {{ premiere_annee_sitadel }}
        then coalesce({{ table }}.petits_permis_7_ans{{ suffixe }}, 0) end as petits_permis_7_ans{{ suffixe }},
    {%- endfor %}
    coalesce(surfaces.surface_m2, 0) as surface_15_ans_m2,
    coalesce(surfaces.nb_grandes_annees, 0) as grandes_annees_15_ans,
    coalesce(surfaces_voisins.surface_m2, 0) as surface_15_ans_m2_15_km,
    coalesce(salaries.salaries_industrie, 0) as salaries_industrie,
    coalesce(salaries.salaries_logistique, 0) as salaries_logistique,
    coalesce(salaries_voisins.salaries_industrie, 0) as salaries_industrie_15_km,
    coalesce(salaries_voisins.salaries_logistique, 0) as salaries_logistique_15_km,
    population.millesime_population,
    population.population_15_ans_plus,
    -- Sans ligne : commune hors réseau Enedis (Strasbourg, Grenoble) ou sans entreprise, donc inconnu
    conso.annee as annee_consommation,
    conso.consommation_industrie_mwh,
    conso.consommation_tertiaire_mwh,
    distances.distance_route_km,
    distances.distance_fret_km
from communes as c
cross join fenetres as f
inner join distances using (code_insee_commune)
left join historique_commune as hc
    on hc.code_insee_commune = c.code_insee_commune and hc.annee_debut = f.annee_debut
left join historique_voisins as hv
    on hv.code_insee_commune = c.code_insee_commune and hv.annee_debut = f.annee_debut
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
left join cible
    on cible.code_insee_commune = c.code_insee_commune and cible.annee_debut = f.annee_debut
left join {{ ref('fct_conso_activite_commune') }} as conso
    on conso.code_insee_commune = c.code_insee_commune
    and conso.annee = f.annee_debut - 1
left join population
    on population.code_insee_commune = c.code_insee_commune
    and population.annee_debut = f.annee_debut
