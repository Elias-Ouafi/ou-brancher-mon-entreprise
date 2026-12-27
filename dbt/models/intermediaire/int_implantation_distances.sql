-- Route et fret : état actuel seulement, sans historique publié ; le réseau bouge peu
select
    c.code_insee_commune,
    (
        select min({{ distance_segment_km(
            'c.latitude', 'c.longitude',
            'r.latitude_debut', 'r.longitude_debut', 'r.latitude_fin', 'r.longitude_fin'
        ) }})
        from {{ ref('fct_trafic_routier') }} as r
    ) as distance_route_km,
    (
        select min({{ distance_km('c.latitude', 'c.longitude', 'p.latitude', 'p.longitude') }})
        from {{ ref('fct_poles_fret') }} as p
    ) as distance_fret_km
from {{ ref('int_implantation_communes') }} as c
