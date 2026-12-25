-- Dernière rentrée chargée : le bronze garde les précédentes
select
    code_commune as code_insee_commune,
    cast(rentree as integer) as rentree,
    universites,
    ecoles,
    lycees,
    universites + ecoles + lycees as etudiants
from {{ source('bronze', 'etudiants_commune') }}
where rentree = (select max(rentree) from {{ source('bronze', 'etudiants_commune') }})
