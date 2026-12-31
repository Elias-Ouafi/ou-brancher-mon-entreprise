select
    commune.pays,
    commune.code_commune,
    cast(commune.annee as integer) as annee,
    commune.population_reference,
    cast(commune.nb_diplomes as integer) as nb_diplomes,
    commune.nb_diplomes / commune.nb_habitants as part_diplomes,
    pays.nb_diplomes / pays.nb_habitants as part_diplomes_pays
from {{ source('bronze', 'diplomes_commune_ue') }} as commune
inner join {{ source('bronze', 'diplomes_commune_ue') }} as pays
    on pays.pays = commune.pays and pays.code_commune = commune.pays
where commune.code_commune != commune.pays and commune.nb_habitants > 0
