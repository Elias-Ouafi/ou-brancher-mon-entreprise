select
    pays,
    gestionnaire,
    poste_id,
    poste,
    periode,
    tension,
    code_commune,
    contrainte,
    latitude,
    longitude,
    puissance_mva
from {{ source('bronze', 'puissance_postes_ue') }}
-- Un poste retiré de la dernière parution resterait sinon en base avec son ancienne puissance
qualify periode = max(periode) over (partition by gestionnaire)
