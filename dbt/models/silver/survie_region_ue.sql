-- Dernière génération suivie trois ans dans chaque pays ; `region` égale à `pays` : le pays entier
with eurostat as (
    select
        coalesce(pays_bas.code_2024, survie.region) as region,
        pays_bas.code_2024 is not null as recodee,
        survie.activite_nace,
        survie.indicateur,
        cast(survie.annee as integer) as annee,
        survie.nb_entreprises,
        survie.libelle_region
    from {{ source('bronze', 'eurostat_bd_hgnace_r') }} as survie
    left join {{ ref('regions_pays_bas') }} as pays_bas
        on pays_bas.code_2021 = survie.region and pays_bas.code_2024 != pays_bas.code_2021
),

libelles as (
    -- Le libellé du code en vigueur, pas celui du code qu'il remplace
    select region, arg_max(libelle_region, annee) as libelle_region
    from eurostat
    where not recodee
    group by region
)

select
    left(survivantes.region, 2) as pays,
    survivantes.region,
    libelles.libelle_region,
    survivantes.activite_nace,
    creees.annee as annee_creation,
    survivantes.annee as annee_constat,
    creees.nb_entreprises as nb_creations,
    survivantes.nb_entreprises as nb_actives_3_ans,
    survivantes.nb_entreprises / creees.nb_entreprises as part_active,
    creees.recodee,
    true as par_activite
from eurostat as survivantes
inner join eurostat as creees
    on creees.region = survivantes.region
    and creees.activite_nace = survivantes.activite_nace
    and creees.annee = survivantes.annee - 3
    and creees.indicateur = 'ENT_BRTH_NR'
inner join libelles on libelles.region = survivantes.region
where survivantes.indicateur = 'ENT_SRVL_Y3_NR'
    and creees.nb_entreprises > 0
    and length(survivantes.region) in (2, 5)
qualify survivantes.annee = max(survivantes.annee) over (partition by left(survivantes.region, 2))
union all
-- Royaume-Uni et Suisse : toutes activités seulement, et des taux sans effectifs en Suisse
select
    pays,
    region,
    libelle_region,
    'B-S_X_O_S94' as activite_nace,
    cast(annee_creation as integer) as annee_creation,
    cast(annee_constat as integer) as annee_constat,
    nb_creations,
    round(nb_creations * part_active) as nb_actives_3_ans,
    part_active,
    false as recodee,
    false as par_activite
from {{ source('bronze', 'survie_nationale') }}
qualify annee_creation = max(annee_creation) over (partition by pays)
