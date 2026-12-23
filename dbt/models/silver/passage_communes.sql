-- Code de commune disparu → code en vigueur, en suivant les fusions successives
with recursive communes as (
    select code_commune from {{ source('bronze', 'communes_centres') }}
),

-- Une commune a pu fusionner, être rétablie, puis fusionner ailleurs : le dernier mouvement compte
mouvements as (
    select
        code_avant,
        arg_max(code_apres, date_effet) as code_apres
    from {{ source('bronze', 'mouvements_communes') }}
    group by code_avant
),

chaine as (
    select code_avant as code_ancien, code_apres as code_courant, 1 as rang
    from mouvements
    where code_avant not in (select code_commune from communes)
    union all
    select chaine.code_ancien, mouvements.code_apres, chaine.rang + 1
    from chaine
    inner join mouvements on mouvements.code_avant = chaine.code_courant
    where chaine.code_courant not in (select code_commune from communes)
        and chaine.rang < 10
)

select code_ancien, code_courant as code_insee_commune
from chaine
where code_courant in (select code_commune from communes)
