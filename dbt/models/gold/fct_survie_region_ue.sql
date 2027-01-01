-- Part des entreprises créées dans la région encore actives trois ans après, face au pays de la
-- région seulement : d'un pays à l'autre, la mesure n'est pas comparable
with face_au_pays as (
    select
        *,
        max(part_active) filter (where region = pays)
            over (partition by pays, activite_nace) as taux_pays
    from {{ ref('survie_region_ue') }}
    qualify taux_pays is not null
),

-- Le pays avec les mêmes activités que la région : un écart ne vient pas de ce qu'on y crée
-- plus de restaurants
a_activites_egales as (
    select
        *,
        case
            when par_activite and activite_nace = 'B-S_X_O_S94'
                then
                    sum(nb_creations * taux_pays) filter (where activite_nace != 'B-S_X_O_S94')
                        over par_region
                    / sum(nb_creations) filter (where activite_nace != 'B-S_X_O_S94')
                        over par_region
            else taux_pays
        end as part_active_pays
    from face_au_pays
    where region != pays
    window par_region as (partition by pays, region)
),

mesures as (
    select
        region as code_region,
        libelle_region,
        pays as code_pays,
        case activite_nace
            when 'B-S_X_O_S94' then 'ensemble'
            when 'B-E' then 'industrie'
            when 'H' then 'logistique'
            when 'J' then 'data-center'
        end as activite,
        annee_creation,
        annee_constat,
        cast(nb_creations as integer) as nb_creations,
        cast(nb_actives_3_ans as integer) as nb_actives_3_ans,
        part_active,
        part_active_pays,
        recodee,
        par_activite as a_activites_egales,
        -- Vide sans effectifs (Suisse) : aucun écart ne s'y juge
        sqrt(part_active_pays * (1 - part_active_pays) / nb_creations) as erreur_type
    from a_activites_egales
    where activite is not null
        -- Même seuil que la survie française : en dessous, la part varie sans raison
        and coalesce(nb_creations, 100) >= 100
)

select
    * exclude (erreur_type),
    -- Deux erreurs types, comme pour la zone d'emploi
    case
        when erreur_type is null then null
        when part_active - part_active_pays > 2 * erreur_type then 'au-dessus'
        when part_active - part_active_pays < -2 * erreur_type then 'en dessous'
        else 'comparable'
    end as position_pays
from mesures
