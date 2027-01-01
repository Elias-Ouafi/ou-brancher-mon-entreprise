-- `code_reference` : la ligne à laquelle la commune se compare. L'Irlande du Nord, un recensement,
-- se compare à elle-même et non à l'enquête du reste du Royaume-Uni
select
    pays,
    code_commune,
    case
        when code_commune like 'N09%' or code_commune = 'N92000002' then 'N92000002' else pays
    end as code_reference,
    cast(annee as integer) as annee,
    population_reference,
    -- Le Portugal ne publie qu'une part, rangée pour 100 habitants
    case when pays != 'PT' then cast(round(nb_diplomes) as integer) end as nb_diplomes,
    nb_diplomes / nb_habitants as part_diplomes
from {{ source('bronze', 'diplomes_commune_ue') }}
where nb_habitants > 0
-- Une commune absente du dernier millésime resterait sinon en base, face à un pays plus récent
qualify annee = max(annee) over (partition by pays, code_reference)
