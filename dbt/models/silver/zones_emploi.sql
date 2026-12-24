select
    code_commune as code_insee_commune,
    code_zone_emploi,
    libelle_zone_emploi
from {{ source('bronze', 'zones_emploi') }}
