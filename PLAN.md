# Plan du projet

Périmètre : la France (métropole, Corse, outre-mer), à la demande, en local. Ce fichier porte
l'état, la suite et les décisions en vigueur ; le [README](README.md) dit comment s'en servir.
Une étape terminée quitte « Prochaines étapes » et devient une ligne de « État » (skill `cloturer-etape`).

## Persona

Le porteur d'un **projet de 1 à 50 MW** qui cherche où s'implanter : data center, hub de recharge,
site industriel ou logistique. Pour lui, l'électricité est le critère d'implantation :

- **Puissance et délai** : jusqu'à 20 MW, Enedis en HTA ; de 20 à 40 MW, zone grise Enedis ou RTE
  selon la saturation du poste source ; au-delà de 40 MW, RTE en HTB, 2 à 7 ans de délai (seed
  `seuils_raccordement`). En Corse et outre-mer, EDF SEI ou Électricité de Mayotte à toute
  puissance, jamais RTE. L'open data ne publie pas la capacité : d'où les zones prioritaires RTE.
- **Foncier** : sites clés en main, friches, zones d'activité, prix des locaux.
- **Facture** : identique d'une ville à l'autre (péréquation), mais décisive pour la rentabilité ;
  1 MW constant fait environ 8 800 MWh par an. La part acheminement dépend du domaine de tension.
- **Carbone** : bas sur le continent ; décisif en Corse et outre-mer et pour les data centers.
- **Risques du site** : plans de prévention, sismicité, ICPE voisines, eau, desserte.

Exemples de référence : 12 MW et 70 000 MWh à Dunkerque (HTA, environ 5,3 M€ HTVA par an
dont 1,4 M€ d'acheminement) ; 45 MW et 300 000 MWh (HTB 1, 3,79 M€ d'acheminement).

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
| Raccordement | Gestionnaire et domaine de tension selon la puissance, zones RTE, qualité de fourniture du département ; pièces du dossier par gestionnaire (Enedis en HTA, RTE en HTB, les deux en zone grise) dans `diagnose` | seeds `seuils_raccordement`, `gestionnaires_zni`, `fct_continuite_departement`, `ingestion/diagnostic/lignes_facture.py` |
| Risques | GASPAR, plans de prévention, zonage sismique (WFS), voisinage Géorisques (argiles, cavités, Seveso, ICPE, sols pollués) | `fct_risques_commune`, `ingestion/georisques.py` |
| Foncier et site | Friches, zones d'activité, réseaux de chaleur, prix des locaux (DVF), bâtiment et solaire, obligations de solarisation, vue aérienne datée, accès routier | `ingestion/zones_activite.py`, `solaire.py`, `image_site.py`, `acces_routier.py`, `extract_*.py` |
| Demande de recharge | Points de charge ouverts au public à 10 km, trafic de la section du réseau national la plus proche (`diagnose`) | `ingestion/extract_mobilite.py` |
| Recherche de sites | `sites` : friches et sites clés en main d'un département compatibles avec le projet, sans classement | `ingestion/sites.py` |
| Eau et main-d'œuvre | Arrêtés VigiEau, zones de répartition des eaux ; diplômés dans l'isochrone de 45 min, recrutements techniques | `ingestion/eau.py`, `main_oeuvre.py` |
| Entreprises voisines | Consommation Enedis par commune et à l'adresse, profils de charge réels (> 250 kVA) | `fct_conso_entreprises_*`, `profils_charge_reels` |
| Données | Médaillon bronze Parquet + `MERGE`, silver et gold dbt, étoile (5 dimensions `dim_*`, 9 faits `fct_etoile_*`) ; `refresh` charge tout | `ingestion/`, `dbt/` |
| Carte 3D | Trois vues (Raccorder, Territoire, Terrain), monde en tuiles, relief continu, curseur horaire des îles, comparaison épinglée, 60 images/s, ambiance sonore, bouton « Image » | `reporting/carte.py`, `carte.html`, `ingestion/hexagones.py` |
| Application | Fenêtre d'accueil (type de projet, jauge de puissance), une ou deux adresses, courbe de charge, parcours des cinq critères, rapport PDF, comparaison en CSV | `reporting/app.py` |
| Application Windows | `.zip` autonome, sans Python ni Java : base réduite aux tables lues, fonds de carte, licences | `infra/construire_windows.py`, `ingestion/export_app.py`, `reporting/lanceur.py` |
| PDF et charte | PDF court (3 pages) et visuel : tuile 3D de l'application (dessin vectoriel en ligne de commande), vue aérienne à 20 cm par pixel, graphiques vectoriels ; charte commune (papier clair, vert, Spectral et Inter) | `reporting/implantation_pdf.py`, `charte.py` |
| Démonstration | `demo` construit une base synthétique sans réseau, refaite quand les modèles dbt changent | `ingestion/demo.py` |
| Qualité | 836 tests sans réseau, couverture 94 % (plancher 92,5 %), sorties de référence figées, pannes des sources jouées, CI Ubuntu et Windows | `ingestion/tests/`, `.claude/scripts/verifier.py` |

### À surveiller

- **Zonage d'urbanisme** : retiré (l'API Carto de l'IGN répond 404 depuis le 12 novembre 2026). À rebrancher
  quand le Géoportail de l'urbanisme sera de nouveau joignable ; le critère foncier ne le lit plus.
- **PVGIS** : service fermé par le JRC jusqu'au 4 janvier 2027. Le solaire est dit « non évalué » d'ici là, y compris
  dans `implantation_dunkerque.pdf` et `rapport.png` (`docs/exemples/`), à régénérer à la réouverture.
- **Géorisques** : le rapport à l'adresse est instable ; repli sur GASPAR et le zonage WFS.
- **Fourchette de prix à 3 ans** : indicative tant que moins de 20 périodes sont contrôlées (8 aujourd'hui).
- **EDF SEI** : données jusqu'à 2024, sans Mayotte ; facteurs ADEME de décembre 2020.
- **DVF 2026** : pas encore publié.
- **Solarisation** : toiture des bâtiments existants (2028) en attente de décret ; Mayotte sans seuil de parking.
- **Procédures de raccordement** : listes de pièces relevées dans Enedis-NMO-RAC_005E v2 (3 septembre 2026) et la
  délibération CRE 2026-32 ; la CRE attend de RTE une évolution sur la maturité des projets, à reporter dès son
  approbation. La procédure d'EDF SEI (SEI REF 16) n'est pas reprise : son site refuse la lecture automatisée.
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
4. **Avril et octobre** : actualisation de DVF, puis `refresh`.
5. **Chaque printemps** : nouveaux millésimes Diplômes-Formation (Insee) et BMO (France Travail) dans `ingestion/config.py`.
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
| Délai HTA observé | Comparer le délai du projet au délai moyen de réalisation d'un soutirage en HTA (296 jours en 2025, objectif de 250) | Chiffre lu dans une reprise de la délibération CRE 2026-105 : le relire dans le texte de la CRE avant tout affichage |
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

## Décisions en vigueur

**Périmètre**
- Local et à la demande : aucune exécution planifiée, aucun hébergement.
- Sources : producteur officiel, licence ouverte, méthode publiée. Tout chiffre a sa source et sa limite ;
  « non disponible » plutôt qu'un chiffre inventé.
- Comparaison sans classement. Adresse refusée plutôt que devinée (score BAN sous 0,65, deux communes
  trop proches, code postal absent).
- Projet incohérent refusé : consommation supérieure à la puissance × 8 784 h.

**Données**
- Bronze : un Parquet n'est jamais écrasé (suffixe `-2`, `-3`…), puis `MERGE` DuckDB. Seeds recréés à chaque `dbt build`.
- Chaque sortie donne la date de chargement de ses sources ; au-delà de 45 jours, elle demande un `refresh`.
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
- Trafic : autoroutes concédées au dernier millésime, reste du réseau national au dernier millésime complet (2019).
- Site « compatible » : au moins 1 ha (ou `--surface`), non reconverti, hors zone A ou N, sans reconversion en
  logements ou renaturation ; rien sur la capacité au poste.

**Message sur le raccordement** (à tenir dans toute sortie)
- Le raccordement est un droit, sans priorité : le délai dépend de la file d'attente et de la saturation du poste, donc d'un calcul local que seule l'étude du gestionnaire fait.
- La montée en charge se déclare au gestionnaire ; le verdict suit son pic, que le réseau doit tenir.
- Réseau maillé : une zone prioritaire ou un poste voisin ne vaut pas capacité à l'adresse.

**Carte, application et PDF**
- Carte : page HTML autonome, three.js embarqué, grille hexagonale maison, fausses couleurs réservées à « Raccorder ».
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
