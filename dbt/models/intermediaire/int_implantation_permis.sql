{%- set premiere_annee_sitadel = 2013 %}

with permis as (
    select
        code_insee_commune,
        annee,
        nb_grands_permis,
        nb_permis - nb_grands_permis as nb_petits_permis
    from {{ ref('fct_permis_activite_commune') }}
),

permis_voisins as (
    select
        voisinage.code_insee_commune,
        permis.annee,
        sum(permis.nb_grands_permis) as nb_grands_permis,
        sum(permis.nb_petits_permis) as nb_petits_permis
    from {{ ref('int_implantation_voisinage') }} as voisinage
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
    inner join {{ ref('int_implantation_fenetres') }} as f on p.annee < f.annee_debut
    group by p.code_insee_commune, f.annee_debut
){{ ',' if not loop.last }}

{% endfor -%}
select
    c.code_insee_commune,
    f.annee_debut
    {%- for table, suffixe in [('hc', ''), ('hv', '_15_km')] %},
    coalesce({{ table }}.grands_permis_4_ans{{ suffixe }}, 0) as grands_permis_4_ans{{ suffixe }},
    coalesce({{ table }}.petits_permis_4_ans{{ suffixe }}, 0) as petits_permis_4_ans{{ suffixe }},
    -- Sitadel commence en 2013 : sept ans de recul n'existent pas pour la première fenêtre
    case when f.annee_debut - 7 >= {{ premiere_annee_sitadel }}
        then coalesce({{ table }}.grands_permis_7_ans{{ suffixe }}, 0) end as grands_permis_7_ans{{ suffixe }},
    case when f.annee_debut - 7 >= {{ premiere_annee_sitadel }}
        then coalesce({{ table }}.petits_permis_7_ans{{ suffixe }}, 0) end as petits_permis_7_ans{{ suffixe }}
    {%- endfor %}
from {{ ref('int_implantation_communes') }} as c
-- Pas de `cross join` : DuckDB relit mal une vue où il précède un `left join`
inner join {{ ref('int_implantation_fenetres') }} as f on true
left join historique_commune as hc
    on hc.code_insee_commune = c.code_insee_commune and hc.annee_debut = f.annee_debut
left join historique_voisins as hv
    on hv.code_insee_commune = c.code_insee_commune and hv.annee_debut = f.annee_debut
