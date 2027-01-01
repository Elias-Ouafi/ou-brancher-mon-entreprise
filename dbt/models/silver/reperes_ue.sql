select
    pays,
    critere,
    code_zone,
    zone,
    periode,
    valeur,
    cast(nb_observations as integer) as nb_observations
from {{ source('bronze', 'reperes_ue') }}
-- Une zone sortie des parutions resterait sinon en base. Un an de marge : un trimestre sans assez
-- de ventes garde le prix du précédent
qualify cast(left(periode, 4) as integer)
    >= max(cast(left(periode, 4) as integer)) over (partition by pays, critere) - 1
