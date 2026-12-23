select
    code_insee_commune,
    annee,
    {{ code_departement('code_insee_commune') }} as code_departement,
    coalesce(sum(consommation_mwh) filter (where grand_secteur = 'INDUSTRIE'), 0)
        as consommation_industrie_mwh,
    coalesce(sum(consommation_mwh) filter (where grand_secteur = 'TERTIAIRE'), 0)
        as consommation_tertiaire_mwh,
    sum(consommation_mwh) as consommation_mwh,
    sum(nb_sites)::integer as nb_sites
from {{ ref('conso_secteurs_commune') }}
group by code_insee_commune, annee
