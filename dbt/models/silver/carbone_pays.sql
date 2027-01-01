select
    iso3,
    cast(annee as integer) as annee,
    intensite_g_co2e_kwh
from {{ source('bronze', 'ember_intensite_carbone') }}
