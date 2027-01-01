select
    pays,
    code_commune,
    annee,
    population_reference,
    nb_diplomes,
    part_diplomes,
    max(part_diplomes) filter (where code_commune = code_reference)
        over (partition by pays, code_reference) as part_diplomes_pays
from {{ ref('diplomes_commune_ue') }}
qualify code_commune != code_reference and part_diplomes_pays is not null
