{%- set rayon_km = 15 %}

-- La commune elle-même est exclue de son voisinage
select
    c.code_insee_commune,
    v.code_insee_commune as code_voisine
from {{ ref('int_implantation_communes') }} as c
inner join {{ ref('int_implantation_communes') }} as v
    on v.latitude between c.latitude - {{ rayon_km }} / 111.0 and c.latitude + {{ rayon_km }} / 111.0
    and v.code_insee_commune <> c.code_insee_commune
    and {{ distance_km('c.latitude', 'c.longitude', 'v.latitude', 'v.longitude') }} <= {{ rayon_km }}
