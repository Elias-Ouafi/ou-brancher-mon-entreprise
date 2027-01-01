{%- set secteurs = [
    'AZ', 'C1', 'C2', 'C3', 'C4', 'C5', 'DE', 'FZ', 'GZ',
    'HZ', 'IZ', 'JZ', 'KZ', 'LZ', 'MN', 'OQ', 'RU'
] %}

-- Sous 100 salariés, un seul employeur fait la répartition par secteur ; sous secret statistique,
-- seul le total est publié et deux communes masquées paraîtraient identiques
with profils as (
    select
        profil.*,
        {%- for secteur in secteurs %}
        coalesce(
            max(tissu.part_salaries) filter (where tissu.code_secteur = '{{ secteur }}'), 0
        ) as part_{{ secteur }}{{ ',' if not loop.last }}
        {%- endfor %}
    from {{ ref('fct_profil_commune') }} as profil
    inner join {{ ref('fct_tissu_economique') }} as tissu
        on tissu.maille = 'commune' and tissu.code_zone = profil.code_insee_commune
    where profil.nb_salaries >= 100
    group by all
    having count(*) filter (where tissu.code_secteur <> '_T') > 0
),

-- Taille et accès filtrent, l'activité choisit : aucun poids à fixer entre les trois
candidates as (
    select
        c.code_insee_commune,
        v.code_insee_commune as code_comparable,
        v.code_zone_emploi,
        -- Part des salariés à changer de secteur pour passer d'une commune à l'autre
        (
            {%- for secteur in secteurs %}
            abs(c.part_{{ secteur }} - v.part_{{ secteur }}){{ ' +' if not loop.last }}
            {%- endfor %}
        ) / 2 as ecart_activites
    from profils as c
    inner join profils as v
        -- La survie se mesure par zone d'emploi : une voisine de la même zone n'apprendrait rien
        on v.code_zone_emploi <> c.code_zone_emploi
        and v.nb_habitants between c.nb_habitants / 2 and c.nb_habitants * 2
        and v.nb_salaries between c.nb_salaries / 2 and c.nb_salaries * 2
        and v.nb_habitants_30_km between c.nb_habitants_30_km / 2 and c.nb_habitants_30_km * 2
    inner join {{ ref('fct_survie_zone_emploi') }} as survie
        on survie.code_zone_emploi = v.code_zone_emploi and survie.activite = 'ensemble'
),

-- Une seule commune par zone d'emploi, la plus proche par ses activités : sinon la même survie
-- reviendrait plusieurs fois
une_par_zone as (
    select * from candidates
    where ecart_activites <= 0.3
    qualify row_number() over (
        partition by code_insee_commune, code_zone_emploi order by ecart_activites, code_comparable
    ) = 1
),

retenues as (
    select * from une_par_zone
    qualify row_number() over (
        partition by code_insee_commune order by ecart_activites, code_comparable
    ) <= 8
)

select code_insee_commune, code_comparable, ecart_activites
from retenues
-- Moins de cinq : rien plutôt qu'une ressemblance forcée
qualify count(*) over (partition by code_insee_commune) >= 5
