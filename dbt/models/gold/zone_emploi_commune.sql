-- Zone d'emploi de chaque commune : le bassin où un site trouve salariés, fournisseurs et pairs
select
    code_insee_commune,
    code_zone_emploi,
    libelle_zone_emploi
from {{ ref('zones_emploi') }}
