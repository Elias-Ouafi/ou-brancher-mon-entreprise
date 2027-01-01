select
    pays,
    code_zone,
    type_local,
    cast(date_valeur as date) as date_valeur,
    cast(nb_locaux as integer) as nb_locaux,
    valeur_m2_an
from {{ source('bronze', 'valeurs_locatives') }}
