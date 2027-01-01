-- Recompte depuis les ouvertures datées, sans passer par le gold : une variable du lieu ne doit rien
-- devoir à une cohorte dont les trois ans ne sont pas finis au 1er janvier de l'ouverture
with ouvertures as (
    select o.*, zone.code_zone_emploi
    from {{ ref('ouvertures_sirene') }} as o
    inner join {{ ref('zone_emploi_commune') }} as zone using (code_insee_commune)
),

zones as (
    select distinct cohorte, code_zone_emploi, ouvertures_zone_3_ans, ecart_zone
    from {{ ref('fct_apprentissage_survie') }}
),

lignes as (
    select z.*, o.* exclude (code_zone_emploi)
    from zones as z
    left join ouvertures as o
        on o.code_zone_emploi = z.code_zone_emploi
        -- Fin des trois ans, au plus tard le 31 décembre d'avant l'ouverture
        and make_date(o.annee + 3, 12, 31) < make_date(z.cohorte, 1, 1)
        and o.annee >= z.cohorte - 6
),

taux as (
    select
        t.cohorte,
        o.type_ouverture,
        o.code_naf2,
        sum(o.nb_ouvertures) as nb,
        sum(o.nb_actives_3_ans) as actives,
        sum(sum(o.nb_actives_3_ans)) over (partition by t.cohorte, o.type_ouverture)
        / sum(sum(o.nb_ouvertures)) over (partition by t.cohorte, o.type_ouverture) as taux_type
    from (select distinct cohorte from zones) as t
    inner join ouvertures as o
        on make_date(o.annee + 3, 12, 31) < make_date(t.cohorte, 1, 1) and o.annee >= t.cohorte - 6
    group by t.cohorte, o.type_ouverture, o.code_naf2
),

attendu as (
    select
        l.cohorte,
        l.code_zone_emploi,
        any_value(l.ecart_zone) as ecart_zone,
        coalesce(
            sum(l.nb_actives_3_ans - l.nb_ouvertures * (t.actives + 150 * t.taux_type) / (t.nb + 150))
            / (sum(l.nb_ouvertures) + 150),
            0
        ) as attendu
    from lignes as l
    left join taux as t using (cohorte, type_ouverture, code_naf2)
    group by all
),

-- L'écart du code complet, recompté sur les mêmes cohortes closes
activites as (
    select
        t.cohorte,
        t.type_ouverture,
        o.code_naf,
        -ln((sum(o.nb_ouvertures - o.nb_actives_3_ans) + 20)
            / (sum(o.nb_ouvertures * (1 - (t.actives + 150 * t.taux_type) / (t.nb + 150))) + 20))
            as attendu
    from taux as t
    inner join ouvertures as o
        on o.type_ouverture = t.type_ouverture
        and o.code_naf2 = t.code_naf2
        and make_date(o.annee + 3, 12, 31) < make_date(t.cohorte, 1, 1)
        and o.annee >= t.cohorte - 6
    group by all
),

recentes as (
    select
        z.cohorte,
        z.code_zone_emploi,
        z.ouvertures_zone_3_ans,
        coalesce(sum(o.nb_ouvertures), 0) as attendu
    from zones as z
    left join ouvertures as o
        on o.code_zone_emploi = z.code_zone_emploi
        and o.annee < z.cohorte
        and o.annee >= z.cohorte - 3
    group by all
)

select cohorte, code_zone_emploi, 'survie passée' as fuite
from attendu
where abs(ecart_zone - attendu) > 1e-9
union all
select f.cohorte, f.code_zone_emploi, 'activité'
from {{ ref('fct_apprentissage_survie') }} as f
left join activites as a using (cohorte, type_ouverture, code_naf)
where abs(f.ecart_activite - coalesce(a.attendu, 0)) > 1e-9
union all
select cohorte, code_zone_emploi, 'ouvertures récentes'
from recentes
where ouvertures_zone_3_ans <> attendu
union all
select cohorte, code_zone_emploi, 'dernière cohorte'
from {{ ref('fct_apprentissage_survie') }}
where derniere_cohorte_connue + 3 >= cohorte
