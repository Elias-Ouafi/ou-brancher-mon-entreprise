-- `rang` numérote les périodes sans trou ; `nb_periodes` dit combien en font une année : deux
-- semestres chez Eurostat, quatre trimestres au Royaume-Uni, un tarif annuel en Suisse.
-- Eurostat écrit 0 un prix de tranche non publié
select
    pays as code_eurostat,
    tranche,
    semestre as periode,
    cast(left(semestre, 4) as integer) * 2 + cast(right(semestre, 1) as integer) as rang,
    2 as nb_periodes,
    prix_eur_kwh
from {{ source('bronze', 'eurostat_nrg_pc_205_ue') }}
where fiscalite = 'X_VAT' and prix_eur_kwh > 0
union all
select
    pays as code_eurostat,
    tranche,
    periode,
    case
        when periode like '%-T%'
            then cast(left(periode, 4) as integer) * 4 + cast(right(periode, 1) as integer)
        else cast(periode as integer)
    end as rang,
    case when periode like '%-T%' then 4 else 1 end as nb_periodes,
    prix_monnaie_kwh / monnaie_par_eur as prix_eur_kwh
from {{ source('bronze', 'prix_hors_ue') }}
