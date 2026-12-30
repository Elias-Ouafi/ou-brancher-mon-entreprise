select
    cast(annee as integer) as annee,
    make_date(annee::integer, 1, 1) as jour_reference,
    code_commune as code_insee_commune,
    tri_des_adresses,
    lpad(code_iris, 9, '0') as code_iris,
    adresse,
    -- Clé de rapprochement avec l'adresse BAN, normalisée de la même façon côté Python
    case when adresse is not null then {{ normalise_libelle('adresse') }} end as adresse_normalisee,
    code_grand_secteur as grand_secteur,
    code_secteur_naf2 as code_naf2,
    cast(nombre_de_sites as integer) as nb_sites,
    consommation_annuelle_totale_de_ladresse_mwh as consommation_mwh
from {{ source('bronze', 'enedis_conso_entreprises_adresse') }}
