select
    code_departement,
    code_metier,
    libelle_metier,
    annee,
    make_date(annee::integer, 1, 1) as jour_reference,
    projets,
    projets_difficiles,
    nb_bassins,
    nb_bassins_secrets
from {{ source('bronze', 'recrutements_bmo') }}
