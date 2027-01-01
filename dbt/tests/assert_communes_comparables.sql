-- Cinq à dix comparables par commune couverte, chacune dans une autre zone d'emploi que la commune
-- et que les autres
select c.code_insee_commune
from {{ ref('fct_communes_comparables') }} as c
inner join {{ ref('zone_emploi_commune') }} as zone using (code_insee_commune)
inner join {{ ref('zone_emploi_commune') }} as comparable
    on comparable.code_insee_commune = c.code_comparable
group by c.code_insee_commune
having count(*) not between 5 and 10
    or count(distinct comparable.code_zone_emploi) < count(*)
    or bool_or(c.code_comparable = c.code_insee_commune)
    or bool_or(comparable.code_zone_emploi = zone.code_zone_emploi)
