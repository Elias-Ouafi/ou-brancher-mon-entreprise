-- Corse et outre-mer : réseaux insulaires, hors champ du modèle
select
    code_commune as code_insee_commune,
    {{ code_departement('code_commune') }} as code_departement,
    latitude,
    longitude
from {{ source('bronze', 'communes_centres') }}
where left(code_commune, 2) not in ('2A', '2B', '97', '98')
