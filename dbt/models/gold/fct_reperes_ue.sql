select
    *,
    -- Sans moyenne nationale publiée, la commune médiane ; les codes de trois chiffres sont les
    -- districts autrichiens, qui la compteraient deux fois
    coalesce(
        max(valeur) filter (where code_zone = pays) over par_critere,
        median(valeur) filter (where length(code_zone) > 3) over par_critere
    ) as valeur_reference,
    count(*) filter (where code_zone = pays) over par_critere > 0 as reference_nationale
from {{ ref('reperes_ue') }}
window par_critere as (partition by pays, critere)
qualify code_zone != pays
