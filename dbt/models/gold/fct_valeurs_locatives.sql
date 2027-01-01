select
    *,
    -- Royaume-Uni seulement, et sans l'Écosse ni l'Irlande du Nord : en Irlande, la date
    -- d'évaluation change d'un conseil à l'autre, rien ne se compare
    max(valeur_m2_an) filter (where code_zone = pays)
        over (partition by pays, type_local) as valeur_m2_an_pays
from {{ ref('valeurs_locatives') }}
qualify code_zone != pays
