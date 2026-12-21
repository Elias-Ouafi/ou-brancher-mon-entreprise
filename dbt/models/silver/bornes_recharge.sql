-- Dernier chargement seulement : une borne retirée resterait sinon au bronze
select
    site_id,
    code_insee_commune,
    cast(nb_pdc as integer) as nb_pdc,
    cast(nb_pdc_rapides as integer) as nb_pdc_rapides,
    puissance_kw,
    latitude,
    longitude
from {{ source('bronze', 'bornes_recharge') }}
qualify ingested_at_utc = max(ingested_at_utc) over ()
