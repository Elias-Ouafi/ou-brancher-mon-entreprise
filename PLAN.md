# Plan du projet

Objectif : aider ceux qui décident dans une entreprise à juger s'il est judicieux de s'implanter à une adresse donnée.
Périmètre : la France (métropole, Corse, outre-mer), à la demande, en local. Ce fichier porte
l'état, la suite et les décisions en vigueur ; le [README](README.md) dit comment s'en servir.
Une étape terminée quitte « Prochaines étapes » et devient une ligne de « État » (skill `cloturer-etape`).

## Persona

**Toute personne qui a un pouvoir de décision dans une entreprise qui veut ouvrir une nouvelle antenne ou déplacer
ses locaux.** Toutes les tailles et tous les secteurs, bureaux et commerces compris ; les projets de 1 à 50 MW (data
center, recharge, industrie, logistique) en sont le cas le plus exigeant en électricité.

**Deux situations**

| Situation | Question de départ | Ce qui pèse en plus |
|---|---|---|
| Nouvelle antenne | Ce lieu apporte-t-il des clients ou des compétences ? | Marché local, recrutement sur place |
| Déménagement | Faut-il partir, et si oui, où ? | Garder les salariés, donc rester accessible depuis l'ancien site |

**Qui décide**, et ce que chacun vient chercher. La répartition des questions par fonction est un jugement de
synthèse : aucune étude lue ne la mesure.

| Décideur | Sa question | Ce que l'outil lui donne | Ce qu'il ne lui donne pas |
|---|---|---|---|
| Dirigeant ou propriétaire (tranche dans la majorité des cas) | Bonne idée ou non, et que faire ensuite ? | Conclusion, démarche suivante, `compare` | Taille du marché, clients et concurrents |
| Direction financière | Combien, et avec quel risque ? | Prix des locaux à l'achat, énergie, minimum du raccordement, coût du retard | Loyers, fiscalité locale, salaires, coût du déménagement |
| Ressources humaines | Pourrons-nous recruter et garder l'équipe ? | Diplômés à 45 min en voiture, recrutements techniques | Transports en commun, trajets des salariés actuels, cadre de vie |
| Immobilier, moyens généraux | Le terrain ou le local convient-il ? | Zonage, plans de prévention, friches, zones d'activité, obligations solaires | Locaux disponibles, état du bâtiment, stationnement |
| Opérations, technique, informatique | Le site peut-il fonctionner à la date voulue ? | Gestionnaire et délais de raccordement, eau, accès routier | Capacité du poste, débit internet |
| Direction du développement, réseau d'agences | Quel site parmi plusieurs ? | `compare`, `sites`, tissu économique | Potentiel commercial d'une zone |

Ils influencent sans décider, et reçoivent le rapport : conseil en immobilier, agence de développement, banque,
bailleur. Dès 50 salariés, le comité social et économique est consulté sur la marche générale de l'entreprise, dont les
conditions de travail ([Code du travail, L2312-8](https://code.travail.gouv.fr/code-du-travail/l2312-8)).

**Conséquences pour l'outil**

- Le lecteur n'est pas spécialiste de l'électricité : la conclusion d'abord, sans sigle non expliqué.
- Le rapport circule entre plusieurs décideurs : chacun doit y trouver sa réponse, avec la source et la limite.
- Puissance et consommation restent facultatives : un bureau ne les connaît pas toujours.

**Quand la puissance compte** : dès qu'un projet dépasse 1 MW environ, l'électricité peut éliminer un site, sans suffire
à le choisir (« Critères d'implantation »). Sous 250 kVA, le raccordement se fait en basse tension.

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

Ce que regardent les décideurs, d'après la littérature. Aucune étude ne donne de classement universel :
l'ordre change avec le type de site, et celui du tableau est un jugement de synthèse.

**Trois conditions éliminatoires**, avant toute comparaison : puissance raccordable à la date voulue, terrain
compatible (surface avec stationnement, zonage), hors zone inconstructible d'un plan de prévention.

| Rang | KPI | Mesure | Ce que l'outil en dit |
|---|---|---|---|
| 1 | Vivier de compétences | Personnes formées à 45 min ÷ postes à pourvoir | Les diplômés à 45 min, dits atout, dans la moyenne ou point faible, et rapportés aux postes avec `--postes` |
| 2 | Délai de mise en service | Mois, en fourchette : la plus longue des chaînes raccordement, autorisations et terrain, puis travaux | Délais nationaux côte à côte : raccordement HTA et HTB, instruction et délais constatés des autorisations ; rien sur le terrain, les recours ni les travaux |
| 3 | Coût complet propre au site | €/an : terrain, raccordement, transport, fiscalité locale, salaires, énergie | Postes réunis avec `--conso` et `--surface` : énergie (acheminement compris) et achat des locaux ; minimum du raccordement à part ; transport, fiscalité locale et salaires dits non chiffrés, sans total |
| 4 | Accès au marché et aux axes | Minutes | Entrée d'autoroute, port, aéroport et rail par la route, en voiture |
| 5 | Tissu économique | Établissements de la zone d'emploi, dont ceux du même secteur | Établissements et salariés de la commune et de la zone d'emploi, dont ceux du secteur du projet, en 17 secteurs ; consommation des entreprises voisines |
| 6 | Exposition aux risques | €/an ; à défaut, zonages touchés | Zonages |
| 7 | Carbone de l'électricité | tCO₂e/an | Facteur d'émission |

- Le délai passe au rang 1 si la puissance ou une autorisation peut bloquer le projet : cas courant d'un data
  center ou d'une industrie électro-intensive. Les rangs 2 à 4 sont trop proches pour que les enquêtes les départagent.
- Le marché et les transports passent devant la main-d'œuvre pour les entreprises de taille intermédiaire, les compétences
  viennent en tête pour des bureaux : l'ordre du tableau vaut d'abord pour l'industrie.
- Pas de note globale : un mauvais délai ne se compense pas par un bon carbone.

| Constat | Source | Limite |
|---|---|---|
| Le propriétaire et les directeurs généraux décident dans la majorité des cas ; une grande entreprise réunit direction générale, opérations, informatique et moyens généraux. Les préférences personnelles pèsent plus dans les petites | [Economic Insight pour le gouvernement britannique](https://assets.publishing.service.gov.uk/media/5c5b02ceed915d04148c3134/Drivers-of-firm-relocation.pdf), p. 8, 10 et 87 | Royaume-Uni ; 32 entreprises interrogées, échantillon non représentatif |
| L'expansion est le premier motif de déménagement pour 47 % des entreprises interrogées ; l'accès aux transports est le premier critère de lieu | Même étude, p. 8 et 9 | Idem |
| Critère « déterminant » pour une entreprise de taille intermédiaire : marché 54 %, transports 46 %, main-d'œuvre qualifiée 36 %, très haut débit 32 %, prix et disponibilité des locaux 27 %, impôts locaux 24 % | [Ifop pour le Sénat](https://www.senat.fr/fileadmin/Fichiers/Images/delegation/entreprise/112806_Presentation_17_septembre_Version_definitive.pdf), p. 7 | 401 dirigeants, juin et juillet 2015 ; ni petites entreprises ni grands groupes |
| Bureaux et services : ressources humaines parmi les deux premières priorités pour 58 % des dirigeants | [EY et ADI](https://ey.com/content/dam/ey-unified-site/ey-com/fr-fr/insights/real-estate-hospitality-construction/documents/ey-barometre-des-implantations-de-services-20220504.pdf), 2022, p. 3 et 7 | 265 dirigeants ; activités tertiaires seulement |
| Sept transferts d'établissements sur dix restent dans la même aire urbaine | [Insee Auvergne-Rhône-Alpes](https://www.insee.fr/fr/statistiques/8590767), 2025 | Lyon, Grenoble, Clermont-Ferrand et Saint-Étienne, de 2015 à 2020 |
| Industriels en France : foncier 55 %, compétences 50 %, infrastructures 49 %, marché 35 % | Bpifrance Le Lab 2024, édition Centre-Val de Loire, p. 25 | Déclaratif ; électricité absente de la liste publiée, sans que l'on sache si elle était proposée (édition nationale non lue) |
| Main-d'œuvre première pour 54 % des dirigeants, énergie pour 17 % ; chez les consultants, main-d'œuvre 100 et puissance électrique 99 sur 100 | Area Development 2026 | États-Unis ; 50 dirigeants, 67 consultants |
| Pour une usine, main-d'œuvre 3,65 sur 4, autoroute 3,54, rapidité des permis 3,42 et prévisibilité 3,35 | [Kimelberg et Williams 2013](https://doi.org/10.1111/grow.12003), p. 101 | États-Unis, 2005 ; 48 réponses ; aucune question sur l'électricité |
| Autoroute : effet positif dans 14 résultats sur 25 pour l'industrie, jamais négatif | [Champagne et Dubé 2023](https://doi.org/10.1016/j.tranpol.2022.11.015), p. 144 | Donne le signe de l'effet, pas son ampleur |
| Le tissu économique attire ; la densité générale semble peser plus que le même secteur | [Arauzo-Carod et al. 2010](https://doi.org/10.1111/j.1467-9787.2009.00625.x), p. 702-703 | Définitions variables selon les études |
| Le prix de l'électricité pèse pour la métallurgie, peu pour l'industrie moyenne | [Kahn et Mansur 2013](https://doi.org/10.1016/j.jpubeco.2013.03.002), p. 112 et 114 | Comtés américains ; en France, le prix ne dépend pas de la ville |

## État

| Domaine | Ce qui existe | Où |
|---|---|---|
| Réponses | `essentiel` (1,5 s hors lecture de l'urbanisme), `diagnose`, `compare` (2 à 6 adresses, sans classement), verdict en deux temps (conditions, puis ce qui départage) avec conclusion et démarche suivante, ordre selon `--activite` ; `compare` montre d'abord les différences ; adresse ambiguë ou approximative refusée | `ingestion/diagnostic/`, `ingestion/geocode.py`, `ingestion/comparaison.py` |
| Prix et facture | Tranches Eurostat, scénarios à 3 ans ; TURPE 7 HTA-BT et HTB 1 à 3 selon domaine, puissance et courbe de charge ; accise normale et réduite selon l'activité ; parts du CA et de la valeur ajoutée | `fct_prix_entreprise_tranche`, `ingestion/turpe.py`, seeds `turpe_*`, `accise_electricite` |
| Montée en charge et seuils | `--montee` : gestionnaire, domaine de tension et acheminement par année ; de 1 MW à plus, le projet de part et d'autre de 20 et 40 MW (`diagnose`) | `ingestion/diagnostic/lecture.py`, `lignes_facture.py` |
| Puissance à souscrire | Avec un an de `--courbe` en HTA ou HTB 1 : puissance par classe temporelle, dépassements et économie | `ingestion/turpe.py` |
| Stockage et solaire | Avec `--courbe` : batterie nécessaire pour réduire la pointe de 10 et 20 % ; avec `--solaire-kwc`, la même après production PVGIS | `ingestion/ecretage.py` |
| Raccordement flexible | En HTA et HTB : l'offre qui peut être demandée (Enedis, RTE, EDF SEI) et son échéance, sans gain chiffré | `ingestion/diagnostic/lignes_facture.py` |
| Carbone | Facteur ADEME par système électrique ; profil horaire des îles (EDF SEI) | `fct_carbone_territoire`, `fct_carbone_horaire_zni` |
| Raccordement | Gestionnaire et domaine de tension selon la puissance, zones industrielles de RTE (3 aux travaux lancés dès les autorisations, 7 sous condition de projets, 3 simples exemples), qualité de fourniture du département ; pièces du dossier par gestionnaire (Enedis en HTA, RTE en HTB, les deux en zone grise), distance maximale au poste source en HTA à partir de 5 MW (100/d : 8,3 km pour 12 MW) et volume national des projets raccordés à RTE (37 GW sous contrat, 29 GW en instruction, fin août 2026) dans `diagnose` | seeds `seuils_raccordement`, `zones_raccordement_rte`, `gestionnaires_zni`, `fct_continuite_departement`, `ingestion/diagnostic/lignes_facture.py` |
| Coût du raccordement | Minimum d'après les barèmes : en HTA, distance à la ligne d'Enedis la plus proche et prix de l'extension, réfaction déduite ; en HTB, quote-part de RTE dans sept zones. Non chiffré en Corse, en outre-mer et chez une entreprise locale de distribution (`essentiel`, `diagnose`, `compare`, verdict) | seeds `bareme_raccordement_hta`, `quotes_parts_rte`, `ingestion/reseau_hta.py` |
| Délai de mise en service | En HTA et HTB : raccordement (296 jours en moyenne chez Enedis ; 2 à 7 ans en HTB) et autorisations (repères de l'administration, délais constatés de 2017 à 2019), chacun avec sa source (`diagnose`, `compare`) ; raccordement non disponible en Corse et outre-mer | seed `delais_mise_en_service`, `ingestion/diagnostic/lignes_facture.py` |
| Coût du retard | Avec `--marge-mensuelle` : marge non réalisée par mois, et sur l'écart entre délai attendu et délai long (HTA, HTB, enregistrement) (`diagnose`, `compare`) | seed `delais_mise_en_service`, `ingestion/diagnostic/lignes_facture.py` |
| Risques | GASPAR, plans de prévention, zonage sismique (WFS), voisinage Géorisques (argiles, cavités, Seveso, ICPE, sols pollués) | `fct_risques_commune`, `ingestion/georisques.py` |
| Terrain et plans de prévention à l'adresse | Zone d'urbanisme au point et périmètres des plans de prévention (servitudes PM1 et PM3) à 250 m, lus à la demande ; sur 80 friches de communes à plan approuvé : zonage obtenu pour 75, 0,64 s de temps médian | `ingestion/urbanisme.py` |
| Foncier et site | Friches, zones d'activité, réseaux de chaleur, prix des locaux (DVF), bâtiment et solaire, obligations de solarisation, vue aérienne datée, accès routier (entrée d'autoroute comprise) | `ingestion/zones_activite.py`, `solaire.py`, `image_site.py`, `acces_routier.py`, `extract_*.py` |
| Demande de recharge | Points de charge ouverts au public à 10 km, trafic de la section du réseau national la plus proche (`diagnose`) | `ingestion/extract_mobilite.py` |
| Aires de repos ou de service | Pour un projet de recharge, sur le continent : les trois plus proches à moins de 5 km (BD TOPO) et la procédure de raccordement d'Enedis propre aux autoroutes concédées (`diagnose`, `compare`, critère Trafic) | `ingestion/zones_activite.py`, `ligne_aires` dans `ingestion/diagnostic/lignes_site.py` |
| Recherche de sites | `sites` : friches et sites clés en main d'un département compatibles avec le projet, sans classement | `ingestion/sites.py` |
| Eau et main-d'œuvre | Arrêtés VigiEau, zones de répartition des eaux ; diplômés dans l'isochrone de 45 min, situés parmi les établissements français (atout, dans la moyenne, point faible) et rapportés aux postes du projet avec `--postes` (`diagnose`, `compare`), recrutements techniques | `ingestion/eau.py`, `main_oeuvre.py`, `infra/calibrer_vivier.py` |
| Pôles de formation | Étudiants inscrits par commune (universités, écoles, lycées) à la dernière rentrée, d'au moins 3 000 sur le continent et 1 000 en Corse et outre-mer ; carte seulement | `ingestion/extract_main_oeuvre.py`, `fct_poles_formation` |
| Coût du site | Postes chiffrés (énergie avec `--conso`, achat des locaux avec `--surface`) et postes manquants, sans total (`diagnose`, `compare`) | `couts_site` dans `ingestion/diagnostic/modeles.py` |
| Tissu économique | Établissements et salariés (Insee, Flores 2024) de la commune et de sa zone d'emploi, premiers secteurs, et secteur du projet avec `--activite`, face à la France (`diagnose`, `compare`) | `ingestion/extract_tissu.py`, `fct_tissu_economique`, `zone_emploi_commune`, seed `dim_secteur_a17` |
| Consommation par commune | Industrie et tertiaire raccordés à Enedis, par commune, secteur et année depuis 2011 ; sert au modèle d'implantation, aucune sortie ne l'affiche | `fct_conso_activite_commune` |
| Entreprises voisines | Consommation Enedis par commune et à l'adresse, profils de charge réels (> 250 kVA) | `fct_conso_entreprises_*`, `profils_charge_reels` |
| Permis d'activité | Permis d'industrie et d'entrepôt depuis 2013 (Sitadel), par commune en vigueur et par année ; surfaces par commune et année depuis 2002, pour le modèle d'implantation seulement ; `diagnose` compte ceux de 5 000 m² ou plus des cinq dernières années complètes, dans la commune et à 15 km | `ingestion/extract_sitadel.py`, `fct_permis_activite_commune`, `surfaces_activite_commune` |
| Salariés par commune | Salariés du privé de l'industrie et de la logistique, par commune en vigueur et par année depuis 2006 (Urssaf) ; sert au modèle d'implantation, aucune sortie ne l'affiche | `ingestion/extract_main_oeuvre.py`, `salaries_activite_commune` |
| Modèle d'implantation | Table d'apprentissage (commune × fenêtre de 3 ans, 2017, 2020 et 2023) avec test dbt contre les fuites du futur ; référence et moyenne de trois modèles (logistique, arbres boostés, forêt) évaluées ; conditions d'arrêt non tenues, donc rien d'affiché ; lien avec la consommation électrique mesuré | `fct_apprentissage_implantation`, `ingestion/modele_implantation.py`, `lien_electricite.py` |
| Données | Médaillon bronze Parquet + `MERGE`, silver en vues, couche intermédiaire, gold, étoile (5 dimensions `dim_*`, 9 faits `fct_etoile_*`) ; grain écrit pour l'étoile et l'intermédiaire, unicité testée sur chaque modèle et chaque source ; `refresh` charge tout | `ingestion/`, `dbt/` |
| Règles de calcul | Six tests unitaires dbt (prix, locaux, coût horaire, carbone) ; le TURPE, calculé en Python, a les siens dans `test_turpe.py` | `dbt/models/gold/_tests_unitaires.yml` |
| Barèmes | Versions du TURPE et de l'accise gardées par snapshot ; aucune sortie ne les lit | `dbt/snapshots/`, schéma `historique` |
| Métriques | Sept métriques MetricFlow sur l'étoile, pour la démonstration | `dbt/models/semantique/` |
| Stockage | Warehouse sans index, compacté à la fin de `refresh` ; Parquet réutilisé quand la source n'a pas changé | `ingestion/compactage.py`, `transform.py` |
| Carte 3D | Deux vues (Raccorder, Territoire), monde en tuiles, cases en plateaux à talus, massifs, forêts et parcelles, maquettes détaillées par filière, pôle de fret et site, pôles de formation, zone à 45 min et entrée d'autoroute de l'adresse, curseur horaire des îles, comparaison épinglée, soleil et ciel réglés par vue, reflets du ciel sur les maquettes et le verre, ombres à pénombre constante et ombre de contact sous les maquettes (les pièces animées n'en portent pas), textures PBR sur les maquettes et la roche, étalonnage de « Territoire », grain calculé sur le sol et la mer (discret dans « Raccorder »), arbres réduits à une silhouette vus de loin, image calculée en 12 à 22 ms selon le zoom sur une puce graphique intégrée, son bref au clic sur une case, bouton « Image » | `reporting/carte.py`, `carte.html`, `ingestion/hexagones.py` |
| Modèles Blender de la carte | 24 types de tuiles à trois niveaux (socle à gradins, balises, contenu), pour la production, les accès, le territoire et les critères de l'adresse ; pièces communes (coques blanches, tours plantées, écolodges, serres, arbres solaires, véhicules, ouvrages), tuile de l'adresse, bâtiment de l'entreprise et son halo, massifs, arbres ; versions détaillée et lointaine ; sept matières PBR, pièces répétées en instances | `infra/modeliser_carte.py`, `infra/tuiles_carte.py`, `infra/matieres_carte.py`, `reporting/modeles/carte.glb` |
| Application | Fenêtre d'accueil (type de projet, jauge de puissance), une ou deux adresses, courbe de charge, parcours des critères en deux temps, rapport PDF, comparaison en CSV | `reporting/app.py` |
| Application Windows | `.zip` autonome, sans Python ni Java : base réduite aux tables lues, fonds de carte, licences | `infra/construire_windows.py`, `ingestion/export_app.py`, `reporting/lanceur.py` |
| PDF et charte | PDF court (3 pages) et visuel : tuile 3D de l'application (dessin vectoriel en ligne de commande), vue aérienne à 20 cm par pixel, graphiques vectoriels ; charte commune (papier clair, vert, Spectral et Inter) | `reporting/implantation_pdf.py`, `charte.py` |
| Démonstration | `demo` construit une base synthétique sans réseau, refaite quand les modèles dbt changent | `ingestion/demo.py` |
| Épreuve | 20 adresses et leur conclusion attendue (zones d'activité, zones naturelles, plans de prévention, Corse, outre-mer) | `.claude/scripts/epreuve.py` |
| Qualité | 1010 tests sans réseau, couverture 95 % (plancher 92,5 %), sorties de référence figées, pannes des sources jouées, CI Ubuntu et Windows | `ingestion/tests/`, `.claude/scripts/verifier.py` |

## Prochaines étapes

Une seule liste, dans l'ordre où la prendre. « À faire » : décidé ; « Piste » : à retenir si la condition est remplie ;
« En attente » : ne pas reprendre sans décision. Aucune étape n'est engagée. Une nouvelle donnée n'entre que si sa source
existe en open data officiel (skill `nouvelle-source`).

| N° | Étape | Statut | Ce qu'elle apporterait | Condition |
|---|---|---|---|---|
| 1 | Tuile « Prix des locaux » lisible sans légende | À faire | Comprendre d'un coup d'œil qu'il s'agit du prix de bureaux et d'entrepôts ; le médaillon « € » est mal intégré et les bâtiments ne disent rien du sujet | Médaillon retiré, sujet porté par les bâtiments ; lisible aux trois niveaux et en version lointaine |
| 2 | Bâtiment universitaire de la tuile « Formation » | À faire | Une université reconnaissable et soignée : corps de pierre claire à corniches, portique à colonnes et fronton vert-de-gris, grand dôme nervuré sur tambour à colonnade et lanternon, jardin clos d'ifs taillés et de vases | Pièce `faculte` de `infra/modeliser_carte.py` ; s'inspirer de l'image de référence sans la copier |
| 3 | Retrait des panneaux solaires sur poteau | À faire | Des tuiles qui ne montrent que leur sujet : ces arbres solaires décorent les niveaux 2 et 3 de presque tous les types | Pièce `arbre_solaire` retirée des tuiles, des modèles et des instances de `carte.html` ; les panneaux au sol de la filière solaire restent |
| 4 | Intensité carbone horaire du continent | Piste | Courbe horaire comme pour les îles | éCO2mix (RTE, officiel) ; ajouterait une source à la demande ou un bronze, jamais un fournisseur privé |
| 5 | Extension internationale | En attente | Zones de prix (Italie, pays nordiques), Royaume-Uni, États-Unis. Pour l'Europe de l'Ouest, l'ordre de facilité des données : Pays-Bas, Belgique, Espagne, Autriche, Luxembourg, Suisse, Portugal, Allemagne, Royaume-Uni, Irlande, Italie | Il manque un jeton ENTSO-E et les contours des zones de prix |
| 6 | Modèle d'implantation | En attente | Rien d'établi : il dit où les projets vont, pas si l'adresse convient | Aucun essai de plus : son gain n'est pas établi |

## Modèle prédictif d'implantation (gain non établi)

Le modèle classe un peu mieux qu'un simple tri des communes sur leurs permis passés, sans retrouver plus de communes, et sa
calibration est à la limite des bornes : aucune sortie n'affiche de probabilité. Cette section garde la cible, les mesures et les sources.

### Ce que le modèle peut prédire

**Non** : « ce lieu a la capacité électrique pour mon projet ». Aucune source ouverte trouvée ne donne, par
poste, la capacité en soutirage, les demandes refusées ou les délais obtenus. Sans ces réponses passées, un
modèle n'a rien à apprendre ; entraîné sur les critères du verdict, il ne ferait que recopier nos règles.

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

### Variables essayées sans gain

Écart de précision moyenne quand on ajoute une famille de variables au modèle ; intervalle à 95 % par département.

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
| Zonage d'urbanisme (Géoportail de l'urbanisme, IGN) | Terrain constructible pour l'activité | L'API répond ; zonage actuel, sans historique : inutilisable pour apprendre |
| Zones d'activité (BD TOPO, IGN) | Surface d'activité par commune | Lue aujourd'hui autour d'une adresse ; extraction nationale à étudier |
| Surface industrielle existante ([CORINE Land Cover](https://www.statistiques.developpement-durable.gouv.fr/corine-land-cover-0), SDES) | Zones industrielles et commerciales de la commune en 2012 et 2018 | Licence à vérifier ; maille grossière pour les petites communes |
| Fonciers à usage d'activités ([FUSAC](https://www.data.gouv.fr/datasets/fusac-base-nationale-des-fonciers-a-usage-dactivites), Cerema) | Contours des terrains d'activité | Licence Ouverte 2.0 ; éditions 2023 à 2025 seulement. Le champ `site_creation_date` (année de création du site) permettrait de reconstituer le passé : **à vérifier**, son remplissage et son calcul ne sont pas documentés. Vacance annoncée absente |
| Communes desservies par une entreprise locale de distribution | Distinguer consommation inconnue et absence d'entreprise | Liste officielle à trouver |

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

## Décisions en vigueur

**Périmètre**
- Local et à la demande : aucune exécution planifiée, aucun hébergement.
- Sources : producteur officiel, licence ouverte, méthode publiée. Tout chiffre a sa source et sa limite ;
  « non disponible » plutôt qu'un chiffre inventé.
- Comparaison sans classement, y compris pour une probabilité issue d'un modèle : pour information, hors verdict et sans tri.
- Adresse refusée plutôt que devinée (score BAN sous 0,65, deux communes
  trop proches, code postal absent).
- `compare` : la conclusion, puis les lignes qui diffèrent, puis les lignes identiques regroupées.
- Projet incohérent refusé : consommation supérieure à la puissance × 8 784 h.

**Données**
- Bronze : un Parquet n'est jamais écrasé (suffixe `-2`, `-3`…), puis `MERGE` DuckDB. Seeds recréés à chaque `dbt build`.
- Bronze : pas de nouveau Parquet pour un contenu identique au dernier du jeu ; la date de chargement avance dans DuckDB seulement.
- Warehouse : pas de clé primaire, dont l'index pèse près d'un tiers de la base ; l'unicité tient à la fusion et à un test dbt.
- Silver en vues, sauf `prix_entreprises`, copiée dans l'application Windows. Les tables gold restent des tables, l'application
  ne copiant pas les vues.
- Intermédiaire : seulement pour un gold illisible ; `fct_apprentissage_implantation` est le seul cas.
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
- Sources à la demande (urbanisme, eau, voisinage, solaire, itinéraires) : jamais stockées ; une panne est dite dans sa
  section. Celle de l'urbanisme laisse le terrain « non évalué » et ramène les risques à la commune.
- Distance à un poste RTE ou EDF exclue : coordonnées retirées en 2026 pour sécurité publique.

**Règles métier**
- Carbone : verdict sur le facteur ADEME en cycle de vie, seuil de 100 gCO₂e/kWh (taxonomie).
- Verdict : les conditions (raccordement, terrain, risques) font seules la conclusion, avec le carbone en Corse et
  outre-mer ; ce qui départage et ce qui est identique partout restent pour information.
- Terrain : zone agricole, naturelle ou à urbaniser fermée dite « obstacle » seulement si l'adresse a un numéro ; sinon « à vérifier ».
- Risques « à vérifier » sous un plan de prévention approuvé ou prescrit. L'alerte ne tombe que si l'adresse a un numéro, est à
  plus de 250 m de tout périmètre, et si chaque plan déclaré par GASPAR est publié ; sinon la règle de la commune s'applique.
- Critère non lu : dit « non évalué » dans la conclusion, jamais « favorable » par défaut.
- Ordre de ce qui départage : fixé par activité, dit « jugement de synthèse ».
- Vivier de compétences : atout à partir de 760 000 diplômés à 45 min, point faible sous 130 000. Ce sont les quarts haut et bas de la
  même mesure (Insee, recensement 2023 ; isochrones IGN) autour de 500 communes tirées au prorata de leurs établissements ; médiane
  285 000. Hors conclusion, même pour un point faible ; ni le métier cherché ni la taille du projet n'y entrent. La tuile
  « Compétences » de la carte prend les mêmes seuils.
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
- Coût du raccordement : toujours « au moins », jamais un total. Un prix d'Enedis ne se donne que dans une commune où
  Enedis publie des entreprises raccordées, car ses lignes traversent aussi des communes d'entreprises locales
  (Grenoble). Fourchette sur les deux zones tarifaires, faute de charger les unités urbaines ; au-delà de 0,5 MW, le prix
  au kilomètre depuis le poste source accompagne le montant. La quote-part de RTE reste au conditionnel : la zone
  est une liste de postes, pas de communes.
- Coût du site : postes chiffrés et postes manquants côte à côte, sans total tant que le raccordement complet n'est pas connu ;
  coût annuel et achat jamais additionnés.
- Coût du retard : mois de retard × marge déclarée, sans total ni prévision ; aucun montant sur un délai sans durée attendue.
- Aires de repos ou de service : pour la recharge seulement, hors verdict. Une aire a rarement une adresse à elle : les plus
  proches sont citées avec la règle à suivre, sans conclure que le projet y est, sauf si le point tombe dans le contour.
- Trafic : autoroutes concédées au dernier millésime, reste du réseau national au dernier millésime complet (2019).
- Site « compatible » : au moins 1 ha (ou `--surface`), non reconverti, hors zone A ou N, sans reconversion en
  logements ou renaturation ; rien sur la capacité au poste.

**Message sur le raccordement** (à tenir dans toute sortie)
- Le raccordement est un droit, sans priorité : le délai dépend de la file d'attente et de la saturation du poste, donc d'un calcul local que seule l'étude du gestionnaire fait.
- La montée en charge se déclare au gestionnaire ; le verdict suit son pic, que le réseau doit tenir.
- Grands permis et électricité : dire que la consommation progresse plus dans ces communes, jamais que les permis en sont la cause.
- Seuils de 20 et 40 MW indicatifs : la tension réelle dépend du poste source. En HTA, un consommateur est limité à la plus petite valeur entre 40 MW
  et 100/d (d : km de réseau jusqu'au poste source) ; cette distance n'est pas calculée.
- File d'attente : volume national de RTE seulement, avec sa limite ; jamais un délai ni une saturation à l'adresse.
- Réseau maillé : une zone prioritaire ou un poste voisin ne vaut pas capacité à l'adresse.

**Carte, application et PDF**
- Carte : page HTML autonome, three.js embarqué, grille hexagonale maison, fausses couleurs réservées à « Raccorder », qui garde une lumière neutre ;
  elle s'ouvre sur « Territoire ».
- Pôles de formation : pour information, hors verdict ; ils disent où l'on forme, pas qui est disponible. Les communes d'une
  même case s'additionnent ; campus à l'étranger écartés.
- Zone à 45 min : contour de l'IGN, enclaves non tracées, arrêté à la frontière ; il ne sort que sur la carte, pas en JSON.
  La clientèle n'est pas mesurée : les habitants de la zone n'en sont qu'un repère.
- Maquettes : un maillage par variante, partagé ; chacune se pose sur le point le plus haut du sol qu'elle couvre, son assise
  descend au plus bas. Sous 70 pixels à l'écran, une version lointaine la remplace : moins de facettes, sans les pièces minuscules.
  Architecture commune d'inspiration Anno 2205, solarpunk et Humankind (coques blanches, verre, toits plantés, arbres solaires),
  sauf les friches.
- Niveaux des tuiles : trois par type, pour l'importance et non la qualité ; seuils pris dans la répartition des données, repères de
  lecture sans valeur officielle, affichés en légende. Les tuiles d'une case ne se touchent pas.
- Un critère non évalué n'a ni tuile ni ligne dans la fiche ; « Sources et limites » le nomme.
  Parcelles, arbres, détail des bâtiments et mouvements sont un décor, et la légende le dit.
- Modèles Blender : le script est la source, le `.glb` son résultat. Le nom d'une matière est une teinte de la charte de la
  carte (« * » lueur, « % » verre, `accent` au choix de la pose) ; les creux sont assombris dans les couleurs de sommets.
  Une tuile est un nœud et ses pièces ; une pièce animée y nomme son mouvement, que `carte.html` calcule.
- Textures PBR : calculées dans Blender, sans fichier tiers ; « @roche » à la fin d'un nom de matière désigne la texture. Projetées
  en boîte, sans dépliage, et ramenées à leur moyenne : elles ne changent pas la teinte d'une pièce.
- Instances : les onze pièces les plus répétées (arbres, balises, conteneurs, halles, étages) partagent un maillage pour toute la carte ;
  le reste d'une maquette est fondu en un seul. Tout instancier multiplierait les appels de dessin.
- Étalonnage : ASC CDL réglé dans Blender, lu dans le `.glb`, appliqué par chaque matière sans seconde passe ; nul dans « Raccorder ».
- Sons : enregistrements réels CC0, licence relue sur la page d'origine, même niveau moyen ; aucun son synthétisé.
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
