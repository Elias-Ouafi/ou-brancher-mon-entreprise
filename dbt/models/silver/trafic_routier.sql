select
    troncon_id,
    route,
    cast(annee as integer) as annee,
    cast(tmja as integer) as vehicules_par_jour,
    part_poids_lourds_pct,
    latitude_debut,
    longitude_debut,
    latitude_fin,
    longitude_fin
from {{ source('bronze', 'trafic_routier') }}
qualify ingested_at_utc = max(ingested_at_utc) over ()
