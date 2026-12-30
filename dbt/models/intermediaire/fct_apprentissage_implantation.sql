-- Une ligne par commune continentale et par fenêtre de 3 ans : la cible, et ce qui était connu avant
with cible as (
    select
        permis.code_insee_commune,
        fenetres.annee_debut,
        sum(permis.nb_grands_permis)::integer as nb_grands_permis_fenetre
    from {{ ref('fct_permis_activite_commune') }} as permis
    inner join {{ ref('int_implantation_fenetres') }} as fenetres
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
    inner join {{ ref('int_implantation_fenetres') }} as f on p.millesime::integer + 2 < f.annee_debut
    group by p.code_commune, f.annee_debut
)

select
    permis.code_insee_commune,
    c.code_departement,
    permis.annee_debut,
    coalesce(cible.nb_grands_permis_fenetre, 0) as nb_grands_permis_fenetre,
    coalesce(cible.nb_grands_permis_fenetre, 0) > 0 as est_positive,
    permis.* exclude (code_insee_commune, annee_debut),
    activite.* exclude (code_insee_commune, annee_debut),
    population.millesime_population,
    population.population_15_ans_plus,
    -- Sans ligne : commune hors réseau Enedis (Strasbourg, Grenoble) ou sans entreprise, donc inconnu
    conso.annee as annee_consommation,
    conso.consommation_industrie_mwh,
    conso.consommation_tertiaire_mwh,
    distances.distance_route_km,
    distances.distance_fret_km
from {{ ref('int_implantation_permis') }} as permis
inner join {{ ref('int_implantation_activite') }} as activite
    on activite.code_insee_commune = permis.code_insee_commune
    and activite.annee_debut = permis.annee_debut
inner join {{ ref('int_implantation_communes') }} as c
    on c.code_insee_commune = permis.code_insee_commune
inner join {{ ref('int_implantation_distances') }} as distances
    on distances.code_insee_commune = permis.code_insee_commune
left join cible
    on cible.code_insee_commune = permis.code_insee_commune
    and cible.annee_debut = permis.annee_debut
left join {{ ref('fct_conso_activite_commune') }} as conso
    on conso.code_insee_commune = permis.code_insee_commune
    and conso.annee = permis.annee_debut - 1
left join population
    on population.code_insee_commune = permis.code_insee_commune
    and population.annee_debut = permis.annee_debut
