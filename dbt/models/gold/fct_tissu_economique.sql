-- Part de chaque secteur dans la zone, face à la même part en France : dit ce qui y est surreprésenté
with totaux as (
    select * from {{ ref('tissu_economique') }} where code_secteur = '_T'
),

-- Un secteur absent d'une zone d'emploi garde une ligne à zéro : sa part française compte encore
tissu as (
    select * from {{ ref('tissu_economique') }}
    union all
    select
        totaux.maille,
        totaux.code_zone,
        secteurs.code_secteur,
        totaux.millesime,
        0 as nb_etablissements,
        0 as nb_salaries
    from totaux
    cross join {{ ref('dim_secteur_a17') }} as secteurs
    left join {{ ref('tissu_economique') }} as present
        on present.maille = totaux.maille
        and present.code_zone = totaux.code_zone
        and present.code_secteur = secteurs.code_secteur
    where totaux.maille = 'zone_emploi' and present.code_zone is null
),

parts as (
    select
        tissu.*,
        tissu.nb_salaries / nullif(totaux.nb_salaries, 0) as part_salaries
    from tissu
    inner join totaux
        on totaux.maille = tissu.maille
        and totaux.code_zone = tissu.code_zone
)

select
    parts.maille,
    parts.code_zone,
    parts.code_secteur,
    coalesce(secteurs.libelle_secteur, 'ensemble') as libelle_secteur,
    secteurs.activite,
    parts.millesime,
    parts.nb_etablissements,
    parts.nb_salaries,
    parts.part_salaries,
    france.part_salaries as part_salaries_france
from parts
left join {{ ref('dim_secteur_a17') }} as secteurs
    on secteurs.code_secteur = parts.code_secteur
left join parts as france
    on france.maille = 'france' and france.code_secteur = parts.code_secteur
