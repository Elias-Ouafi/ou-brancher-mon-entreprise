-- Recompte depuis les permis datés, sans passer par les années du gold : aucune variable ne doit
-- voir un permis délivré dès le premier jour de la fenêtre, ni un recensement qui la touche
with permis as (
    select
        code_insee_commune,
        date_autorisation,
        surface_activite_m2 >= {{ var('permis_grand_m2', 5000) }} as est_grand
    from {{ ref('permis_activite') }}
    where etat <> 'annulé'
        and surface_activite_m2 >= {{ var('permis_surface_min_m2', 500) }}
),

table_apprentissage as (
    select * from {{ ref('fct_apprentissage_implantation') }}
),

communes as (
    select code_commune, latitude, longitude from {{ source('bronze', 'communes_centres') }}
),

attendu_commune as (
    select
        t.code_insee_commune,
        t.annee_debut,
        {%- for duree in [4, 7] %}
        count(*) filter (
            where p.est_grand and p.date_autorisation >= make_date(t.annee_debut - {{ duree }}, 1, 1)
        ) as grands_{{ duree }},
        count(*) filter (
            where not p.est_grand and p.date_autorisation >= make_date(t.annee_debut - {{ duree }}, 1, 1)
        ) as petits_{{ duree }}{{ "," if not loop.last }}
        {%- endfor %}
    from table_apprentissage as t
    inner join permis as p
        on p.code_insee_commune = t.code_insee_commune
        and p.date_autorisation < make_date(t.annee_debut, 1, 1)
    group by t.code_insee_commune, t.annee_debut
),

attendu_surfaces as (
    select
        t.code_insee_commune,
        t.annee_debut,
        sum(s.surface_activite_m2) as surface_m2,
        count(*) filter (where s.surface_activite_m2 >= {{ var('permis_grand_m2', 5000) }}) as grandes_annees
    from table_apprentissage as t
    inner join {{ ref('surfaces_activite_commune') }} as s
        on s.code_insee_commune = t.code_insee_commune
        and s.annee < t.annee_debut
        and s.annee >= t.annee_debut - 15
    group by t.code_insee_commune, t.annee_debut
),

-- Le voisinage se vérifie à partir des colonnes de la commune, elles-mêmes contrôlées ci-dessous
attendu_voisins as (
    select
        a.code_commune as code_insee_commune,
        v.annee_debut,
        sum(v.grands_permis_4_ans) as grands_4,
        sum(v.petits_permis_4_ans) as petits_4,
        sum(v.grands_permis_7_ans) as grands_7,
        sum(v.petits_permis_7_ans) as petits_7,
        sum(v.surface_15_ans_m2) as surface_m2,
        sum(v.salaries_industrie) as industrie,
        sum(v.salaries_logistique) as logistique
    from communes as a
    inner join communes as b
        on b.latitude between a.latitude - 0.14 and a.latitude + 0.14
        and b.code_commune <> a.code_commune
        and {{ distance_km('a.latitude', 'a.longitude', 'b.latitude', 'b.longitude') }} <= 15
    inner join table_apprentissage as v on v.code_insee_commune = b.code_commune
    group by a.code_commune, v.annee_debut
)

select t.code_insee_commune, t.annee_debut
from table_apprentissage as t
left join attendu_commune as c using (code_insee_commune, annee_debut)
left join attendu_voisins as v using (code_insee_commune, annee_debut)
left join attendu_surfaces as s using (code_insee_commune, annee_debut)
left join {{ ref('salaries_activite_commune') }} as e
    on e.code_insee_commune = t.code_insee_commune and e.annee = t.annee_debut - 1
where t.millesime_population + 2 >= t.annee_debut
    or t.annee_consommation >= t.annee_debut
    or abs(t.surface_15_ans_m2 - coalesce(s.surface_m2, 0)) > 1
    or t.grandes_annees_15_ans <> coalesce(s.grandes_annees, 0)
    or abs(t.surface_15_ans_m2_15_km - coalesce(v.surface_m2, 0)) > 1
    {%- for secteur in ['industrie', 'logistique'] %}
    or t.salaries_{{ secteur }} <> coalesce(e.salaries_{{ secteur }}, 0)
    or t.salaries_{{ secteur }}_15_km <> coalesce(v.{{ secteur }}, 0)
    {%- endfor %}
    {%- for taille in ['grands', 'petits'] %}
    or t.{{ taille }}_permis_4_ans <> coalesce(c.{{ taille }}_4, 0)
    or t.{{ taille }}_permis_7_ans <> coalesce(c.{{ taille }}_7, 0)
    or t.{{ taille }}_permis_4_ans_15_km <> coalesce(v.{{ taille }}_4, 0)
    or t.{{ taille }}_permis_7_ans_15_km <> coalesce(v.{{ taille }}_7, 0)
    {%- endfor %}
