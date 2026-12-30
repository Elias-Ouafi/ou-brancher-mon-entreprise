select
    code_departement,
    cast(annee as integer) as annee,
    make_date(annee::integer, 1, 1) as jour_reference,
    part_mal_alimentes_pct
from {{ source('bronze', 'enedis_continuite_alimentation') }}
