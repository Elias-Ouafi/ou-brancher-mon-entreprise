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

-- Le voisinage se vérifie à partir des colonnes de la commune, elles-mêmes contrôlées ci-dessous
attendu_voisins as (
    select
        a.code_commune as code_insee_commune,
        v.annee_debut,
        sum(v.grands_permis_4_ans) as grands_4,
        sum(v.petits_permis_4_ans) as petits_4,
        sum(v.grands_permis_7_ans) as grands_7,
        sum(v.petits_permis_7_ans) as petits_7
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
where t.millesime_population + 2 >= t.annee_debut
    or t.annee_consommation >= t.annee_debut
    {%- for taille in ['grands', 'petits'] %}
    or t.{{ taille }}_permis_4_ans <> coalesce(c.{{ taille }}_4, 0)
    or t.{{ taille }}_permis_7_ans <> coalesce(c.{{ taille }}_7, 0)
    or t.{{ taille }}_permis_4_ans_15_km <> coalesce(v.{{ taille }}_4, 0)
    or t.{{ taille }}_permis_7_ans_15_km <> coalesce(v.{{ taille }}_7, 0)
    {%- endfor %}
