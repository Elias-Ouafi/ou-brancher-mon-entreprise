select
    code_commune as code_insee_commune,
    make_date(millesime::integer, 1, 1) as jour_reference,
    nb_superieur,
    nb_cap_bep + nb_bac as nb_cap_bep_bac,
    nb_15_ans_plus
from {{ source('bronze', 'diplomes_commune') }}
