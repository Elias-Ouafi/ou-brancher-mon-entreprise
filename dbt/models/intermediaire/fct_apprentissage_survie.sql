{#- Lissage : un taux calculé sur peu d'ouvertures est ramené vers la moyenne. 150 ouvertures valent
    un écart-type de 3 points entre lieux ; fixé avant tout essai, jamais réglé -#}
{%- set lissage = 150 %}
{#- Le même lissage compté en fermetures : 150 ouvertures en donnent une vingtaine -#}
{%- set lissage_fermetures = 20 %}
{%- set premiere_cohorte = 2014 %}

-- Une ligne par commune, code d'activité, type et année d'ouverture : combien ont survécu, et ce
-- qu'on savait du lieu au 1er janvier de cette année
with ouvertures as (
    select o.*, zone.code_zone_emploi
    from {{ ref('ouvertures_sirene') }} as o
    inner join {{ ref('zone_emploi_commune') }} as zone using (code_insee_commune)
),

cohortes as (
    select distinct annee as cohorte from ouvertures where annee >= {{ premiere_cohorte }}
),

-- Survie passée : trois cohortes dont les trois ans finissent avant l'ouverture
passe as (
    select c.cohorte, o.*
    from ouvertures as o
    inner join cohortes as c on o.annee between c.cohorte - 6 and c.cohorte - 4
),

taux_type as (
    select cohorte, type_ouverture, sum(nb_actives_3_ans) / sum(nb_ouvertures) as taux
    from passe
    group by all
),

taux_secteur as (
    select
        p.cohorte,
        p.type_ouverture,
        p.code_naf2,
        (sum(p.nb_actives_3_ans) + {{ lissage }} * any_value(t.taux))
        / (sum(p.nb_ouvertures) + {{ lissage }}) as taux
    from passe as p
    inner join taux_type as t using (cohorte, type_ouverture)
    group by p.cohorte, p.type_ouverture, p.code_naf2
),

-- Écart entre la survie observée et celle qu'aurait eue la France avec les mêmes activités
ecarts as (
    select
        p.*,
        p.nb_actives_3_ans - p.nb_ouvertures * t.taux as ecart,
        p.nb_ouvertures * (1 - t.taux) as fermetures_attendues
    from passe as p
    inner join taux_secteur as t using (cohorte, type_ouverture, code_naf2)
),

-- Une division réunit des métiers très inégaux (restaurant et traiteur) : le code complet dit
-- lesquels ferment plus que leur division. En rapport de fermetures, positif quand on ferme moins
ecart_activite as (
    select
        cohorte,
        type_ouverture,
        code_naf,
        -ln((sum(nb_ouvertures - nb_actives_3_ans) + {{ lissage_fermetures }})
            / (sum(fermetures_attendues) + {{ lissage_fermetures }})) as ecart
    from ecarts
    group by all
),

ecart_zone as (
    select
        cohorte,
        code_zone_emploi,
        sum(ecart) / (sum(nb_ouvertures) + {{ lissage }}) as ecart,
        sum(nb_ouvertures) as nb
    from ecarts
    group by all
),

ecart_zone_secteur as (
    select
        e.cohorte,
        e.code_zone_emploi,
        e.code_naf2,
        sum(e.ecart - e.nb_ouvertures * z.ecart) / (sum(e.nb_ouvertures) + {{ lissage }}) as ecart
    from ecarts as e
    inner join ecart_zone as z using (cohorte, code_zone_emploi)
    group by all
),

ecart_commune as (
    select
        e.cohorte,
        e.code_insee_commune,
        sum(e.ecart - e.nb_ouvertures * z.ecart) / (sum(e.nb_ouvertures) + {{ lissage }}) as ecart
    from ecarts as e
    inner join ecart_zone as z using (cohorte, code_zone_emploi)
    group by all
),

-- Dynamique récente : le nombre d'ouvertures se connaît tout de suite, leur survie non
recentes as (
    select c.cohorte, o.*
    from ouvertures as o
    inner join cohortes as c on o.annee between c.cohorte - 3 and c.cohorte - 1
),

recentes_commune as (
    select cohorte, code_insee_commune, sum(nb_ouvertures) as nb from recentes group by all
),

recentes_zone as (
    select cohorte, code_zone_emploi, sum(nb_ouvertures) as nb from recentes group by all
),

recentes_zone_secteur as (
    select cohorte, code_zone_emploi, code_naf2, sum(nb_ouvertures) as nb
    from recentes
    group by all
),

part_secteur as (
    select
        cohorte,
        code_naf2,
        sum(nb_ouvertures) / sum(sum(nb_ouvertures)) over (partition by cohorte) as part
    from recentes
    group by cohorte, code_naf2
),

surfaces as (
    select s.code_insee_commune, c.cohorte, sum(s.surface_activite_m2) as surface_m2
    from {{ ref('surfaces_activite_commune') }} as s
    inner join cohortes as c on s.annee between c.cohorte - 5 and c.cohorte - 1
    group by all
)

select
    o.annee as cohorte,
    o.code_insee_commune,
    {{ code_departement('o.code_insee_commune') }} as code_departement,
    o.code_zone_emploi,
    o.code_naf,
    o.code_naf2,
    o.type_ouverture,
    o.nb_ouvertures,
    o.nb_actives_3_ans,
    o.annee - 4 as derniere_cohorte_connue,
    coalesce(ts.taux, tt.taux) as taux_secteur,
    coalesce(ea.ecart, 0) as ecart_activite,
    coalesce(ez.ecart, 0) as ecart_zone,
    coalesce(ezs.ecart, 0) as ecart_zone_secteur,
    coalesce(ec.ecart, 0) as ecart_commune,
    coalesce(rz.nb, 0) as ouvertures_zone_3_ans,
    coalesce(rc.nb, 0) as ouvertures_commune_3_ans,
    ln((coalesce(rz.nb, 0) + {{ lissage }}) / (coalesce(ez.nb, 0) + {{ lissage }}))
        as evolution_ouvertures_zone,
    coalesce(
        ln((coalesce(rzs.nb, 0) + {{ lissage }} * ps.part)
            / ((coalesce(rz.nb, 0) + {{ lissage }}) * ps.part)),
        0
    ) as specialisation_zone,
    coalesce(e.salaries_industrie, 0) as salaries_industrie,
    coalesce(e.salaries_logistique, 0) as salaries_logistique,
    coalesce(s.surface_m2, 0) as surface_activite_5_ans_m2,
    -- Sans ligne : commune hors réseau Enedis ou sans entreprise, donc inconnu
    conso.consommation_industrie_mwh,
    conso.consommation_tertiaire_mwh
from ouvertures as o
inner join cohortes as c on c.cohorte = o.annee
inner join taux_type as tt on tt.cohorte = o.annee and tt.type_ouverture = o.type_ouverture
left join taux_secteur as ts
    on ts.cohorte = o.annee
    and ts.type_ouverture = o.type_ouverture
    and ts.code_naf2 = o.code_naf2
left join ecart_activite as ea
    on ea.cohorte = o.annee
    and ea.type_ouverture = o.type_ouverture
    and ea.code_naf = o.code_naf
left join ecart_zone as ez
    on ez.cohorte = o.annee and ez.code_zone_emploi = o.code_zone_emploi
left join ecart_zone_secteur as ezs
    on ezs.cohorte = o.annee
    and ezs.code_zone_emploi = o.code_zone_emploi
    and ezs.code_naf2 = o.code_naf2
left join ecart_commune as ec
    on ec.cohorte = o.annee and ec.code_insee_commune = o.code_insee_commune
left join recentes_zone as rz
    on rz.cohorte = o.annee and rz.code_zone_emploi = o.code_zone_emploi
left join recentes_commune as rc
    on rc.cohorte = o.annee and rc.code_insee_commune = o.code_insee_commune
left join recentes_zone_secteur as rzs
    on rzs.cohorte = o.annee
    and rzs.code_zone_emploi = o.code_zone_emploi
    and rzs.code_naf2 = o.code_naf2
left join part_secteur as ps on ps.cohorte = o.annee and ps.code_naf2 = o.code_naf2
left join {{ ref('salaries_activite_commune') }} as e
    on e.code_insee_commune = o.code_insee_commune and e.annee = o.annee - 1
left join surfaces as s
    on s.code_insee_commune = o.code_insee_commune and s.cohorte = o.annee
left join {{ ref('fct_conso_activite_commune') }} as conso
    on conso.code_insee_commune = o.code_insee_commune and conso.annee = o.annee - 1
