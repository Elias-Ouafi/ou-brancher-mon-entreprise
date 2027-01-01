-- Moyenne de la dernière année publiée, comme pour la France
with derniere_annee as (
    select *
    from {{ ref('prix_electricite_pays') }}
    qualify rang > max(rang) over (partition by code_eurostat, tranche) - nb_periodes
),

reference as (
    select
        code_eurostat,
        tranche,
        avg(prix_eur_kwh) as prix_reference_eur_kwh,
        min(periode) as premier_semestre_reference,
        max(periode) as dernier_semestre
    from derniere_annee
    group by all
),

carbone as (
    select
        iso3,
        arg_max(intensite_g_co2e_kwh, annee) as intensite_g_co2e_kwh,
        max(annee) as annee_carbone
    from {{ ref('carbone_pays') }}
    group by all
)

select
    pays.code_eurostat,
    pays.iso2,
    pays.iso3,
    pays.pays,
    tranches.code as code_tranche,
    tranches.libelle as libelle_tranche,
    tranches.conso_min_mwh,
    tranches.conso_max_mwh,
    reference.prix_reference_eur_kwh,
    reference.premier_semestre_reference,
    reference.dernier_semestre,
    carbone.intensite_g_co2e_kwh,
    carbone.annee_carbone
from {{ ref('dim_pays_ue') }} as pays
cross join {{ ref('tranches_eurostat') }} as tranches
left join reference
    on reference.code_eurostat = pays.code_eurostat and reference.tranche = tranches.tranche
left join carbone on carbone.iso3 = pays.iso3
