select distinct
    num_risque,
    libelle_risque,
    famille
from {{ ref('risques_gaspar') }}
