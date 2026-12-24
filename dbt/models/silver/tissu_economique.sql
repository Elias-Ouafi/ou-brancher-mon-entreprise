-- Communes ramenées au code en vigueur ; une fusion somme ses anciennes communes
select
    tissu.maille,
    coalesce(passage.code_insee_commune, tissu.code_zone) as code_zone,
    tissu.code_secteur,
    max(tissu.millesime) as millesime,
    sum(tissu.nb_etablissements)::integer as nb_etablissements,
    sum(tissu.nb_salaries)::integer as nb_salaries
from {{ source('bronze', 'tissu_economique') }} as tissu
left join {{ ref('passage_communes') }} as passage
    on tissu.maille = 'commune' and passage.code_ancien = tissu.code_zone
-- Un millésime plus récent remplace tout : un secteur disparu ne doit pas survivre au MERGE
where tissu.millesime = (select max(millesime) from {{ source('bronze', 'tissu_economique') }})
group by all
