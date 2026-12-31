-- Part des entreprises créées dans la région encore actives trois ans après, dernière génération
-- publiée, face au pays de la région seulement : d'un pays à l'autre, la mesure n'est pas comparable
with effectifs as (
    select
        coalesce(pays_bas.code_2024, survie.region) as region,
        cast(survie.annee as integer) as annee,
        survie.activite_nace,
        survie.indicateur,
        survie.nb_entreprises,
        pays_bas.code_2024 is not null as recodee
    from {{ source('bronze', 'eurostat_bd_hgnace_r') }} as survie
    left join {{ ref('regions_pays_bas') }} as pays_bas
        on pays_bas.code_2021 = survie.region and pays_bas.code_2024 != pays_bas.code_2021
),

generations as (
    select
        survivantes.region,
        left(survivantes.region, 2) as code_pays,
        survivantes.activite_nace,
        survivantes.annee as annee_constat,
        creees.annee as annee_creation,
        creees.nb_entreprises as nb_creations,
        survivantes.nb_entreprises as nb_actives_3_ans,
        creees.recodee
    from effectifs as survivantes
    inner join effectifs as creees
        on creees.region = survivantes.region
        and creees.activite_nace = survivantes.activite_nace
        and creees.annee = survivantes.annee - 3
        and creees.indicateur = 'ENT_BRTH_NR'
    where survivantes.indicateur = 'ENT_SRVL_Y3_NR' and creees.nb_entreprises > 0
    qualify survivantes.annee = max(survivantes.annee) over (partition by code_pays)
),

par_activite as (
    select
        regions.*,
        pays.nb_actives_3_ans / pays.nb_creations as taux_pays
    from generations as regions
    inner join generations as pays
        on pays.region = regions.code_pays and pays.activite_nace = regions.activite_nace
    where len(regions.region) = 5
),

-- Le pays avec les mêmes activités que la région : un écart ne vient pas de ce qu'on y crée
-- plus de restaurants
attendus as (
    select region, sum(nb_creations * taux_pays) / sum(nb_creations) as taux_pays
    from par_activite
    where activite_nace != 'B-S_X_O_S94'
    group by region
),

activites as (
    select
        par_activite.* exclude (taux_pays),
        case par_activite.activite_nace
            when 'B-S_X_O_S94' then 'ensemble'
            when 'B-E' then 'industrie'
            when 'H' then 'logistique'
            when 'J' then 'data-center'
        end as activite,
        case
            when par_activite.activite_nace = 'B-S_X_O_S94' then attendus.taux_pays
            else par_activite.taux_pays
        end as part_active_pays
    from par_activite
    left join attendus using (region)
),

libelles as (
    select region, arg_max(libelle_region, annee) as libelle_region
    from {{ source('bronze', 'eurostat_bd_hgnace_r') }}
    group by region
),

mesures as (
    select
        activites.region as code_region,
        libelles.libelle_region,
        activites.code_pays,
        activites.activite,
        activites.annee_creation,
        activites.annee_constat,
        cast(activites.nb_creations as integer) as nb_creations,
        cast(activites.nb_actives_3_ans as integer) as nb_actives_3_ans,
        activites.nb_actives_3_ans / activites.nb_creations as part_active,
        activites.part_active_pays,
        activites.recodee,
        sqrt(
            activites.part_active_pays * (1 - activites.part_active_pays) / activites.nb_creations
        ) as erreur_type
    from activites
    inner join libelles using (region)
    -- Même seuil que la survie française : en dessous, la part varie sans raison
    where activites.activite is not null and activites.nb_creations >= 100
)

select
    * exclude (erreur_type),
    -- Deux erreurs types, comme pour la zone d'emploi
    case
        when part_active - part_active_pays > 2 * erreur_type then 'au-dessus'
        when part_active - part_active_pays < -2 * erreur_type then 'en dessous'
        else 'comparable'
    end as position_pays
from mesures
