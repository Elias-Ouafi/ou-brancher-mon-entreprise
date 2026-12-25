-- Communes qui forment assez d'étudiants pour compter dans un bassin de recrutement
{%- set seuil = var('formation_seuil_etudiants', 3000) %}
{%- set seuil_zni = var('formation_seuil_zni_etudiants', 1000) %}

select
    e.code_insee_commune,
    c.nom as commune,
    territoire.code_departement,
    e.rentree,
    e.etudiants,
    e.universites,
    e.ecoles,
    e.lycees,
    c.latitude,
    c.longitude
from {{ ref('etudiants_commune') }} as e
inner join {{ source('bronze', 'communes_centres') }} as c
    on c.code_commune = e.code_insee_commune
-- Seuls les départements des cartes : les collectivités d'outre-mer n'y figurent pas
inner join {{ ref('fct_diagnostic_territoire') }} as territoire
    on territoire.code_departement = {{ code_departement('e.code_insee_commune') }}
where e.etudiants >= case when territoire.est_zni then {{ seuil_zni }} else {{ seuil }} end
