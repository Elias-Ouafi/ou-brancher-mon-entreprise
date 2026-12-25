# Plan du projet

Périmètre : la France (métropole, Corse, outre-mer), à la demande, en local. Ce fichier porte
l'état, la suite et les décisions en vigueur ; le [README](README.md) dit comment s'en servir.
Une étape terminée quitte « Prochaines étapes » et devient une ligne de « État » (skill `cloturer-etape`).

## Persona

Le porteur d'un **projet de 1 à 50 MW** qui cherche où s'implanter : data center, hub de recharge,
site industriel ou logistique. Pour lui, l'électricité peut éliminer un site, sans suffire à le choisir
(« Critères d'implantation ») :

- **Puissance et délai** : jusqu'à 20 MW, Enedis en HTA ; de 20 à 40 MW, zone grise Enedis ou RTE
  selon la saturation du poste source ; au-delà de 40 MW, RTE en HTB, 2 à 7 ans de délai (ordre de grandeur, sans source officielle trouvée ; seed
  `seuils_raccordement`). En Corse et outre-mer, EDF SEI ou Électricité de Mayotte à toute
  puissance, jamais RTE. L'open data ne publie pas la capacité : d'où les zones prioritaires RTE.
- **Foncier** : sites clés en main, friches, zones d'activité, prix des locaux.
- **Facture** : identique d'une ville à l'autre (péréquation), mais décisive pour la rentabilité ;
  1 MW constant fait environ 8 800 MWh par an. La part acheminement dépend du domaine de tension.
- **Carbone** : bas sur le continent ; décisif en Corse et outre-mer et pour les data centers.
- **Risques du site** : plans de prévention, sismicité, ICPE voisines, eau, desserte.

Exemples de référence : 12 MW et 70 000 MWh à Dunkerque (HTA, environ 5,3 M€ HTVA par an
dont 1,4 M€ d'acheminement) ; 45 MW et 300 000 MWh (HTB 1, 3,79 M€ d'acheminement).

## Critères d'implantation

Ce que regarde un chef d'entreprise, d'après la littérature. Aucune étude ne donne de classement universel :
l'ordre change avec le type de site, et celui du tableau est un jugement de synthèse.

**Trois conditions éliminatoires**, avant toute comparaison : puissance raccordable à la date voulue, terrain
compatible (surface avec stationnement, zonage), hors zone inconstructible d'un plan de prévention.

| Rang | KPI | Mesure | Ce que l'outil en dit |
|---|---|---|---|
| 1 | Vivier de compétences | Personnes formées à 45 min ÷ postes à pourvoir | Les diplômés à 45 min, rapportés aux postes avec `--postes` |
| 2 | Délai de mise en service | Mois, en fourchette : la plus longue des chaînes raccordement, autorisations et terrain, puis travaux | Délais nationaux côte à côte : raccordement HTA et HTB, instruction et délais constatés des autorisations ; rien sur le terrain, les recours ni les travaux |
| 3 | Coût complet propre au site | €/an : terrain, raccordement, transport, fiscalité locale, salaires, énergie | Postes réunis avec `--conso` et `--surface` : énergie (acheminement compris) et achat des locaux ; raccordement, transport, fiscalité locale et salaires dits non chiffrés, sans total |
| 4 | Accès au marché et aux axes | Minutes | Entrée d'autoroute, port, aéroport et rail par la route, en voiture |
| 5 | Tissu économique | Établissements de la zone d'emploi, dont ceux du même secteur | Établissements et salariés de la commune et de la zone d'emploi, dont ceux du secteur du projet, en 17 secteurs ; consommation des entreprises voisines |
| 6 | Exposition aux risques | €/an ; à défaut, zonages touchés | Zonages |
| 7 | Carbone de l'électricité | tCO₂e/an | Facteur d'émission |

- Le délai passe au rang 1 si la puissance ou une autorisation peut bloquer le projet : cas courant d'un data
  center ou d'une industrie électro-intensive. Les rangs 2 à 4 sont trop proches pour que les enquêtes les départagent.
- Pas de note globale : un mauvais délai ne se compense pas par un bon carbone.

| Constat | Source | Limite |
|---|---|---|
| Industriels en France : foncier 55 %, compétences 50 %, infrastructures 49 %, marché 35 % | Bpifrance Le Lab 2024, édition Centre-Val de Loire, p. 25 | Déclaratif ; électricité absente de la liste publiée, sans que l'on sache si elle était proposée (édition nationale non lue) |
| Main-d'œuvre première pour 54 % des dirigeants, énergie pour 17 % ; chez les consultants, main-d'œuvre 100 et puissance électrique 99 sur 100 | Area Development 2026 | États-Unis ; 50 dirigeants, 67 consultants |
| Pour une usine, main-d'œuvre 3,65 sur 4, autoroute 3,54, rapidité des permis 3,42 et prévisibilité 3,35 | [Kimelberg et Williams 2013](https://doi.org/10.1111/grow.12003), p. 101 | États-Unis, 2005 ; 48 réponses ; aucune question sur l'électricité |
| Autoroute : effet positif dans 14 résultats sur 25 pour l'industrie, jamais négatif | [Champagne et Dubé 2023](https://doi.org/10.1016/j.tranpol.2022.11.015), p. 144 | Donne le signe de l'effet, pas son ampleur |
| Le tissu économique attire ; la densité générale semble peser plus que le même secteur | [Arauzo-Carod et al. 2010](https://doi.org/10.1111/j.1467-9787.2009.00625.x), p. 702-703 | Définitions variables selon les études |
| Le prix de l'électricité pèse pour la métallurgie, peu pour l'industrie moyenne | [Kahn et Mansur 2013](https://doi.org/10.1016/j.jpubeco.2013.03.002), p. 112 et 114 | Comtés américains ; en France, le prix ne dépend pas de la ville |

## État

| Domaine | Ce qui existe | Où |
|---|---|---|
| Réponses | `essentiel` (1,5 s), `diagnose`, `compare` (2 à 6 adresses, sans classement), verdict en cinq critères ; adresse ambiguë ou approximative refusée | `ingestion/diagnostic/`, `ingestion/geocode.py`, `ingestion/comparaison.py` |
| Prix et facture | Tranches Eurostat, scénarios à 3 ans ; TURPE 7 HTA-BT et HTB 1 à 3 selon domaine, puissance et courbe de charge ; accise normale et réduite selon l'activité ; parts du CA et de la valeur ajoutée | `fct_prix_entreprise_tranche`, `ingestion/turpe.py`, seeds `turpe_*`, `accise_electricite` |
| Montée en charge et seuils | `--montee` : gestionnaire, domaine de tension et acheminement par année ; de 1 MW à plus, le projet de part et d'autre de 20 et 40 MW (`diagnose`) | `ingestion/diagnostic/lecture.py`, `lignes_facture.py` |
| Puissance à souscrire | Avec un an de `--courbe` en HTA ou HTB 1 : puissance par classe temporelle, dépassements et économie | `ingestion/turpe.py` |
| Stockage et solaire | Avec `--courbe` : batterie nécessaire pour réduire la pointe de 10 et 20 % ; avec `--solaire-kwc`, la même après production PVGIS | `ingestion/ecretage.py` |
| Raccordement flexible | En HTA et HTB : l'offre qui peut être demandée (Enedis, RTE, EDF SEI) et son échéance, sans gain chiffré | `ingestion/diagnostic/lignes_facture.py` |
| Carbone | Facteur ADEME par système électrique ; profil horaire des îles (EDF SEI) | `fct_carbone_territoire`, `fct_carbone_horaire_zni` |
| Raccordement | Gestionnaire et domaine de tension selon la puissance, zones industrielles de RTE (3 aux travaux lancés dès les autorisations, 7 sous condition de projets, 3 simples exemples), qualité de fourniture du département ; pièces du dossier par gestionnaire (Enedis en HTA, RTE en HTB, les deux en zone grise) dans `diagnose` | seeds `seuils_raccordement`, `zones_raccordement_rte`, `gestionnaires_zni`, `fct_continuite_departement`, `ingestion/diagnostic/lignes_facture.py` |
| Délai de mise en service | En HTA et HTB : raccordement (296 jours en moyenne chez Enedis ; 2 à 7 ans en HTB) et autorisations (repères de l'administration, délais constatés de 2017 à 2019), chacun avec sa source (`diagnose`, `compare`) ; raccordement non disponible en Corse et outre-mer | seed `delais_mise_en_service`, `ingestion/diagnostic/lignes_facture.py` |
| Coût du retard | Avec `--marge-mensuelle` : marge non réalisée par mois, et sur l'écart entre délai attendu et délai long (HTA, HTB, enregistrement) (`diagnose`, `compare`) | seed `delais_mise_en_service`, `ingestion/diagnostic/lignes_facture.py` |
| Risques | GASPAR, plans de prévention, zonage sismique (WFS), voisinage Géorisques (argiles, cavités, Seveso, ICPE, sols pollués) | `fct_risques_commune`, `ingestion/georisques.py` |
| Foncier et site | Friches, zones d'activité, réseaux de chaleur, prix des locaux (DVF), bâtiment et solaire, obligations de solarisation, vue aérienne datée, accès routier (entrée d'autoroute comprise) | `ingestion/zones_activite.py`, `solaire.py`, `image_site.py`, `acces_routier.py`, `extract_*.py` |
| Demande de recharge | Points de charge ouverts au public à 10 km, trafic de la section du réseau national la plus proche (`diagnose`) | `ingestion/extract_mobilite.py` |
| Recherche de sites | `sites` : friches et sites clés en main d'un département compatibles avec le projet, sans classement | `ingestion/sites.py` |
| Eau et main-d'œuvre | Arrêtés VigiEau, zones de répartition des eaux ; diplômés dans l'isochrone de 45 min, rapportés aux postes du projet avec `--postes` (`diagnose`, `compare`), recrutements techniques | `ingestion/eau.py`, `main_oeuvre.py` |
| Pôles de formation | Étudiants inscrits par commune (universités, écoles, lycées) à la dernière rentrée, d'au moins 3 000 sur le continent et 1 000 en Corse et outre-mer ; carte seulement | `ingestion/extract_main_oeuvre.py`, `fct_poles_formation` |
| Coût du site | Postes chiffrés (énergie avec `--conso`, achat des locaux avec `--surface`) et postes manquants, sans total (`diagnose`, `compare`) | `couts_site` dans `ingestion/diagnostic/modeles.py` |
| Tissu économique | Établissements et salariés (Insee, Flores 2024) de la commune et de sa zone d'emploi, premiers secteurs, et secteur du projet avec `--activite`, face à la France (`diagnose`, `compare`) | `ingestion/extract_tissu.py`, `fct_tissu_economique`, `zone_emploi_commune`, seed `dim_secteur_a17` |
| Consommation par commune | Industrie et tertiaire raccordés à Enedis, par commune, secteur et année depuis 2011 ; sert au modèle d'implantation, aucune sortie ne l'affiche | `fct_conso_activite_commune` |
| Entreprises voisines | Consommation Enedis par commune et à l'adresse, profils de charge réels (> 250 kVA) | `fct_conso_entreprises_*`, `profils_charge_reels` |
| Permis d'activité | Permis d'industrie et d'entrepôt depuis 2013 (Sitadel), par commune en vigueur et par année ; surfaces par commune et année depuis 2002, pour le modèle d'implantation seulement ; `diagnose` compte ceux de 5 000 m² ou plus des cinq dernières années complètes, dans la commune et à 15 km | `ingestion/extract_sitadel.py`, `fct_permis_activite_commune`, `surfaces_activite_commune` |
| Salariés par commune | Salariés du privé de l'industrie et de la logistique, par commune en vigueur et par année depuis 2006 (Urssaf) ; sert au modèle d'implantation, aucune sortie ne l'affiche | `ingestion/extract_main_oeuvre.py`, `salaries_activite_commune` |
| Modèle d'implantation | Table d'apprentissage (commune × fenêtre de 3 ans, 2017, 2020 et 2023) avec test dbt contre les fuites du futur ; référence et moyenne de trois modèles (logistique, arbres boostés, forêt) évaluées ; conditions d'arrêt non tenues, donc rien d'affiché ; lien avec la consommation électrique mesuré | `fct_apprentissage_implantation`, `ingestion/modele_implantation.py`, `lien_electricite.py` |
| Données | Médaillon bronze Parquet + `MERGE`, silver et gold dbt, étoile (5 dimensions `dim_*`, 9 faits `fct_etoile_*`) ; `refresh` charge tout | `ingestion/`, `dbt/` |
| Carte 3D | Deux vues (Raccorder, Territoire), monde en tuiles, cases en plateaux à talus, massifs, forêts et parcelles, maquettes détaillées par filière, pôle de fret et site, pôles de formation, zone à 45 min et entrée d'autoroute de l'adresse, curseur horaire des îles, comparaison épinglée, 60 images/s, son bref au clic sur une case, bouton « Image » | `reporting/carte.py`, `carte.html`, `ingestion/hexagones.py` |
| Application | Fenêtre d'accueil (type de projet, jauge de puissance), une ou deux adresses, courbe de charge, parcours des cinq critères, rapport PDF, comparaison en CSV | `reporting/app.py` |
| Application Windows | `.zip` autonome, sans Python ni Java : base réduite aux tables lues, fonds de carte, licences | `infra/construire_windows.py`, `ingestion/export_app.py`, `reporting/lanceur.py` |
| PDF et charte | PDF court (3 pages) et visuel : tuile 3D de l'application (dessin vectoriel en ligne de commande), vue aérienne à 20 cm par pixel, graphiques vectoriels ; charte commune (papier clair, vert, Spectral et Inter) | `reporting/implantation_pdf.py`, `charte.py` |
| Démonstration | `demo` construit une base synthétique sans réseau, refaite quand les modèles dbt changent | `ingestion/demo.py` |
| Qualité | 925 tests sans réseau, couverture 95 % (plancher 92,5 %), sorties de référence figées, pannes des sources jouées, CI Ubuntu et Windows | `ingestion/tests/`, `.claude/scripts/verifier.py` |

### À surveiller

- **Zonage d'urbanisme** : le critère foncier ne le lit pas. L'API Carto de l'IGN, instable, répond à Dunkerque
  (essais des 22 et 24 décembre 2026) : à brancher si elle le reste.
- **PVGIS** : service fermé par le JRC jusqu'au 4 janvier 2027. Le solaire est dit « non évalué » d'ici là, y compris
  dans `docs/exemples/implantation_dunkerque.pdf`, à régénérer à la réouverture.
- **Géorisques** : le rapport à l'adresse est instable ; repli sur GASPAR et le zonage WFS.
- **Fourchette de prix à 3 ans** : indicative tant que moins de 20 périodes sont contrôlées (8 aujourd'hui).
- **EDF SEI** : données jusqu'à 2024, sans Mayotte ; facteurs ADEME de décembre 2020.
- **DVF 2026** : le premier semestre est publié en fichier brut (DGFiP, 12 octobre 2026), pas dans la version
  géolocalisée que lit le projet (dernière mise à jour en mai 2026) : les ventes s'arrêtent au 31 décembre 2025.
- **Solarisation** : toiture des bâtiments existants (2028) en attente de décret ; Mayotte sans seuil de parking.
- **Procédures de raccordement** : listes de pièces relevées dans Enedis-NMO-RAC_005E v2 (3 septembre 2026) et la
  délibération CRE 2026-32 ; la CRE attend de RTE une évolution sur la maturité des projets, à reporter dès son
  approbation. La procédure d'EDF SEI (SEI REF 16) n'est pas reprise : son site refuse la lecture automatisée.
- **Délais de mise en service** : aucune publication officielle trouvée pour la HTB ; la fourchette de 2 à 7 ans reste à sourcer.
  Chaque année, reprendre le délai HTA (CRE, bilan de la qualité de service d'Enedis, en mai) et les repères
  d'instruction (bilan de l'inspection des installations classées). Aucune moyenne constatée postérieure à la loi industrie verte.
- **Zones RTE** : seed saisi à la main depuis le SDDR 2025 (février 2025), à reprendre à chaque nouvelle édition.
- **Application Windows** : le `.zip` ne suit pas le code ; à reconstruire après tout changement de `diagnose`, de la carte ou un
  `refresh`.
- **Images d'exemple** (`docs/exemples/`) : elles ne suivent pas le code ; à refaire quand la carte ou le PDF change d'aspect.
- **Rendu 3D** : vérifié à la main (skill `essai-carte`), pas par les tests.

## Prochaines étapes

### Échéances

1. **1er janvier 2027, Caparéseau** : RTE doit avoir refondu l'outil (délibération CRE 2026-173,
   du 28 juillet 2026, qui reprend l'action prioritaire de la délibération 2025-39). Caparéseau
   n'affiche que les capacités d'accueil en production ; le texte de la CRE ne dit pas que la
   refonte ajoute le soutirage. Après cette date, ouvrir le site : si une couche consommation
   apparaît, l'intégrer (skill `nouvelle-source`) et lever la limite `capacite_raccordement` ;
   sinon la limite reste. RTE étudie une cartographie plus détaillée des capacités en soutirage
   que Toprac, sans date : à intégrer dès publication. La capacité d'Enedis en HTA reste réservée
   à son portail.
2. **1er février 2027** : tarif normal d'accise (20,04 €/MWh, hors majoration ZNI) et majoration
   fixée par arrêté, à confirmer sur Légifrance puis à ajouter au seed `accise_electricite`.
3. **1er août 2027** : nouvelle grille TURPE 7, à reporter dans les seeds `turpe_*` (les sorties le signalent).
4. **Avril et octobre** : actualisation de DVF ; `refresh` une fois la version géolocalisée mise à jour.
5. **Chaque printemps** : nouveaux millésimes Diplômes-Formation, Flores et zones d'emploi (Insee) et BMO (France Travail),
   et mouvements de communes (Insee, COG) dans `ingestion/config.py`.
6. **Chaque mois** : `ecowatt`, pour garder l'historique du signal, qui n'est pas rejouable.
7. **Extension internationale** (en attente d'un jeton ENTSO-E et des contours des zones
   de prix) : zones de prix (Italie, pays nordiques), Royaume-Uni, États-Unis. Pour l'Europe de
   l'Ouest, l'ordre de facilité des données : Pays-Bas, Belgique, Espagne, Autriche, Luxembourg,
   Suisse, Portugal, Allemagne, Royaume-Uni, Irlande, Italie.

Hors de l'application, à dessein : `europe`, `refresh` (un seul writer DuckDB), `tempo`, `ecowatt`,
`report` (comptes RTE), `demo`.

### Évolutions possibles

Pistes sans échéance, à ne retenir que si la source existe en open data officiel (règle « Nouvelle
source » : skill `nouvelle-source`). Aucune n'est commencée.

| Piste | Ce qu'elle apporterait | Condition |
|---|---|---|
| Tension de la file d'attente | Indicateur par zone : puissance demandée et réservée face à la capacité | Chercher une publication de RTE ou de la CRE par zone ; sans maille locale, rester au niveau national dans « Pourquoi » |
| Capacité d'accueil par poste | Remplacerait la zone prioritaire RTE, seul indice local aujourd'hui | Caparéseau (production seulement) et S3REnR ne couvrent pas le soutirage ; attendre la cartographie en soutirage de RTE (échéance 1) |
| Capacité de stockage par poste | Pour un projet avec batterie : capacité d'accueil maximale par poste (Cartostock, RTE) | Vérifier licence et format de téléchargement ; ne vaut pas capacité en consommation |
| Coût de raccordement et quote-part | Chiffrer le raccordement, aujourd'hui limité à l'acheminement | Barèmes publiés par gestionnaire (Enedis, RTE) ; le coût réel reste celui de l'étude |
| Délai observé par zone | Remplacerait la fourchette de 2 à 7 ans du seed `seuils_raccordement` | Séries publiées de délais réels ; sinon garder la fourchette et sa limite |
| Intensité carbone horaire du continent | Courbe horaire comme pour les îles | éCO2mix (RTE, officiel) ; ajouterait une source à la demande ou un bronze, jamais un fournisseur privé |
| Règle « premier arrivé, premier servi » | Elle change l'ordre de traitement des demandes, pas le classement des sites : l'outil ne classe pas | Suivre la réforme ; en reporter le texte dans `seuils_raccordement` et la limite du critère Raccordement |
| Simulation de réseau (PowSyBl) | Impact d'un nouveau site sur le réseau | Exige un modèle de réseau que l'open data ne publie pas ; à n'envisager que sur données synthétiques, en démonstration |
| Plan de renforcement RTE | Signaler les zones qui se débloquent | Seulement si le plan est publié par poste ou par zone |
| Aires autoroutières | Dire si l'adresse est sur une aire du réseau national, où Enedis applique une procédure de raccordement accélérée (septembre 2026) | Texte de la procédure Enedis et liste des aires ; ne vaut pas pour un site logistique privé |
| Part pilotable de la courbe | Estimer, avec la courbe de charge, la puissance qui pourrait être effacée (dispositif NEBCO de RTE dès 100 kW) | Règle de 10 % de la puissance souscrite citée par un prestataire, sans source officielle : à documenter auprès de RTE ; aucune rémunération chiffrée |
| Stabilité de la courbe pour un PPA | Dire si la courbe est assez stable pour un contrat long terme | Aucun prix de PPA en open data : indicateur de stabilité seulement |

**Modélisation dbt, pistes** (conventions de la communauté dbt et du guide dbt sur Kimball ; aucune n'est une exigence) :

| Piste | Ce qu'elle apporterait | Condition |
|---|---|---|
| Grain dans la description | Le grain de chaque modèle de l'étoile tient aujourd'hui dans un commentaire SQL ; la description YAML le rend lisible dans la documentation dbt | Un test d'unicité sur le grain, en plus |
| Tests unitaires dbt | Figer la logique métier (prix, carbone, TURPE) sans base complète | Seulement les modèles à règle de calcul |
| Snapshot de barèmes | Garder l'historique d'un barème daté (TURPE, accise), aujourd'hui recréé à chaque `dbt build` | Seulement si l'historique des barèmes sert à une sortie |
| Couche intermédiaire | Isoler jointures de nettoyage et calculs métier dans un gold qui dépasse une dizaine de blocs `with` | À ne créer que pour un modèle devenu illisible, pas par principe |
| Couche sémantique (MetricFlow) | Métriques définies une fois, interrogeables sur DuckDB | Sert à la démonstration seulement : les sorties du projet ne passent pas par elle |

**Chiffres à vérifier à la source avant tout affichage** : file d'attente de 28,6 GW demandés et
18 GW réservés, et seuil de 63 kV entre transport et distribution (tirés de transcriptions
vidéo, non sourcés). Le README donne déjà « plus de 200 projets, près de 33 GW » avec sa source RTE ;
les deux séries ne se mélangent pas sans date ni périmètre. Le seed `seuils_raccordement` retient 20 et
40 MW, indicatifs : la tension réelle dépend du poste source, pas de la seule puissance.

**Limites gardées**, faute de source : composante d'injection du TURPE et alimentation de secours ;
tarif d'accise des secteurs exposés à la concurrence internationale ; échangeur autoroutier et
profil poids lourd ; structure des toitures et surface des parkings ; niveau de nappe face à un étiage.

## Modèle prédictif d'implantation (gain non établi)

Le modèle classe un peu mieux qu'un simple tri des communes sur leurs permis passés, sans retrouver plus de communes, et sa
calibration est à la limite des bornes : aucune sortie n'affiche de probabilité. Cette section garde la cible, les mesures, les sources et les conditions de reprise.

### Ce que le modèle peut prédire

**Non** : « ce lieu a la capacité électrique pour mon projet ». Aucune source ouverte trouvée ne donne, par
poste, la capacité en soutirage, les demandes refusées ou les délais obtenus. Sans ces réponses passées, un
modèle n'a rien à apprendre ; entraîné sur les cinq critères du verdict, il ne ferait que recopier nos règles.

**Oui** : « des projets industriels ou logistiques comparables s'autorisent-ils dans cette commune ? ».

| Élément | Choix |
|---|---|
| Unité | Commune de France continentale (34 386) × fenêtre de 3 ans. Pas l'adresse : trop peu de cas |
| Cible | 1 si au moins un permis non annulé crée 5 000 m² ou plus d'industrie et d'entrepôt dans la fenêtre |
| Source de la cible | Sitadel, locaux non résidentiels (SDES, Licence Ouverte 2.0), depuis 2013 |
| Volume | 4 176 permis et 1 940 communes de 2013 à 2025 ; 810 communes positives sur 2023-2025, soit 2,36 % |
| Sortie | Probabilité calibrée à 3 ans et trois facteurs principaux, dits « implantations observées » |
| Hors champ | Corse et outre-mer (489 communes, réseaux insulaires) : « non évalué » |

Limites de la cible, à afficher avec toute sortie :

- Elle mesure où les projets **vont**, pas où ils **devraient** aller : elle favorise les territoires déjà
  industriels. Une commune sans permis n'est pas un mauvais endroit, peut-être un endroit jamais demandé.
- 5 000 m² ne disent rien des MW : un entrepôt peut consommer peu, un data center compact beaucoup.
  Sitadel n'a pas de destination propre aux data centers, ni aux hubs de recharge.
- Le permis est autorisé, pas toujours construit (135 des 345 grands permis de 2025 sont commencés) :
  retenir les chantiers ouverts fausserait les années récentes.

**Cible écartée : l'apparition d'un gros consommateur (Enedis, à l'adresse).** Plus proche de l'électricité,
mais inexploitable seule : de 2023 à 2025, sur 998 adresses « nouvelles » d'au moins 5 000 MWh, 838
ressemblent à un renommage (même commune, consommation à ± 30 %) ; il en reste 160 en trois ans. Le nombre
d'adresses d'au moins 1 000 MWh passe en outre de 6 951 à 22 115 entre 2021 et 2022 : la série est rompue.
Elle sert de contrôle, pas de cible.

### Résultat : meilleure précision, gain de rappel non établi sur un simple tri

Reproductible par `python -m ingestion.modele_implantation` (moins d'une minute, warehouse requis). Jugement sur
2020-2022, apprentissage sur 2017-2019. Cette fenêtre a aussi servi à choisir les variables : les chiffres sont
indicatifs, plutôt flatteurs, et seules des années postérieures à 2025 peuvent conclure. « Rappel à 5 % » : part des communes positives retrouvées
dans les 5 % de communes les mieux notées.

| Méthode | Précision moyenne | Rappel à 5 %, toutes | Rappel à 5 %, sans grand permis passé | Observé / annoncé, quatre derniers vingtièmes |
|---|---|---|---|---|
| Hasard | 0,02 | 5 % | 5 % | |
| Population de 15 ans et plus | 0,19 | 43 % | 41 % | |
| Années à 5 000 m² ou plus sur 15 ans, puis surface, puis population (**référence**) | 0,42 | 67 % | 57 % | |
| Régression logistique, 16 variables | 0,43 | 67 % | 62 % | 1,00 à 1,20 |
| Arbres boostés, 16 variables | 0,43 | 65 % | 61 % | 0,94 à 1,77 |
| Forêt aléatoire, 16 variables | 0,43 | 66 % | 62 % | 0,86 à 1,17 |
| **Combinaison des trois (retenue)** | 0,44 | 67 % | 62 % | 0,93 à 1,22 |
| Combinaison, départements jamais vus | 0,44 | 67 % | 62 % | 0,88 à 1,24 |

| Condition | Résultat | Tenue |
|---|---|---|
| Gain sur la référence, intervalle à 95 % sans zéro | Précision + 0,011 à + 0,037 ; rappel - 2,5 à + 3,5 points | Non : le rappel ne gagne pas |
| Rappel d'au moins 65 % | 67 % ; 67 % dans des départements jamais vus | Oui, de peu |
| Découverte d'au moins 55 % | 62 % | Oui |
| Observé / annoncé entre 0,8 et 1,25 | 0,93 à 1,22 ; jusqu'à 1,38 selon l'ordre des variables | À la limite |

- La combinaison est la moyenne des logits des trois modèles, sur les mêmes variables. Avant l'ajout des salariés
  (12 variables), elle gagnait + 0,001 à + 0,017 de précision sur les arbres seuls, sans effet sur le rappel ni la découverte.
- Son gain de précision sur la référence tient aussi sur des départements jamais vus (+ 0,008 à + 0,035). Mais elle a été
  choisie parmi six variantes, et les salariés parmi cinq, sur cette même fenêtre : seules des années nouvelles peuvent le confirmer.
- **Salariés de l'industrie et de la logistique** ([Urssaf](https://www.data.gouv.fr/datasets/5efd242c72595ba1a48628f2), au 31 décembre précédent, commune et 15 km) : + 0,004 à
  + 0,013 de précision dans le temps, + 0,001 à + 0,013 par départements mis de côté ; ni le rappel ni la découverte ne
  gagnent. La règle est remplie avec la combinaison, pas avec les arbres seuls : l'apport passe surtout par la régression logistique.
  Des effectifs mélangés au hasard entre communes n'apportent presque rien. Essais faits hors du dépôt.
- Calibration fragile : le même modèle, ses variables rangées dans un autre ordre, sort des bornes trois fois sur six (1,30 à
  1,38 dans le premier des quatre vingtièmes, qui compte peu de communes positives).
- Essayés sans gain, hors du dépôt : apprendre sur cinq fenêtres (2013 à 2017) au lieu d'une, pondérer l'historique par
  l'ancienneté et la distance, des arbres plus lents. Le nombre de cas d'apprentissage n'est donc sans doute pas le frein.
- L'historique des permis fait l'essentiel du travail, et sa longueur compte : passer de 4 à 15 ans porte la précision de
  0,38 à 0,42 (+ 0,024 à + 0,060 ; + 0,032 à + 0,061 par départements mis de côté) et la découverte de 55 à 62 %.
  L'historique arrêté cinq ans avant la fenêtre donne presque le même gain : il ne tient pas à une fuite du futur.
- La valeur propre au modèle serait dans les 33 234 communes **sans grand permis passé** (400 positives) : + 5,5 points
  de découverte face à la référence, intervalle de + 0,4 à + 9,6.
- La référence est le meilleur de trois tris essayés sur cette même fenêtre, ce qui la favorise un peu.
- Variables : grands et petits permis des 4 années précédentes, dans la commune et les autres communes à 15 km ; surface
  d'activité des 15 années précédentes, dans la commune et à 15 km, et nombre de ces années à 5 000 m² ou plus ;
  salariés de l'industrie et de la logistique au 31 décembre précédent, dans la commune et à 15 km ;
  population du dernier recensement collecté avant la fenêtre ; consommation d'électricité de l'industrie et du
  tertiaire l'année précédente ; distances au réseau routier national et au pôle de fret.
- Deux sources essayées et non chargées : les permis d'aménager (aucun apport) et les établissements employeurs de
  Sirene (aucun apport une fois la consommation présente, pour 0,8 Go à lire).
- Surfaces depuis 2002 : la source ne donne que des totaux par commune et par an, séparés entre projets sans chantier
  (année du permis) et chantiers ouverts (année du chantier). Seule leur somme approche nos permis : sur 2013-2019, elle
  retrouve 95 % des communes à 5 000 m² ou plus, et 93 % de celles qu'elle désigne sont justes.
- Salariés : régime général du privé seulement (ni agriculture, ni indépendants) ; l'Urssaf change de mode de calcul à partir
  de 2015 (déclaration sociale nominative). Licence ODbL : la table reste hors de l'application Windows.
- Fuites restantes : routes et pôles de fret à leur état actuel, faute d'historique ; un permis annulé depuis est
  retiré du passé, la date d'annulation n'étant pas publiée.
- Le modèle retrouve 32 % des communes positives de moins de 1 000 habitants de 15 ans et plus, 65 % de 1 000 à 5 000,
  83 % de 5 000 à 20 000, 98 % au-delà ; 58 % là où la consommation est inconnue (un tiers des communes, 52 positives).
  La référence fait mieux sous 1 000 habitants (39 %), à peu près autant ailleurs.
- Non mesuré : rappel par région.

**Une seule année ne tranche pas.** Les arbres boostés seuls, avant l'ajout des salariés, jugés année par année :

| Année jugée | Communes positives | Gain de précision sur la référence | Gain de découverte (points) |
|---|---|---|---|
| 2020 | 265 | - 0,034 à + 0,011 | - 4,8 à + 9,8 |
| 2021 | 308 | - 0,001 à + 0,046 | - 0,7 à + 14,7 |
| 2022 | 380 | - 0,032 à + 0,016 | - 3,0 à + 10,3 |

Aucun intervalle n'exclut zéro, et l'écart de précision change de signe d'une année à l'autre. 2026 seule, de taille
comparable (327 grands permis de janvier à octobre), ne conclurait sans doute pas mieux. Calcul fait hors du dépôt.

### Variables essayées sans gain

Arbres boostés seuls, réglages identiques, une famille de variables ajoutée à la fois, jugement sur 2020-2022 seulement. Deux
validations : dans le temps (apprentissage sur 2017-2019) et par départements mis de côté, à l'intérieur de 2020-2022.
Écart de précision moyenne avec le modèle sans les surfaces depuis 2002 (9 variables, 0,377 dans les deux cas),
intervalle à 95 % par département : ces familles n'ont pas été réessayées avec l'historique long.
Essais faits hors du dépôt : aucune commande ne les rejoue.

| Variables ajoutées | Dans le temps | Départements mis de côté |
|---|---|---|
| Surfaces des permis passés | - 0,014 à + 0,006 | - 0,007 à + 0,013 |
| Permis à 5 et 30 km, distance au plus proche | - 0,003 à + 0,008 | - 0,001 à + 0,009 |
| Consommation des communes à 15 km | - 0,003 à + 0,006 | - 0,003 à + 0,005 |
| Consommation par secteur fin, nombre de sites | + 0,001 à + 0,011 | - 0,009 à + 0,012 |
| Évolution de la consommation sur 4 ans | - 0,007 à + 0,005 | - 0,007 à + 0,001 |
| Population à 15 et 30 km | - 0,004 à + 0,009 | - 0,006 à + 0,001 |
| Plans de prévention approuvés | - 0,001 à + 0,010 | - 0,005 à + 0,008 |
| Permis, consommation et population de la zone d'emploi | - 0,001 à + 0,007 | - 0,004 à + 0,005 |
| Foncier consommé pour l'activité, 4 ans, commune et 15 km ([Cerema](https://www.data.gouv.fr/datasets/6a01b9280dd2d45907e5fc61)) | - 0,023 à + 0,008 | - 0,006 à + 0,011 |
| Part de diplômés, commune et 15 km (Insee, recensements 2012 et 2017) | - 0,000 à + 0,008 | - 0,009 à + 0,001 |

- **Règle** : une variable n'est gardée que si l'intervalle exclut zéro dans les deux validations, sans baisse de la
  découverte. Seuls les surfaces depuis 2002 et les salariés de l'Urssaf la remplissent, aucune de ce tableau ; avec autant d'essais, un gain dans une seule validation peut être dû au hasard.
- Étudiants inscrits par commune (ministère chargé de l'Enseignement supérieur, rentrées 2015 et 2018, commune et 15 km) :
  essayés avec les 12 variables sans les salariés, sans gain. Précision - 0,005 à + 0,004 dans le temps, - 0,004 à + 0,003 par
  départements mis de côté. Quatre autres formes échouent aussi : ajout du rayon de 40 km, distance au pôle de 3 000
  étudiants, lycées seuls, étudiants par habitant.
- Les autres formes du foncier (sans la part de l'activité, 6 ans, sans la dernière année) et de la qualification (par
  niveau, en écart à la moyenne nationale, en nombre) échouent aussi.
- Le foncier du Cerema est consommé, pas disponible, et sa série est
  [recalculée à chaque édition](https://doc-datafoncier.cerema.fr/doc/guide/conso-enaf/guide-synthetique).
- Ces familles ont été jugées avec les arbres seuls : une partie pourrait gagner avec la combinaison, comme les salariés.
- Autres formes des salariés essayées : logistique seule, tous secteurs, commerce de gros en plus, évolution de l'industrie sur
  4 ans. Les deux premières échouent, les deux autres ne se distinguent pas de la forme retenue.
- Limite : une seule fenêtre de jugement, 782 communes positives ; un gain plus petit que ces intervalles passe inaperçu.

### Lien avec l'électricité : réel, mais modeste

Reproductible par `python -m ingestion.lien_electricite`. Croissance de la consommation des entreprises
(Enedis, industrie et tertiaire) des communes à grand permis de 2022-2023, moins celle des communes de même
consommation sans grand permis ; communes d'au moins 1 000 MWh, intervalle à 95 % par département. La période
2019-2022, avant l'essentiel de ces permis, sert de placebo ; le surcroît est la différence des deux.

| Communes (écarts en points) | 2022-2025 | 2019-2022 (placebo) | Surcroît |
|---|---|---|---|
| Entreprises (555 communes) | + 7,9 (+ 6,1 à + 9,9) | + 4,4 (+ 2,6 à + 6,7) | + 3,5 (+ 0,2 à + 6,7) |
| Industrie seule | + 7,0 (+ 4,1 à + 9,9) | + 7,3 (+ 3,1 à + 11,4) | - 0,3 (- 5,3 à + 5,4) |
| Tertiaire seul | + 6,9 (+ 4,6 à + 9,1) | + 8,2 (+ 5,9 à + 10,7) | - 1,3 (- 5,3 à + 2,1) |
| Sans grand permis en 2019-2021 | + 6,4 (+ 4,3 à + 8,7) | + 5,4 (+ 2,8 à + 8,0) | + 1,1 (- 2,5 à + 4,9) |
| Contrôle : permis de 2024-2025 | + 3,7 (+ 1,5 à + 5,8) | + 5,2 (+ 3,0 à + 7,7) | - 1,5 (- 4,7 à + 1,3) |

- La consommation progresse plus dans les communes positives : un modèle affiché pourrait parler d'électricité.
- Plus de la moitié de l'écart existe **avant** les permis : ils suivent des territoires déjà dynamiques. Le
  surcroît propre aux permis est à peine établi, et ne l'est ni par secteur, ni pour un premier grand permis.
- Les permis trop récents pour être construits ne donnent aucun surcroît, comme attendu.
- Phrase permise : « la consommation d'électricité des entreprises y progresse plus qu'ailleurs ». Phrases
  exclues : « un permis fait monter la consommation », et tout chiffre en MW.
- Hors champ : clients de RTE et des entreprises locales de distribution, donc les plus gros sites.

### KPI et métriques

**KPI du produit** : à quoi sert le modèle au porteur de projet.

| KPI | Définition | Seuil |
|---|---|---|
| Communes utiles retrouvées | Rappel à 5 %, toutes communes | ≥ 65 % (référence 67 %, modèle 67 %) |
| Découverte | Rappel à 5 %, communes sans grand permis passé | ≥ 55 % (référence 57 %, modèle 62 %) |
| Fiabilité du chiffre affiché | Observé / annoncé, par vingtième du haut de la liste | entre 0,8 et 1,25 dans les quatre derniers (modèle : 0,93 à 1,22, à la limite) |
| Couverture | Communes continentales notées, sinon « non évalué » avec la raison | ≥ 99 % |
| Réponse | Temps ajouté à `essentiel` | ≤ 0,1 s (lecture d'une table, aucun calcul) |

Les seuils de 65 % et 55 % sont des objectifs de projet ; aucune norme ne les donne.

**Métriques du modèle** : comment on le juge.

| Métrique | Pourquoi |
|---|---|
| Précision moyenne (principale) | Adaptée à 2,36 % de positifs (2023-2025) ; se lit face au hasard (0,02) et à la référence |
| Rappel et précision à 1 % et 5 % | Ce que voit l'utilisateur d'une liste courte |
| Score de Brier et courbe de calibration | La probabilité est affichée : elle doit être juste |
| Écart à la référence, intervalle par département | Un gain qui touche zéro n'est pas un gain |
| Rappel par région et par taille de commune | Repère un modèle bon seulement en Île-de-France ou dans le Nord |
| AUC (secondaire) | 0,92 pour la référence déjà : trop flatteuse avec si peu de positifs |

L'exactitude est exclue : répondre « non » partout donne 97,64 % sur 2023-2025.

**Validation** : toujours dans le temps, variables arrêtées avant la fenêtre prédite, et par départements
entiers mis de côté, contre l'apprentissage du voisinage. La fenêtre 2023-2025 a servi : elle ne peut plus
départager deux modèles. Tout nouveau modèle se juge sur une période qu'aucun choix n'a vue, à partir de 2026.

### Sources : ce qui sert, ce qui manque

**Déjà chargées**

| Source (table) | Variable | Utilisable pour apprendre ? |
|---|---|---|
| Diplômes, Insee (`fct_diplomes_commune`) | Population de 15 ans et plus, qualification | Population oui : recensements 2012, 2017 et 2023 chargés (`population_commune`). Qualification : essayée sans gain, seul 2023 est chargé |
| Trafic routier, pôles de fret (`fct_trafic_routier`, `fct_poles_fret`) | Distances, trafic | Oui : évolue lentement |
| Plans de prévention (`fct_plans_prevention_commune`) | Plan approuvé avant la fenêtre | Oui, grâce à la date d'approbation ; essayé sans gain |
| Permis d'activité, Sitadel (`fct_permis_activite_commune`) | Cible ; grands et petits permis passés, à la commune et autour | Oui : daté depuis 2013 |
| [Surfaces par commune et par an](https://www.statistiques.developpement-durable.gouv.fr/catalogue?page=datafile&datafileRid=7ec53671-ce6e-4179-b77d-a2fb5e07faa8), Sitadel (`surfaces_activite_commune`) | Surface d'activité des 15 années précédentes, à la commune et autour | Oui : depuis 2002, totaux sans détail des permis |
| [Salariés par commune et activité](https://www.data.gouv.fr/datasets/5efd242c72595ba1a48628f2), Urssaf (`salaries_activite_commune`) | Salariés de l'industrie et de la logistique, à la commune et autour | Oui : au 31 décembre depuis 2006 |
| Sismicité, zones de répartition des eaux | Contrainte du site | Oui : évolue lentement |
| Prix des locaux, DVF (`ventes_locaux`) | Prix au m², nombre de ventes | En partie : débute en 2021, 5 215 communes au prix fiable |
| [Consommation par commune et secteur](https://opendata.enedis.fr/datasets/j75xc8cglfk5cp800y9uwqx9), Enedis (`fct_conso_activite_commune`) | Industrie et tertiaire de la commune avant la fenêtre | Oui : 2011-2025, aucune valeur d'entreprise masquée, pas de rupture en 2021-2022 à cette maille |
| Consommation à l'adresse, Enedis (`fct_conso_entreprises_*`) | Tissu consommateur | Pas en l'état : seul 2025 est chargé, donc postérieur à la cible |
| Friches (`fct_friches`) | Foncier disponible | Non : état actuel seulement, sans historique ; en information |
| Zones prioritaires RTE, sites clés en main | Politique d'accueil | **Non** : choisis à cause de la demande industrielle, ils contiennent la réponse |
| Postes RTE, contraintes, continuité | Réseau du département | À tester : maille grossière ; continuité seule historisée (2009-2024) |
| Prix de l'électricité, carbone | Aucune | Non : identiques sur tout le continent |

**À étudier** (skill `nouvelle-source`)

| Source | Apport | Vérifié |
|---|---|---|
| Zonage d'urbanisme (Géoportail de l'urbanisme, IGN) | Terrain constructible pour l'activité | L'API répond à Dunkerque ; zonage actuel, sans historique : en information |
| Zones d'activité (BD TOPO, IGN) | Surface d'activité par commune | Lue aujourd'hui autour d'une adresse ; extraction nationale à étudier |
| Surface industrielle existante ([CORINE Land Cover](https://www.statistiques.developpement-durable.gouv.fr/corine-land-cover-0), SDES) | Zones industrielles et commerciales de la commune en 2012 et 2018 | Licence à vérifier ; maille grossière pour les petites communes |
| Fonciers à usage d'activités ([FUSAC](https://www.data.gouv.fr/datasets/fusac-base-nationale-des-fonciers-a-usage-dactivites), Cerema) | Contours des terrains d'activité | Licence Ouverte 2.0 ; éditions 2023 à 2025 seulement. Le champ `site_creation_date` (année de création du site) permettrait de reconstituer le passé : **à vérifier**, son remplissage et son calcul ne sont pas documentés. Vacance annoncée absente |
| Communes desservies par une entreprise locale de distribution | Distinguer consommation inconnue et absence d'entreprise | Liste officielle à trouver |

**Manquantes, sans substitut ouvert trouvé**

| Donnée | Ce qu'elle permettrait | Suite |
|---|---|---|
| Capacité en soutirage par poste | Répondre vraiment à « puis-je me brancher ici ? » | Caparéseau et cartographie RTE (échéance 1) |
| Demandes de raccordement en consommation : lieu, MW, issue | La bonne cible | Absentes des catalogues ODRÉ, Enedis et data.gouv.fr par commune ou par poste. [Toprac](https://analysesetdonnees.rte-france.com/regions/toprac) (RTE) donne la puissance allouée aux projets de consommation, mais pour 12 régions et depuis fin 2024 : trop grossier et trop récent pour apprendre. Le détail est à demander à RTE, Enedis ou la CRE |
| Délai et coût réels par raccordement | Prédire un délai plutôt qu'une présence | Moyennes nationales seulement |
| Projets abandonnés faute de puissance | Vrais cas négatifs | Aucune source |

Si l'une des deux premières paraît, la cible change et le modèle est à reprendre.

### Critères d'implantation et modèle

Les « Critères d'implantation » ne changent pas le modèle : ils disent ce qu'un porteur de projet doit regarder, le
modèle apprend où les permis sont accordés.

| Critère | Variable par commune | Suite |
|---|---|---|
| Vivier de compétences | Part des diplômés parmi les 15 ans et plus, dans la commune et à 15 km (l'isochrone de 45 min se calcule à l'adresse) | Essayée sans gain, avec les recensements 2012 et 2017 |
| Tissu économique | Établissements et salariés, dont industrie et transports, de la commune et de sa zone d'emploi | Salariés de l'industrie et de la logistique dans le modèle, par l'Urssaf. [Flores](https://www.insee.fr/fr/statistiques/4990792) débute fin 2017 : rien pour la fenêtre 2017-2019 ; l'Insee ne garantit pas la comparaison entre millésimes |
| Accès aux axes | Distance au réseau routier national et au pôle de fret | Déjà dans le modèle ; les minutes jusqu'à l'entrée d'autoroute se lisent à la demande, adresse par adresse |
| Exposition aux risques | Plan de prévention approuvé avant la fenêtre | Essayée sans gain |
| Délai, coût du retard | Aucune | Moyennes nationales et marge déclarée : rien ne distingue deux communes |
| Coût du site | Aucune de plus | Énergie identique partout ; prix des locaux depuis 2021 seulement |
| Carbone | Aucune | Identique sur tout le continent |

### Conditions de reprise

Le modèle se reprend dans l'un de ces cas, pas avant :

- au moins 2026 et 2027 complètes dans Sitadel (les collectivités transmettent avec retard), pour juger un nouveau modèle :
  une seule année compte trop peu de communes positives ;
- une source nouvelle sur le foncier disponible ou sur les demandes de raccordement (tableau ci-dessus). Les demandes,
  avec lieu, MW et issue, sont la piste principale : elles changeraient la cible.

Ni un critère ajouté à l'outil, ni une variable déjà essayée ne sont des cas de reprise. À la reprise, dans cet ordre :

1. Essayer la source nouvelle hors du dépôt, et ne la charger (skill `nouvelle-source`), avec le test dbt contre les
   fuites du futur, que si elle remplit la règle de « Variables essayées sans gain ».
2. Choisir les variables sur 2020-2022, sans regarder 2023-2025. Une variable absente de la fenêtre 2017-2019 n'a pas
   de quoi apprendre avant 2020-2022 : l'essayer par départements mis de côté, à l'intérieur de cette fenêtre.
3. Fixer par écrit la règle de jugement avant de lire ces années. La référence est à recalculer sur la même durée, et les
   seuils de 65 % et 55 %, posés sur trois ans, à confirmer.
4. Juger une seule fois sur l'ensemble de ces années, puis afficher ou non selon les quatre conditions. Si le modèle ne bat toujours pas la
   référence, le tri suffit : pas d'apprentissage automatique à afficher.

La sortie (table de probabilités par commune, lue par `diagnose`) attend que les quatre conditions soient tenues.
Sans modèle, `diagnose` donne le fait brut : les grands permis d'activité autour de l'adresse.

**Technique** : `scikit-learn` en dépendance facultative (`ml`), entraînement lancé à la main, graine fixe ;
fiche du modèle (période, métriques, limites) versionnée avec lui. L'application lit la table et n'importe
jamais `scikit-learn`, comme pour PySpark et dbt.

### Affichage, si les conditions sont tenues

La probabilité est donnée **pour information** : hors des cinq critères du verdict, sans tri dans `compare` ni
`sites`, sans note « propice ou non ». Forme : « 12 % des communes au profil proche ont accueilli un grand
projet en 3 ans » (valeur d'illustration), suivie de la limite de la cible.

## Décisions en vigueur

**Périmètre**
- Local et à la demande : aucune exécution planifiée, aucun hébergement.
- Sources : producteur officiel, licence ouverte, méthode publiée. Tout chiffre a sa source et sa limite ;
  « non disponible » plutôt qu'un chiffre inventé.
- Comparaison sans classement, y compris pour une probabilité issue d'un modèle : pour information, hors verdict et sans tri.
- Adresse refusée plutôt que devinée (score BAN sous 0,65, deux communes
  trop proches, code postal absent).
- Projet incohérent refusé : consommation supérieure à la puissance × 8 784 h.

**Données**
- Bronze : un Parquet n'est jamais écrasé (suffixe `-2`, `-3`…), puis `MERGE` DuckDB. Seeds recréés à chaque `dbt build`.
- Chaque sortie donne la date de chargement de ses sources ; au-delà de 45 jours, elle demande un `refresh`.
- Modèle d'implantation : aucune probabilité affichée tant que les quatre conditions ne sont pas tenues ; jamais de réglage
  sur la fenêtre de contrôle.
- Modèle d'implantation : la référence à battre dispose du même historique que le modèle ; la commande d'évaluation ne lit plus
  2023-2025, qui a déjà servi à juger.
- Sitadel : quand le SDES annonce un millésime sans le servir encore, le chargement reprend le précédent.
- Modèle d'implantation : variables arrêtées avant la fenêtre prédite, contrôlées par un test dbt depuis les permis datés.
- Consommation par commune : entreprises seulement, le périmètre des petits professionnels changeant en 2018 ; communes
  fusionnées sommées.
- Grands permis autour de l'adresse : pour information, hors verdict ; distance au centre de la commune, seule position publiée.
- Permis Sitadel : aucune donnée sur le demandeur n'est chargée ; commune ramenée au code en vigueur par les mouvements
  de l'Insee ; permis annulés écartés du gold.
- Sources à la demande (eau, voisinage, solaire, itinéraires) : jamais stockées ; une panne
  est dite dans sa section et ne change aucun critère du verdict.
- Distance à un poste RTE ou EDF exclue : coordonnées retirées en 2026 pour sécurité publique.

**Règles métier**
- Carbone : verdict sur le facteur ADEME en cycle de vie, seuil de 100 gCO₂e/kWh (taxonomie).
- Risques « à vérifier » seulement sous un plan de prévention approuvé ou prescrit ; sinon « pour information ».
- Prix : tranches Eurostat historiques, pas de prix horaire ; l'acheminement est une part déjà comprise dans le prix moyen.
- Courbe de charge : lue à la demande, jamais stockée ; coût HP/HC seulement jusqu'à 36 kW.
- Montée en charge : remplace `--puissance` ; consommation de chaque palier à facteur de charge constant.
- Puissance à souscrire : un an de courbe au moins, au pas d'une heure au plus ; dépassements HTA et HTB à
  0,04·b·√ΣΔP² par mois et par classe (CRE, délibérations 2025-39 et 2025-40).
- TURPE HTB dès 40 MW, HTB 1 par défaut, calendrier propre (délibération CRE 2025-77).
- Accise : tarif normal au seed daté (26,35 €/MWh depuis le 1er août 2026) ; tarif réduit sous conditions que l'outil dit sans les vérifier.
- Prix des locaux : ventes DVF seulement, aucun loyer (aucune source ouverte).
- Corse et outre-mer : gestionnaire insulaire à toute puissance ; seuils de 20 et 40 MW dits indicatifs.
- UE-27 : moyennes nationales seulement ; hors UE refusé.
- Écrêtage : capacité minimale, sans pertes ni dimensionnement de batterie ; aucun rendement ni coût, faute de source.
- Raccordement flexible : l'offre et son échéance seulement ; ni délai gagné ni volume de limitation, non publiés.
- Délais de mise en service : moyennes et repères nationaux affichés côte à côte, hors verdict, jamais additionnés ni
  présentés comme une prévision ; le régime d'autorisation du projet n'est pas déterminé.
- Tissu économique : pour information, hors verdict ; data center rapproché de l'information et communication, logistique des
  transports et entreposage, industrie des cinq secteurs manufacturiers, recharge d'aucun.
- Accès à l'autoroute : entrée lue dans l'itinéraire vers trois tronçons proches ; la couche des échangeurs de la BD TOPO
  est incomplète (aucun autour de Rungis).
- Coût du site : postes chiffrés et postes manquants côte à côte, sans total tant que le raccordement n'est pas chiffré ;
  coût annuel et achat jamais additionnés.
- Coût du retard : mois de retard × marge déclarée, sans total ni prévision ; aucun montant sur un délai sans durée attendue.
- Trafic : autoroutes concédées au dernier millésime, reste du réseau national au dernier millésime complet (2019).
- Site « compatible » : au moins 1 ha (ou `--surface`), non reconverti, hors zone A ou N, sans reconversion en
  logements ou renaturation ; rien sur la capacité au poste.

**Message sur le raccordement** (à tenir dans toute sortie)
- Le raccordement est un droit, sans priorité : le délai dépend de la file d'attente et de la saturation du poste, donc d'un calcul local que seule l'étude du gestionnaire fait.
- La montée en charge se déclare au gestionnaire ; le verdict suit son pic, que le réseau doit tenir.
- Grands permis et électricité : dire que la consommation progresse plus dans ces communes, jamais que les permis en sont la cause.
- Réseau maillé : une zone prioritaire ou un poste voisin ne vaut pas capacité à l'adresse.

**Carte, application et PDF**
- Carte : page HTML autonome, three.js embarqué, grille hexagonale maison, fausses couleurs réservées à « Raccorder ».
- Pôles de formation : pour information, hors verdict ; ils disent où l'on forme, pas qui est disponible. Les communes d'une
  même case s'additionnent ; campus à l'étranger écartés.
- Zone à 45 min : contour de l'IGN, enclaves non tracées, arrêté à la frontière ; il ne sort que sur la carte, pas en JSON.
  La clientèle n'est pas mesurée : les habitants de la zone n'en sont qu'un repère.
- Maquettes : un maillage par variante, partagé ; chacune se pose sur le point le plus haut du sol qu'elle couvre, son assise
  descend au plus bas. Architecture futuriste commune (coques blanches, verre, liserés lumineux), sauf les friches.
  Parcelles, arbres, détail des bâtiments et mouvements sont un décor, et la légende le dit.
- Animations : chaque pièce mobile suit une fonction du temps, sans état ; l'eau coule dans la matière. Seules les maquettes
  proches du regard s'animent, sans ombre portée, et rien ne bouge si le système demande moins d'animations.
- Charte unique dans `reporting/charte.py` ; ni Marianne ni identité de l'État.
- Application : `http.server` standard sur 127.0.0.1, deux adresses au plus. Le PDF et la comparaison reprennent l'analyse affichée
  (une heure au plus), sans relire les sources. Markdown et JSON restent en ligne de commande.
- Écran : un seul critère ouvert à la fois, commandes de carte repliées. Le jeu porte sur la lecture (critères lus), jamais sur
  une note du site ; ni points, ni badges, ni classement.
- Application Windows : données figées au dernier `refresh`, aucun chargement ; ni identifiant ni bronze, sauf les fonds de carte.
- PDF court : la limite qui pèse sur chaque critère et un conseil ; toutes les limites restent dans les sorties texte, Markdown et JSON.

**Code et tests**
- Code le plus simple possible ; commentaires sur la logique métier seulement (pourquoi on a besoin de la donnée).
- Une étape n'est validée qu'après `verifier.py` (ruff, pytest, essai réel).
- Tests sans réseau ; `main` protégée (PR obligatoire, CI verte sur branche à jour).
- Plancher de couverture relevé à la main, jamais abaissé.

## Écarté

| Sujet | Pourquoi |
|---|---|
| Prix « à l'adresse », carbone régional en métropole | Péréquation ; un seul réseau continental |
| Capacité de raccordement chiffrée, distance aux postes | Absentes de l'open data |
| Loyer des locaux d'activité | Aucune source officielle et ouverte |
| Classement pondéré des sites | Contraire à la comparaison sans classement |
| Photovoltaïque détecté, température de surface | Sans producteur officiel ou sans méthode sourcée |
| Zonage sismique wpd | Producteur non officiel |
| Ports fluviaux parmi les pôles de fret | Pas de maille port dans les données |
| Spark pour silver et gold | dbt-duckdb suffit à ce volume |
| Carbone d'electricitymaps | Fournisseur privé, licence non ouverte ; ADEME et Ember suffisent |
| Grid2Op, agents d'IA sur le réseau | Hors persona et sans données de réseau ouvertes |
| Exécution planifiée, Airflow, hébergement | Hors périmètre |
