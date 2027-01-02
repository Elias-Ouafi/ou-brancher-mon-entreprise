# Plan du projet

Objectif : Aider les décideurs d'une entreprise à juger s'il est judicieux de s'implanter à une adresse donnée.
Périmètre : la France (métropole, Corse, outre-mer), et quelques critères dans l'UE, au Royaume-Uni et en Suisse.
L'analyse est locale et à la demande ; seule une démo statique de la carte peut être en ligne. Ce fichier porte l'état, la suite et
les décisions en vigueur ; le [README](README.md) dit comment s'en servir.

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

## Critères d'implantation

| Rang | KPI | Mesure | Ce que l'outil en dit |
|---|---|---|---|
| 1 | Vivier de compétences | Personnes formées à 45 min ÷ postes à pourvoir | Les diplômés à 45 min, dits atout, dans la moyenne ou point faible, et rapportés aux postes avec `--postes` |
| 2 | Délai de mise en service | Mois, en fourchette : la plus longue des chaînes raccordement, autorisations et terrain, puis travaux | Délais nationaux côte à côte : raccordement HTA et HTB, instruction et délais constatés des autorisations ; rien sur le terrain, les recours ni les travaux |
| 3 | Coût complet propre au site | €/an : terrain, raccordement, transport, fiscalité locale, salaires, énergie | Postes réunis avec `--conso` et `--surface` : énergie (acheminement compris) et achat des locaux ; minimum du raccordement à part ; transport, fiscalité locale et salaires dits non chiffrés, sans total |
| 4 | Accès au marché et aux axes | Minutes | Entrée d'autoroute, port, aéroport et rail par la route, en voiture |
| 5 | Tissu économique | Établissements de la zone d'emploi, dont ceux du même secteur | Établissements et salariés de la commune et de la zone d'emploi, dont ceux du secteur du projet, en 17 secteurs ; consommation des entreprises voisines |
| 6 | Exposition aux risques | €/an ; à défaut, zonages touchés | Zonages |
| 7 | Carbone de l'électricité | tCO₂e/an | Facteur d'émission |
| 8 | Survie à 3 ans | Établissements comparables encore actifs 3 ans après l'ouverture ÷ ouverts, zone d'emploi face à la France à activités égales | La part observée et son effectif, dits « plus », « comme » ou « moins qu'en France » ; aucune probabilité pour le projet |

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
| Réponses | `essentiel` (1,5 s hors lecture de l'urbanisme), `diagnose`, `compare` (2 à 6 adresses, sans classement), verdict en deux temps (conditions, puis ce qui départage) ouvert par la survie à 3 ans et le compte des critères (favorables, à vérifier, défavorables, non évalués), puis conclusion et démarche suivante, ordre selon `--activite` ; `compare` montre d'abord les différences ; adresse ambiguë ou approximative refusée | `ingestion/diagnostic/`, `ingestion/geocode.py`, `ingestion/comparaison.py` |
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
| Foncier et site | Friches, zones d'activité, réseaux de chaleur, prix des locaux (DVF) dit atout, dans la moyenne ou point faible face à la médiane nationale (1 429 €/m², 219 564 ventes, 2021 à 2025), bâtiment et solaire, obligations de solarisation, vue aérienne datée, accès routier (entrée d'autoroute comprise) | `ingestion/zones_activite.py`, `solaire.py`, `image_site.py`, `acces_routier.py`, `extract_*.py` |
| Demande de recharge | Points de charge ouverts au public à 10 km, trafic de la section du réseau national la plus proche (`diagnose`) | `ingestion/extract_mobilite.py` |
| Aires de repos ou de service | Pour un projet de recharge, sur le continent : les trois plus proches à moins de 5 km (BD TOPO) et la procédure de raccordement d'Enedis propre aux autoroutes concédées (`diagnose`, `compare`, critère Trafic) | `ingestion/zones_activite.py`, `ligne_aires` dans `ingestion/diagnostic/lignes_site.py` |
| Prix des locaux à l'adresse | Avec `--surface` et une adresse à la voie : prix au m², coût d'achat et fourchette estimés d'après les 100 ventes les plus proches (`essentiel`, `diagnose`, `compare`, coût du site) ; entraîné par `refresh`, lu sans scikit-learn en 0,1 s environ | `ingestion/modele_prix_locaux.py`, `prix_locaux.py`, table `gold.modele_prix_locaux` |
| Recherche de sites | `sites` : friches et sites clés en main d'un département compatibles avec le projet, sans classement | `ingestion/sites.py` |
| Eau et main-d'œuvre | Arrêtés VigiEau, zones de répartition des eaux ; diplômés dans l'isochrone de 45 min, situés parmi les établissements français (atout, dans la moyenne, point faible) et rapportés aux postes du projet avec `--postes` (`diagnose`, `compare`), recrutements techniques | `ingestion/eau.py`, `main_oeuvre.py`, `infra/calibrer_vivier.py` |
| Pôles de formation | Étudiants inscrits par commune (universités, écoles, lycées) à la dernière rentrée, d'au moins 3 000 sur le continent et 1 000 en Corse et outre-mer ; carte seulement | `ingestion/extract_main_oeuvre.py`, `fct_poles_formation` |
| Coût du site | Postes chiffrés (énergie avec `--conso`, achat des locaux avec `--surface`) et postes manquants, sans total (`diagnose`, `compare`) | `couts_site` dans `ingestion/diagnostic/modeles.py` |
| Tissu économique | Établissements et salariés (Insee, Flores 2024) de la commune et de sa zone d'emploi, premiers secteurs, et secteur du projet avec `--activite`, face à la France (`diagnose`, `compare`) | `ingestion/extract_tissu.py`, `fct_tissu_economique`, `zone_emploi_commune`, seed `dim_secteur_a17` |
| Hors de France | Commande `europe` : prix et carbone moyens du pays (UE-27, Royaume-Uni, Suisse), face à la France ; dans onze pays, les critères de l'adresse que « Ordre des pays » dit affichés : survie à 3 ans de la région face à son pays, diplômés du supérieur, prix ou loyers des locaux (à défaut, terrain ou logement), puissance des postes au Portugal et dans une partie du Royaume-Uni | `ingestion/europe.py`, `regions_ue.py`, `extract_diplomes_ue.py`, `extract_voisins.py`, `extract_omi.py`, `fct_pays_ue`, `fct_survie_region_ue`, `fct_diplomes_commune_ue`, `fct_prix_locaux_italie`, `fct_valeurs_locatives`, `fct_reperes_ue`, `fct_puissance_postes_ue`, vues silver du même domaine, seeds `regions_italie`, `regions_pays_bas`, `regions_communes_ue`, `communes_belgique` |
| Consommation par commune | Industrie et tertiaire raccordés à Enedis, par commune, secteur et année depuis 2011 ; sert au modèle d'implantation, aucune sortie ne l'affiche | `fct_conso_activite_commune` |
| Entreprises voisines | Consommation Enedis par commune et à l'adresse, profils de charge réels (> 250 kVA) | `fct_conso_entreprises_*`, `profils_charge_reels` |
| Permis d'activité | Permis d'industrie et d'entrepôt depuis 2013 (Sitadel), par commune en vigueur et par année ; surfaces par commune et année depuis 2002, pour le modèle d'implantation seulement ; `diagnose` compte ceux de 5 000 m² ou plus des cinq dernières années complètes, dans la commune et à 15 km | `ingestion/extract_sitadel.py`, `fct_permis_activite_commune`, `surfaces_activite_commune` |
| Salariés par commune | Salariés du privé de l'industrie et de la logistique, par commune en vigueur et par année depuis 2006 (Urssaf) ; sert au modèle d'implantation, aucune sortie ne l'affiche | `ingestion/extract_main_oeuvre.py`, `salaries_activite_commune` |
| Modèle d'implantation | Table d'apprentissage (commune × fenêtre de 3 ans, 2017, 2020 et 2023) avec test dbt contre les fuites du futur ; référence et moyenne de trois modèles (logistique, arbres boostés, forêt) évaluées ; conditions d'arrêt non tenues, donc rien d'affiché ; lien avec la consommation électrique mesuré | `fct_apprentissage_implantation`, `ingestion/modele_implantation.py`, `lien_electricite.py` |
| Survie à 3 ans | Part des établissements employeurs de sociétés commerciales ouverts dans la zone d'emploi de 2018 à 2022 et encore actifs trois ans après, face à la France à activités égales, selon `--activite` (Insee, Sirene ; `essentiel`, `diagnose`, `compare`, fiche) ; pour information | `ingestion/extract_sirene.py`, `ouvertures_sirene`, `fct_survie_zone_emploi` |
| Communes comparables | Cinq à huit communes semblables par habitants, salariés, activités et habitants à 30 km, avec la survie à 3 ans de leur zone d'emploi ; 10 404 communes couvertes, soit 68 % des salariés de France continentale ; ni les plus grandes villes ni une grande partie de la banlieue parisienne (`diagnose`, `compare` en JSON, fiche) | `fct_profil_commune`, `fct_communes_comparables` |
| Niveau de preuve | Chaque critère dit d'où vient sa réponse : mesuré à l'adresse, mesuré à la commune ou à la zone, repère national, ou non évalué (JSON, texte, Markdown, PDF, fiche) | `PREUVES` dans `ingestion/diagnostic/verdict.py` |
| Modèle de survie | Ouvertures de 2008 à 2022 par commune, code NAF complet, type et année, avec test dbt contre les fuites du futur ; régression logistique, arbres boostés et leur moyenne, retenue, face à l'activité seule, puis à l'activité et à la zone ; essais sur quatre années d'ouvertures ; gain du lieu faible, fiabilité non tenue, donc aucune probabilité affichée | `fct_apprentissage_survie`, `python -m ingestion.modele_survie` |
| Données | Médaillon bronze Parquet + `MERGE`, silver en vues, étoile écrite une fois en silver (dimensions `dim_*`, 10 faits `fct_*` au grain le plus fin), couche intermédiaire, gold ; grain écrit pour l'étoile et l'intermédiaire, unicité testée sur chaque modèle et chaque source ; `refresh` charge tout | `ingestion/`, `dbt/` |
| Manifeste des sources | URL, SHA-256, taille et date de chaque fichier téléchargé par `refresh`, rattachés au chargement bronze et lisibles depuis la fiche ; « non disponible » pour un jeu chargé sans lui | `ingestion/manifeste.py`, `bronze.manifeste_sources` |
| Règles de calcul | Sept tests unitaires dbt (prix, locaux, coût horaire, carbone, ordres de grandeur) ; le TURPE, calculé en Python, a les siens dans `test_turpe.py` | `dbt/models/gold/_tests_unitaires.yml` |
| Barèmes | Versions du TURPE et de l'accise gardées par snapshot ; aucune sortie ne les lit | `dbt/snapshots/`, schéma `historique` |
| Métriques | Sept métriques MetricFlow sur l'étoile et le bilan journalier de gold, pour la démonstration | `dbt/models/semantique/` |
| Stockage | Warehouse sans index, compacté à la fin de `refresh` ; Parquet réutilisé quand la source n'a pas changé | `ingestion/compactage.py`, `transform.py` |
| Carte 3D | Deux vues aux mêmes tuiles (Décider, colorée par la survie à 3 ans de la zone d'emploi ; Territoire), monde en tuiles avec les chiffres de 28 pays au clic, cases en plateaux à talus, massifs, forêts et parcelles, maquettes détaillées par filière, pôle de fret et site, pôles de formation, zone à 45 min et entrée d'autoroute de l'adresse, curseur horaire des îles, comparaison épinglée, soleil et ciel réglés par vue, reflets du ciel sur les maquettes et le verre, ombres à pénombre constante et ombre de contact sous les maquettes (les pièces animées n'en portent pas), textures PBR sur les maquettes et la roche, étalonnage de « Territoire », grain calculé sur le sol et la mer (discret dans « Décider »), arbres réduits à une silhouette vus de loin, bâtiment de l'adresse dont le cercle et l'antenne prennent la couleur de la décision, musique d'ambiance selon la conclusion, brume animée hors de la case choisie et de celles qui lui sont liées, liseré vert sur une voisine mieux notée, montrée dans la fiche à côté de la case choisie, liste de la case triée par importance, seules les villes des adresses et les chefs-lieux de région nommés sur la carte, fiche d'analyse repliable à critères dépliables, image calculée en 20 ms environ pendant un déplacement à 1 024 × 768 points et 27 ms à 1 920 × 1 080 sur une région, davantage à l'arrêt et sur la France entière (puce graphique intégrée, attente du GPU comprise), son bref au clic sur une case, bouton « Image », communes comparables et fichiers sources repliés au bas de la fiche | `reporting/carte.py`, `carte.html` (squelette), `page_carte/` (modules et styles), `contrat_carte.py`, `ingestion/hexagones.py` |
| Démo en ligne | `vitrine` construit un dossier statique de 7 Mo à publier à la main : cinq adresses d'exemple, sources datées, licences jointes, lien qui rouvre la même vue ; une source en panne bloque la construction, sauf `--brouillon`. Pas encore en ligne | `reporting/vitrine.py`, `page_vitrine/` |
| Aperçu de partage | Balises Open Graph et Twitter de la démo, image de 1 200 × 630 pixels prise dans la carte ; adresse de la démo sur l'image exportée depuis elle | `infra/image_partage.py`, `reporting/page_vitrine/partage.html` |
| Vidéo de 30 secondes | Rendue image par image depuis la démo : 1 920 × 1 080, 30 images par seconde, sans son, moins de 10 Mo, avec un aperçu animé ; une démo incomplète est refusée, sauf `--brouillon`, qui marque chaque image. Version définitive pas encore rendue | `infra/video_carte.py` |
| Modèles Blender de la carte | 24 types de tuiles hexagonales à trois niveaux (socle à gradins vert, rouge ou noir selon l'avis, balises, contenu), pour la production, les accès, le territoire et les critères de l'adresse ; pièces communes (coques blanches, tours plantées, immeubles de bureaux, écolodges, véhicules, ouvrages), université à dôme et portique, tuile de l'adresse, bâtiment de l'entreprise et son halo, massifs, arbres ; versions détaillée et lointaine, plus les détails de 41 pièces, visibles de près seulement ; sept matières PBR, pièces répétées en instances | `infra/modeliser_carte.py`, `infra/tuiles_carte.py`, `infra/matieres_carte.py`, `reporting/modeles/carte.glb` |
| Application | Fenêtre d'accueil (type de projet, jauge de puissance, ordres de grandeur proposés selon l'activité), une ou deux adresses, courbe de charge, parcours des critères en deux temps, rapport PDF, comparaison en CSV | `reporting/app.py`, `fct_ordres_grandeur_activite` |
| Application Windows | `.zip` autonome, sans Python ni Java : base réduite aux tables lues, fonds de carte, licences | `infra/construire_windows.py`, `ingestion/export_app.py`, `reporting/lanceur.py` |
| PDF et charte | PDF court (3 ou 4 pages selon les réponses des sources) et visuel : tuile 3D de l'application (dessin vectoriel en ligne de commande), vue aérienne à 20 cm par pixel, graphiques vectoriels ; charte commune (papier clair, vert, Spectral et Inter) | `reporting/implantation_pdf.py`, `charte.py` |
| Démonstration | `demo` construit une base synthétique sans réseau, refaite quand les modèles dbt changent | `ingestion/demo.py` |
| Épreuve | 20 adresses et leur conclusion attendue (zones d'activité, zones naturelles, plans de prévention, Corse, outre-mer) | `.claude/scripts/epreuve.py` |
| Qualité | 824 tests sans réseau, en 390 fonctions, couverture 94 % (plancher 93,5 %), un test commun rejoué sur un échantillon de chaque source, sorties de référence figées, pannes des sources jouées, CI sous Windows | `ingestion/tests/`, `.claude/scripts/verifier.py` |

## Prochaines étapes

Une seule liste, dans l'ordre où la prendre. « À faire » : décidé ; « Piste » : à retenir si la condition est remplie ;
« En attente » : ne pas reprendre sans décision. Une nouvelle donnée n'entre que si sa source
existe en open data officiel (skill `nouvelle-source`).

| N° | Étape | Statut | Ce qu'elle apporterait | Condition |
|---|---|---|---|---|
| 1 | Sirene en NAF 2025 | À faire | La survie à 3 ans reste calculable sur une base neuve : `extract_sirene.py` ne garde que les ouvertures dont la première période est codée « NAFRev2 », et les fichiers Sirene passent à la NAF 2025 le 5 janvier 2027. Une base qui a déjà la cohorte 2022 n'est pas touchée avant celle de 2023 | Fichiers du 5 janvier publiés : lire le code que porte l'historique pour les périodes passées, que l'Insee ne précise pas. Derniers fichiers en double code en ligne [jusqu'au 31 mars 2027](https://www.data.gouv.fr/datasets/bascule-du-repertoire-sirene-de-la-naf-2008-vers-la-naf-2025) ; la table de passage reste |
| 2 | Écrans compris en dix secondes | À faire | Un dirigeant de PME comprend la conclusion et sait quoi faire ensuite, sans jargon ni message technique : quinze corrections (« Écrans compris en dix secondes ») | Décisions en vigueur révisées avec le code, là où la liste le dit ; `epreuve.py` rejoué si le verdict change |
| 3 | Mise en ligne de la démo | À faire | Essayer le projet en un clic, sans Python ni Java : dossier de `vitrine` publié à la main sur GitHub Pages | Géorisques, PVGIS et Enedis répondent, sinon `vitrine` refuse de construire ; adresse du portail Enedis vérifiée, tout `opendata.enedis.fr` répondant 404 ; `refresh` complet joué, sans quoi « Fichiers sources » dit « non disponible » ; image de partage refaite ; raisons sociales des sites Seveso relues ; aperçu du lien contrôlé une fois en ligne |
| 4 | Vidéo définitive et vitrine GitHub | À faire | Comprendre le projet en dix secondes : lien de la démo et vidéo en tête du README, site, image d'aperçu, description et sujets du dépôt alignés sur le persona (bureaux compris) | Étape 3 ; images de la vidéo relues, la conclusion pouvant changer avec les sources revenues |
| 5 | Essai sur un téléphone réel | À faire | Savoir si la démo reste fluide et maniable au doigt : `?perf=1`, glisser, pincer, tourner, toucher une case. Seule une émulation est mesurée, avec la puce graphique du PC | Étape 3 |
| 6 | Publication hors LinkedIn | À faire | Des retours d'utilisateurs et de praticiens de la donnée, un lieu à la fois (« Lieux de publication ») | Étapes 3 à 5 ; règles de chaque lieu relues le jour même |
| 7 | Clients et concurrents à proximité | Piste | Répondre aux commerces et aux services : établissements du même secteur et habitants dans un temps de trajet (« Clients et concurrents »). Aujourd'hui, les établissements se comptent par commune et zone d'emploi, en 17 secteurs, et les habitants de 15 ans ou plus à 45 min en voiture seulement | Sources officielles trouvées, sous licence ouverte ; remplissage du code d'activité de la BPE à contrôler avant de coder ; un constat, jamais un potentiel de chiffre d'affaires |
| 8 | Explorateur de données | Piste | Relier un tableau et un nuage de points à la carte 3D : deux indicateurs au choix par zone d'emploi ou département ; la sélection s'éclaire sur la carte | Besoin exprimé dans les retours de l'étape 6 ; ni score ni classement |
| 9 | Calculs de la carte hors du fil principal | Piste | Une interface qui répond pendant la préparation de la scène | Un blocage de 0,5 s à l'ouverture est mesuré sur PC, d'environ 2 s processeur ralenti quatre fois ; gêne confirmée par l'étape 5 |
| 10 | Écart de survie avec marge d'incertitude | Piste | Dire si la zone fait mieux ou moins bien que la France à activité égale, et avec quelle certitude : modèle spatial bayésien (BYM2) par zone d'emploi, comparé au lissage actuel. Aujourd'hui, la sortie dit « plus », « comme » ou « moins qu'en France » à deux erreurs types, sans marge affichée ni emprunt aux zones voisines | Meilleur que le lissage actuel sur les essais 2018 à 2021 et marges justes (un intervalle à 90 % contient environ 90 % des cas) ; règles fixées avant l'essai |
| 11 | TabICLv2 face au modèle de survie | Piste | Savoir si un modèle pré-entraîné tire plus du lieu | Mêmes variables, mêmes quatre essais et mêmes départements mis de côté ; prise en charge des effectifs pondérés et du volume (près de 200 000 ouvertures apprises pour l'essai 2021) vérifiée d'abord ; un seul essai |
| 12 | Description du projet en langage courant | Piste | Remplir le formulaire sans jargon : un LLM propose les champs, l'utilisateur les valide | Facultatif, aucun texte envoyé à un service tiers sans accord, aucune conclusion produite par le LLM |
| 13 | Maghreb et Moyen-Orient | Piste | Étudier une adresse hors d'Europe avec les critères de la commande `europe` (« Maghreb et Moyen-Orient », plus bas) : prix et carbone de l'électricité d'abord, puis survie, diplômés et prix des locaux là où ils sont publiés | Pays par pays : source officielle, licence ouverte et fichier lisible par un programme vérifiés avant de coder ; « non disponible » sinon. Un chiffre se lit face à son pays, jamais d'un pays à l'autre |
| 14 | Modèle de survie : jugement sur les ouvertures de 2023 | En attente | Dire si une probabilité peut s'afficher. Le niveau national de l'année reste la cause du défaut de fiabilité : le remplacer par la survie à 1 et 2 ans des ouvertures récentes a été essayé et dégrade 2019 et 2020, quand les fermetures ont baissé ; la forme juridique et un modèle de risque par année d'âge n'apportent rien de net | Étape 1 ; fichier Sirene de décembre 2027 ; un seul passage de `modele_survie --jugement`, aucun affichage avant |
| 15 | Modèle d'implantation | En attente | Rien d'établi : il dit où les projets vont, pas si l'adresse convient | Aucun essai de plus : son gain n'est pas établi |
| 16 | Extension internationale | En attente | Les critères qui manquent encore à l'adresse dans les onze pays (« Ordre des pays »), la puissance disponible d'abord, affichée au Portugal et dans une partie du Royaume-Uni seulement. Pays nordiques et États-Unis non classés | Puissance disponible : accord écrit de la CNMC (Espagne) et de Netbeheer Nederland (Pays-Bas) sur la réutilisation ; compte à créer chez UK Power Networks, SP Energy Networks et Electricity North West (Royaume-Uni). Diplômés à 45 min : un calcul de zone hors de France, celui de l'IGN s'y arrêtant. Prix par zone (Italie, pays nordiques) : jeton ENTSO-E, contours des zones et droit de réutiliser les prix, non confirmé |

### Écrans compris en dix secondes

Dans l'ordre où les prendre, relevé sur l'application ouverte à Dunkerque. « Décision à réviser » : la correction change une règle de « Décisions en vigueur ».

| | Constat | Correction |
|---|---|---|
| a | « Tout le détail » affiche une erreur de base de données et une commande Python quand une table gold manque (`fct_communes_comparables`) | Le reste de l'analyse s'affiche, le critère touché est dit « non disponible » ; le message technique va au journal |
| b | Le titre de la fiche donne la survie de la zone, pas la réponse à « Brancher ici ? » | La conclusion en titre (« Possible, sous réserve : vérifiez le risque littoral »), la survie parmi les critères. Décision à réviser : « Écran » |
| c | Le type de projet ne propose que data center, bornes, industrie et logistique | Ajouter bureaux, commerce et artisanat, sans demander leur puissance |
| d | Un même critère porte deux avis : risque « à vérifier » et « ni pour ni contre », prix « favorable » et « pour information » | Un seul avis par critère, le même dans la fiche, la tuile et le compte des facteurs. Décision à réviser : « Socle d'une tuile » |
| e | Compétences et accès sont « non évalués » dans la fiche, alors que le rapport d'exemple les donne | Trouver la cause, puis les évaluer dès la première analyse ou dire pourquoi ils manquent et comment les obtenir |
| f | « Fichiers sources : non disponible » | Nommer les producteurs et les dates connus ; masquer la ligne s'il n'y a rien à montrer |
| g | Un point d'exclamation orange domine une fiche à 2 favorables et 0 défavorable, et se lit comme un refus | Un signe distinct pour « à vérifier » et pour « obstacle » |
| h | Jargon : HTA, ELD, UA1ap, PPRN, RTE, « repère national » | Le sens en langage courant d'abord, le sigle dans le détail |
| i | « Décider » ne colore que la survie à 3 ans : le vert se lit « s'installer là » | Nommer la vue ou afficher d'emblée ce que dit la couleur. Décision à réviser : « Décider » |
| j | Les mêmes critères figurent dans deux colonnes, et « mesuré à la commune ou à la zone » revient presque à chaque ligne | Une seule liste ; l'échelle de mesure dans le détail du critère. Décision à réviser : « Liste d'une case » |
| k | Légende : rubriques « Case choisie » et « Raccordement » sans contenu visible, niveaux 1 à 3 sans explication, pastille « écart non établi » presque invisible | Masquer une rubrique vide, dire que le niveau mesure l'importance, cerner la pastille claire |
| l | L'application s'ouvre sur la dernière analyse sans le dire | Le signaler, avec « Nouvelle analyse » en évidence |
| m | La brume délave la carte autour de la case choisie, jusqu'à rendre les maquettes illisibles en vue France | Réduire son intensité dans les deux vues : la case choisie ressort, le reste demeure lisible |
| n | Les pays voisins sont des blocs gris de tailles différentes, qui semblent inachevés | Un traitement plus discret et homogène, toujours en 3D. Décision à réviser : « Hors de France » |
| o | La colonne des critères reste vide quelques secondes au premier chargement ; « 90,3 / % » se coupe en fin de ligne dans la fiche réduite | Afficher les critères avec la fiche ; espace insécable avant « % » |

### Clients et concurrents

La voie la plus simple pour l'étape 7 : deux fichiers à charger, environ 250 Mo, et l'isochrone de l'IGN déjà lue à la demande (`lire_zone_trajet`),
dont la durée et le mode deviennent des paramètres.

| Source | Ce qu'elle donne | Limite |
|---|---|---|
| [Base permanente des équipements 2025](https://www.insee.fr/fr/statistiques/8217525?sommaire=8217537) (Insee) | Commerces, services, santé, sport au point, avec leur code d'activité | Types d'équipements choisis par l'Insee, pas tous les secteurs ; sans coordonnées à Mayotte |
| [Filosofi 2021, carreaux de 200 m](https://www.insee.fr/fr/statistiques/8735162?sommaire=8735243) (Insee) | Habitants par carreau | Ménages fiscaux de 2021 ; valeur imputée sous 11 ménages ; ni Guadeloupe, ni Guyane, ni Mayotte |
| [Sirene](https://www.data.gouv.fr/datasets/base-sirene-des-entreprises-et-de-leurs-etablissements-siren-siret/) et sa [géolocalisation](https://www.data.gouv.fr/datasets/geolocalisation-des-etablissements-du-repertoire-sirene-pour-les-etudes-statistiques/) (Insee), dans un second temps | Tous les secteurs, bureaux compris | 3 Go par mise à jour ; position parfois tirée au hasard dans la voie ou la commune ; étape 1 |

- L'API Recherche d'entreprises est écartée : elle filtre sur l'activité de l'entreprise, pas de l'établissement, et plafonne à 10 000 résultats.
- Le même code d'activité ne veut pas dire concurrent : la sortie doit le dire.

### Mise en ligne de la démo

Méthode de l'étape 3 : GitHub Pages, gratuit et sans serveur, depuis la branche `gh-pages`, qui ne porte que le dossier de
`vitrine`. Ses conditions sont dans le tableau.

1. Construire le dossier : `.\.venv\Scripts\python.exe -m ingestion.cli vitrine`.
2. Le publier, sans forcer le push :

   ```powershell
   cd data\vitrine
   git init -b gh-pages
   git remote add origin https://github.com/Elias-Ouafi/ou-brancher-mon-entreprise.git
   git add .
   git commit -m "Démo en ligne"
   git push -u origin gh-pages
   ```

3. La première fois, sur GitHub : Settings → Pages → Deploy from a branch → `gh-pages` / `(root)`.
4. Contrôler <https://elias-ouafi.github.io/ou-brancher-mon-entreprise/>.

Pour mettre à jour : relancer `vitrine`, puis `git add .`, `git commit` et `git push` dans `data\vitrine`.

Limite : le visiteur explore les cinq adresses d'exemple, sans saisir la sienne. Pour cela, l'application Windows (`.zip` de
165 Mo environ) peut se joindre à une « release » GitHub.

### Lieux de publication

Dans l'ordre, un lieu à la fois, en corrigeant entre deux :

1. data.gouv.fr : fiche « réutilisation » rattachée aux jeux de données utilisés.
2. Communautés françaises de la donnée et de la géomatique : GeoRezo, Journal du hacker.
3. Show HN, en anglais, avec le lien direct de la démo et sans demander de votes.
4. Reddit, dans une communauté de visualisation ou de cartographie.
5. Article technique sur un blog de développeurs : 50 tables publiques, dbt et DuckDB jusqu'à la carte 3D, et pourquoi le
   modèle de survie n'affiche aucune probabilité.
6. [EarthCiv](https://github.com/earthciv/earthciv) : demander si sa vitrine accepte une carte qui n'est pas bâtie sur USACiv.

- Accroche : « Faut-il implanter votre entreprise à cette adresse ? La réponse en données publiques, sur une carte 3D. »
- Claude prépare les brouillons dans `prive/` ; la relecture, l'adaptation et la publication reviennent à l'auteur du projet.
- Mesure à 7 et 30 jours : étoiles, visites du dépôt, retours reçus, défauts corrigés. GitHub ne garde les visites que 14 jours :
  les relever entre-temps.

### Ordre des pays

Le rang suit les données ouvertes qui portent la décision : survie à 3 ans, diplômés par commune, puissance disponible pour
consommer, prix des locaux. Le prix de l'électricité et le carbone, nationaux, sont affichés pour les onze pays. À données égales, la survie
complète passe devant ; les pays hors UE viennent après. C'est un jugement de synthèse.

| Rang | Pays | Survie à 3 ans | Diplômés | Puissance disponible | Prix des locaux |
|---|---|---|---|---|---|
| 1 | Espagne | Affichée, 58 sur 59 (El Hierro : moins de 100 créations) | Affichés, 8 131 communes, recensement 2021 ([INE](https://www.ine.es/jaxi/files/tpx/es/csv_bdsc/55249.csv?nocab=1), CC BY 4.0) | Publiée, licence non établie : [CNMC](https://www.cnmc.es/prensa/mapas-capacidad-redes-electricas-20260415), 6 237 couples poste et tension du réseau de distribution ; e-distribución et REE écartés, usage commercial interdit | Non trouvé ; à défaut, terrain urbain affiché, 50 provinces, 2026-T3 ([ministère du Logement](https://datos.gob.es/es/catalogo/e05233601-precio-medio-del-suelo), CC BY 4.0) |
| 2 | Italie | Affichée, 107 sur 107 | Affichés, 7 896 communes, 2025 ([Istat](https://esploradati.istat.it), [CC BY 4.0](https://www.istat.it/note-legali/)) | Non trouvé ; Terna ne publie que des demandes de raccordement, usage commercial interdit | Affichés, ventes et loyers de 2026-S1, fourchette par commune ([OMI](https://www.agenziaentrate.gov.it/portale/catalogo-dati-omi), CC BY) ; API non documentée, contours des zones refusés à l'échelle du pays |
| 3 | Pays-Bas | Affichée, 40 sur 40, dont 15 recalculées | Affichés, 341 communes, 2024 provisoire (CBS, [86232NED](https://datasets.cbs.nl/odata/v1/CBS/86232NED/Properties), CC BY 4.0) | Publiée par code postal, licence non établie : [carte nationale](https://capaciteitskaart.netbeheernederland.nl) | Non trouvé ; à défaut, valeur fiscale moyenne des logements affichée, 342 communes, 2026 (CBS, [85036NED](https://opendata.cbs.nl/statline/#/CBS/nl/dataset/85036NED/table), CC BY 4.0) |
| 4 | Irlande | Affichée, 8 sur 8 | Affichés, 31 conseils, recensement 2022 ([CSO](https://data.cso.ie/table/SAP2022T10T4CTY), CC BY 4.0) | Publiée, licence non établie : [carte d'ESB Networks](https://esbnetworks.ie/network-capacity-map), demande comprise | Loyers fiscaux affichés, 29 conseils sur 31, sans Cork (ville et comté), non réévaluée ([Tailte Éireann](https://data.gov.ie/dataset/tailte_eireann_valuation_api), CC BY 4.0) |
| 5 | Portugal | Affichée, 26 sur 26 | Affichés en part seulement, 308 communes, recensement 2021 ([INE](https://dados.gov.pt), CC BY) | Affichée, 397 postes dans 198 communes du continent, 2025 ([E-REDES](https://e-redes.opendatasoft.com/explore/dataset/carga-na-subestacao), CC BY 4.0) | Non trouvé |
| 6 | Autriche | Affichée, 34 sur 35 (Lungau : moins de 100 créations) | Affichés, 2 093 communes, 2024 ([Statistik Austria](https://data.statistik.gv.at/web/meta.jsp?dataset=OGDEXT_AEST_GEMTAB_1), CC BY 4.0) | Non trouvé | Non trouvé ; à défaut, terrain à bâtir affiché par commune ou district, 2025 ([Statistik Austria](https://www.statistik.at/impressum), réutilisation permise avec la source) |
| 7 | Allemagne | Affichée, 386 arrondissements sur 400 | Affichés, 845 communes et 400 arrondissements, sur échantillon ([Zensus 2022](https://www.destatis.de/zensus2022), reproduction permise avec la source) | Non : publication prévue par un projet de loi | Non trouvé ; à défaut, terrain prêt à bâtir affiché, 396 arrondissements, 2025 ([offices statistiques](https://www.regionalstatistik.de/genesis/online?operation=table&code=61511-01-03-4), dl-de/by-2-0) |
| 8 | Belgique | Non disponible : absente d'Eurostat, et Statbel ne publie par région que des taux sans fichier libre ; à défaut, radiations de la TVA affichées, 3 régions, 2025 ([Statbel](https://bestat.statbel.fgov.be), CC BY 4.0) | Affichés, 583 communes, 2023 ([Statbel](https://statbel.fgov.be/en/themes/census/education/level-education), CC BY 4.0) | Approximative ([Elia](https://www.elia.be/customers/connection/grid-hosting-capacity)), sans donnée à télécharger | Non trouvé ; à défaut, prix médian des maisons affiché, 466 communes, dernier trimestre publié ([Statbel](https://statbel.fgov.be/en/themes/housing/real-estate), CC BY 4.0) |
| 9 | Luxembourg | Une seule région : ne départage rien, la sortie le dit | Non disponibles : carte et PDF seulement ([Statec](https://statistiques.public.lu/en/recensement/niveaux-education-population-luxembourg.html)) | Non trouvé | Appartements seulement |
| 10 | Royaume-Uni | Affichée, 357 districts sur 361 ([ONS](https://www.ons.gov.uk/businessindustryandtrade/business/activitysizeandlocation/datasets/businessdemographyreferencetable), OGL) | Affichés, 346 districts, sur échantillon ([ONS, Nomis](https://www.nomisweb.co.uk), OGL), et 11 districts d'Irlande du Nord, recensement 2021 ([NISRA](https://data.nisra.gov.uk), OGL) | Affichée pour deux gestionnaires, 1 368 postes : [Northern Powergrid](https://northernpowergrid.opendatasoft.com/explore/dataset/heatmapdatatable/) (licence ouverte propre) et [SSEN](https://data.ssen.co.uk) (CC BY 4.0). Ailleurs, derrière un compte ([UK Power Networks](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-capacity-heatmap/)) ou un contrôle anti-robot (National Grid) | Loyers fiscaux affichés en Angleterre et au pays de Galles ([VOA](https://www.gov.uk/government/statistics/non-domestic-rating-business-floorspace-march-2026), OGL) |
| 11 | Suisse | Affichée, 26 cantons ([OFS](https://opendata.swiss/fr/dataset/uberlebensrate-neu-gegrundeter-unternehmen-nach-kantonen3), libre avec la source) | Affichés, 26 cantons, sur échantillon (OFS, libre avec la source) | Indicative (Swissgrid) | Non trouvé ; à défaut, loyer des logements par canton affiché, 2024 ([OFS](https://opendata.swiss/fr/dataset/durchschnittlicher-mietpreis-pro-m2-in-franken-nach-zimmerzahl-und-kanton2), libre avec la source) |

- Survie : Eurostat, [`bd_hgnace_r`](https://ec.europa.eu/eurostat/databrowser/view/bd_hgnace_r/default/table), 11 groupes d'activités, entreprises
  créées en 2021 et actives en 2024. Une seule génération, avec ou sans salarié : ce n'est pas la mesure affichée en France. Dans le commerce, elle va de
  42,7 % en France à 68,1 % aux Pays-Bas : elle se lit à l'intérieur d'un pays, jamais d'un pays à l'autre.
- La version limitée aux employeurs, plus proche de celle du projet (`bd_salge1_nace_r`), n'a encore aucun taux de survie par région.
- « Non trouvé » vaut pour les recherches faites, pas pour une absence prouvée. Licence et format de chaque source se vérifient avant de coder
  (skill `nouvelle-source`).

### Maghreb et Moyen-Orient

Pays non classés : trop peu de sources sont vérifiées. La Turquie est la plus accessible, ses prix et son carbone étant dans des sources déjà chargées.

| Pays | Ce qui est trouvé | Ce qui manque |
|---|---|---|
| Turquie | Prix de l'électricité pour les entreprises jusqu'à 2026-S1 (Eurostat, [`nrg_pc_205`](https://ec.europa.eu/eurostat/databrowser/view/nrg_pc_205/default/table)) ; carbone 2025 dans le fichier Ember déjà lu | Survie par région : absente d'Eurostat (`bd_hgnace_r`) ; conditions de réutilisation de TurkStat non lues |
| Tunisie | Répertoire des entreprises par gouvernorat ([INS](https://www.ins.tn/sites/default/files-ftp3/files/publication/pdf/RNE%202025.pdf), PDF) ; survie par grande région [selon la presse](https://www.tunisienumerique.com/mortalite-et-survie-du-tissu-entrepreneurial-un-tiers-des-entreprises-de-la-generation-2015-ont-disparu-en-2023/) | Tableau d'origine de la survie ; [licence de l'INS](https://ins.tn/en/conditions-utilisation), qui semble permettre l'usage commercial, à relire |
| Maroc | Part de diplômés du supérieur par province et par commune, recensement 2024 ([HCP](https://www.hcp.ma/region-drta/Indicateurs-RGPH-2024-Province-Khenifra_a118.html), pages et PDF) | Fichier unique et licence, le portail data.gov.ma ne répondant pas ; survie non trouvée |
| Arabie saoudite | Réutilisation commerciale permise avec la source, d'après les [conditions de GASTAT](https://stats.gov.sa/en/use-policy), à relire | Jeux par région à recenser |
| Qatar | Portail [data.gov.qa](https://www.data.gov.qa), CC BY sur les 100 jeux lus sur 2 472 | Critères de l'adresse à recenser |
| Bahreïn | Portail [data.gov.bh](https://www.data.gov.bh), 515 jeux | Licence non indiquée sur les 100 jeux lus |
| Israël | Portail [data.gov.il](https://data.gov.il), licence « autre (ouverte) » sur la plupart des jeux lus | Texte de la licence ; survie par district non trouvée |
| Algérie | Rien de réutilisable trouvé | Portail et licence officiels |
| Libye, Mauritanie, Égypte, Jordanie, Liban, Palestine, Syrie, Irak, Iran, Émirats arabes unis, Koweït, Oman, Yémen | Non étudiés | Tout |

- Hors Turquie, ni prix ni carbone : Eurostat ne couvre pas ces pays et le fichier Ember déjà lu non plus. Une autre source est à trouver.
- Selon le pays, les sanctions et la sécurité pèsent plus que ces critères ; l'outil ne les évalue pas et devra le dire.

## KPI et métriques

**Modèle de survie** : l'emplacement change-t-il les chances d'être encore ouvert trois ans après ? Une cohorte d'ouvertures n'apprend que de
celles dont les trois ans étaient finis avant elle. Quatre essais, sur les ouvertures de 2018, 2019, 2020 et 2021, choisissent le modèle ; celles de
2023 le jugeront une seule fois. Une probabilité ne s'affiche que si toutes les conditions sont tenues au jugement.

L'activité se lit au code NAF complet : ses fermetures passées face à sa division, en France entière, avec le même lissage que les autres écarts.

| Gain sur la division d'activité seule (baisse de la log-perte) | 2018 | 2019 | 2020 | 2021 | Moyenne |
|---|---|---|---|---|---|
| Modèle sans le code complet | +0,31 % | +0,68 % | +0,76 % | +0,88 % | +0,66 % |
| Code complet seul, sans le lieu | +0,88 % | +0,62 % | +0,85 % | +1,19 % | +0,89 % |
| Modèle retenu | +0,91 % | +1,27 % | +1,51 % | +1,95 % | +1,41 % |

Face au modèle sans code complet, le gain est établi chaque année (intervalles à 95 % de +0,36 à +1,25 %).

| KPI | Définition | Seuil | Essais du modèle retenu |
|---|---|---|---|
| Apport du lieu | Baisse de la log-perte face à l'activité seule, au code complet | > 0 | +0,53 % en moyenne ; établi en 2019, 2020 et 2021, pas en 2018 (+0,03 %) |
| Apport dans un département jamais vu | Même mesure, départements entiers mis de côté | > 0 | +0,59 à +0,65 % de 2019 à 2021, −0,05 % en 2018 |
| Mieux qu'une simple moyenne | Même mesure, face au taux passé de l'activité dans la zone d'emploi | > 0 | +0,53 % contre +0,37 % en moyenne ; en dessous en 2018 |
| Écart utile | Survie observée du cinquième de lieux le mieux noté moins celle du moins bien noté, à activité et type égaux | ≥ 5 points | 3,8 à 5,1 : tenu en 2021 seulement |
| Fiabilité du chiffre | Fermetures observées ÷ annoncées, par dixième | 0,8 à 1,25 partout | 0,63 à 1,28 : **non tenu**, sauf en 2021 |

Les seuils de 5 points et de 0,8 à 1,25 sont des objectifs de projet. 2018 n'apprend que d'une cohorte, celle de 2014. Le gain du lieu vient des
sociétés nouvelles (+0,9 à +1,1 % de 2019 à 2021) et n'est établi pour une antenne aucune année. Choisir le modèle sur ces quatre années rend leurs
résultats un peu flatteurs : seul le jugement de 2023 tranchera. Les ouvertures de 2022 ont jugé le modèle sans code complet (fiabilité de 0,79 à 1,27,
non tenue) : elles ne servent plus. Répondre « actif » partout donne environ 90 % d'exactitude : cette mesure est exclue.

**Fait affiché à la place** : la survie observée dans la zone d'emploi, pour 99,4 % des communes (34 664 sur 34 875), sinon
« non évalué » ; moins de 0,01 s ajouté à `essentiel`.

**Modèle de prix des locaux** : combien coûterait au m² un local de cette surface à cette adresse ? Une vente n'est décrite que par celles des années
d'avant. Les variables ont été choisies sur les ventes de 2024 ; celles de 2025 (41 543) jugent.

| KPI | Définition | Résultat sur 2025 |
|---|---|---|
| Gain sur la médiane de la commune | Baisse de l'erreur absolue moyenne, en logarithme ; intervalle à 95 % par département | 23,4 % (21,2 à 25,4) |
| Erreur médiane | Écart entre prix estimé et prix payé | 32 %, contre 41 % avec la médiane de la commune |
| Fiabilité de la fourchette | Ventes qui y tombent, 50 % attendus | 49 % |

Il n'existe pas de modèle du bénéfice : aucune source lue ne montre que l'adresse fait la marge. En France, la région explique moins de 1 % des écarts de
rentabilité comptable entre entreprises ([Stavropoulos et al.](https://repub.eur.nl/pub/77760/2015-014.pdf), 2003-2011) ; l'effet à une maille plus fine n'y est pas mesuré.

**Modèle d'implantation** (en attente) : à quoi il servirait au porteur de projet.

| KPI | Définition | Seuil |
|---|---|---|
| Communes utiles retrouvées | Rappel à 5 %, toutes communes | ≥ 65 % (référence 67 %, modèle 67 %) |
| Découverte | Rappel à 5 %, communes sans grand permis passé | ≥ 55 % (référence 57 %, modèle 62 %) |
| Fiabilité du chiffre affiché | Observé / annoncé, par vingtième du haut de la liste | entre 0,8 et 1,25 dans les quatre derniers (modèle : 0,93 à 1,22, à la limite) |
| Couverture | Communes continentales notées, sinon « non évalué » avec la raison | ≥ 99 % |
| Réponse | Temps ajouté à `essentiel` | ≤ 0,1 s (lecture d'une table, aucun calcul) |

Les seuils de 65 % et 55 % sont des objectifs de projet ; aucune norme ne les donne.

**Métriques du modèle d'implantation** : comment on le juge.

| Métrique | Pourquoi |
|---|---|
| Précision moyenne (principale) | Adaptée à 2,36 % de positifs (2023-2025) ; se lit face au hasard (0,02) et à la référence |
| Rappel et précision à 1 % et 5 % | Ce que voit l'utilisateur d'une liste courte |
| Score de Brier et courbe de calibration | La probabilité est affichée : elle doit être juste |
| Écart à la référence, intervalle par département | Un gain qui touche zéro n'est pas un gain |
| Rappel par région et par taille de commune | Repère un modèle bon seulement en Île-de-France ou dans le Nord |
| AUC (secondaire) | 0,92 pour la référence déjà : trop flatteuse avec si peu de positifs |

L'exactitude est exclue : répondre « non » partout donne 97,64 % sur 2023-2025.

**Validation des modèles de survie et d'implantation** : toujours dans le temps, variables arrêtées avant la fenêtre prédite, et par départements
entiers mis de côté, contre l'apprentissage du voisinage. Pour l'implantation, la fenêtre 2023-2025 a servi : elle ne peut plus
départager deux modèles. Tout nouveau modèle se juge sur une période qu'aucun choix n'a vue, à partir de 2026.

## Décisions en vigueur

**Périmètre**
- Analyse locale et à la demande, aucune exécution planifiée. Seule une démo statique de la carte peut être en ligne, sans serveur, compte
  ni suivi des visiteurs, publiée à la main.
- Promotion hors LinkedIn, un lieu à la fois, publiée par l'auteur du projet.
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
- Manifeste : l'empreinte se prend sur les octets reçus, compression de transport défaite, et se rattache à la date de chargement des lignes, pas au seul
  Parquet, qu'un contenu identique fait réutiliser. L'URL gardée est l'adresse demandée, sans identifiant, jeton ni redirection signée. Le relief reste
  « partiel » ; Sirene n'a d'empreinte qu'au calcul d'une cohorte.
- Altitudes : un point que l'IGN rend sous -10 m est écarté, car au ras du rivage il interpole avec sa valeur « hors couverture ». Prix d'Eurostat : un 0 veut dire
  « non publié ».
- Warehouse : pas de clé primaire, dont l'index pèse près d'un tiers de la base ; l'unicité tient à la fusion et à un test dbt.
- Silver en vues, sauf l'étoile (`silver/etoile`), écrite une fois en tables, et `prix_entreprises`. Un fait n'entre dans l'étoile que si gold ou une
  sortie le lit. L'application Windows ne copie pas les vues : toute table silver qu'elle lit figure dans `SILVER_INCLUS`.
- Hors de France, silver type et met au même format les sources de chaque pays et écarte les parutions passées, que le `MERGE` garde en bronze ; gold compare au
  pays. Un code de région ne vaut qu'avec son pays : LU est le Luxembourg et le canton de Lucerne.
- Gold : les tables de décision seulement, bâties sur les faits, jamais une copie d'un fait.
- Intermédiaire : étapes d'un modèle illisible d'une traite, calculs horaires et tables d'apprentissage ; aucune sortie ne la lit.
- Chaque sortie donne la date de chargement de ses sources ; au-delà de 45 jours, elle demande un `refresh`.
- Modèle d'implantation : aucune probabilité affichée tant que les quatre conditions ne sont pas tenues ; jamais de réglage
  sur la fenêtre de contrôle.
- Modèle d'implantation : la référence à battre dispose du même historique que le modèle ; la commande d'évaluation ne lit plus
  2023-2025, qui a déjà servi à juger.
- Modèle de survie : aucune probabilité tant que les cinq conditions ne sont pas toutes tenues ; seuils et cohorte de jugement fixés avant l'essai.
- Sirene : agrégée à la lecture, ni nom ni SIRET en base, fichiers effacés après calcul. `refresh` ne télécharge les 4 Go que
  lorsqu'une nouvelle cohorte est complète, une fois par an.
- Survie : employeurs dès l'ouverture, de sociétés commerciales ; un déménagement ou une reprise avec continuité n'est pas une fermeture.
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
- Prix des locaux : ventes DVF seulement, aucun loyer (aucune source ouverte). Atout, dans la moyenne ou point faible : médiane de la commune (à défaut
  du département) face à la médiane nationale, la moyenne étant tirée par les ventes les plus chères. La marge de 25 % est un choix de lecture ; hors conclusion.
- Prix estimé à l'adresse : il chiffre l'achat, jamais l'avis, qui compare des villes. Ni estimation au centre d'une commune, ni hors de 15 à 5 000 m² ;
  la médiane prend alors le relais. Toujours avec sa fourchette.
- Facteurs : un compte, jamais une note ni un total. Les critères identiques partout et la survie n'y entrent pas ; ceux qui ne sont pas évalués sont nommés.
- Niveau de preuve : celui de la donnée lue pour cette adresse, replis compris, sans note ni total. Terrain et risques ne sont dits « à l'adresse » qu'avec un
  numéro ; les trajets, dès la voie. Le raccordement reste un repère national, la capacité sur place n'étant pas publique ; le prix des locaux reste à la commune ou
  à la zone, même avec une estimation, car sa réponse est une médiane.
- Communes comparables : un constat hors conclusion, par ordre alphabétique, critères affichés avec leurs valeurs. Taille et accès filtrent (de la moitié au
  double), l'activité choisit (30 % d'écart au plus) ; une commune par zone d'emploi, jamais celle de l'adresse, car la survie s'y mesure. Accès approché par
  les habitants à 30 km à vol d'oiseau : le trafic routier ignore des autoroutes (A22, A25) et le temps de trajet n'est lu qu'à la demande. Moins de cinq
  communes, moins de 100 salariés, Corse et outre-mer : non disponible.
- Ordres de grandeur proposés au formulaire : un site courant du pays, à deux chiffres significatifs, avec sa source ; champ vide sans source officielle sous licence ouverte (data center). Une valeur
  saisie n'est jamais remplacée ; puissance ou consommation saisie, l'autre n'est plus proposée. Le rapport dit ce qui n'a pas été saisi.
- Corse et outre-mer : gestionnaire insulaire à toute puissance ; seuils de 20 et 40 MW dits indicatifs.
- Prix et carbone hors de France : moyennes nationales seulement ; un pays hors de l'UE, du Royaume-Uni et de la Suisse est refusé. Royaume-Uni : DESNZ, mêmes
  tranches qu'Eurostat, taxe climatique comprise, moyenne des quatre derniers trimestres. Suisse : ElCom, médiane des tarifs communaux du profil
  le plus proche de la tranche, rien au-delà de 20 000 MWh. Les deux sont convertis au change moyen d'Eurostat.
- Survie hors de France : effectifs d'Eurostat (survivantes ÷ créations), jamais le taux publié, absent des 15 régions néerlandaises dont le
  code change entre 2021 et 2024 ; le quotient redonne les taux publiés. Pour ces régions, la sortie dit que le périmètre a pu bouger. Face au pays,
  jamais à la France ni à un autre pays. Mêmes seuils qu'en France : 100 créations, deux erreurs types.
  Royaume-Uni (ONS) et Suisse (OFS) : toutes activités seulement, donc un écart peut venir des activités créées ; la Suisse ne publie que des taux, aucun
  écart n'y est jugé. Les districts anglais fondus en 2023 sont additionnés.
- Région d'une adresse hors de France : services nationaux sous CC BY 4.0 (IGN espagnol, CBS sur PDOK), lus à la demande, comme les conseils irlandais (Tailte Éireann) et les districts
  britanniques (ONS, OGL) ; ailleurs, codes de la commune dans OpenStreetMap, puis liste de l'Istat (Italie) ou correspondance d'Eurostat entre communes et régions ; en Belgique, le nom néerlandais. Contours européens GISCO exclus : usage commercial interdit. Une province, une île,
  une vallée ou un lac ne reçoit aucun chiffre local : son centre tombe dans une commune quelconque. La ville du même nom passe devant.
- Diplômés hors de France : habitants de la commune, face à leur pays seulement, car les âges comptés changent (15 ans et plus en Espagne, 9 ans et
  plus en Italie, 15 à 74 ans aux Pays-Bas, estimation provisoire sur échantillon ; 16 à 64 ans au Royaume-Uni, 25 ans et plus en Suisse, 15 ans et plus en
  Irlande, en Autriche, en Allemagne et en Belgique). Le Portugal ne publie qu'une part. Le territoire est le canton en Suisse, le conseil en Irlande, le district au
  Royaume-Uni, et l'arrondissement pour une commune allemande que le recensement ne détaille pas. Irlande du Nord : recensement de 2021,
  16 ans et plus, comparé à l'Irlande du Nord seule, l'enquête britannique ne comptant ni les mêmes âges ni la même année.
- Repères de remplacement hors de France : quand aucun prix de locaux n'est publié, le terrain à bâtir (Espagne, Autriche, Allemagne), sinon le logement
  (Belgique, Pays-Bas, Suisse), face à la moyenne du pays ou, faute de moyenne publiée, à sa commune médiane. Toujours annoncé « à défaut » : il dit si le lieu est
  cher pour son pays, pas le prix d'un bureau. Vienne : médiane de ses arrondissements. Belgique : radiations de la TVA d'une année rapportées aux assujettis, pas une survie.
- Puissance hors de France : celle que le gestionnaire publie par poste source, indicative. Portugal : la plus faible de l'hiver et de l'été, postes de la
  commune. Royaume-Uni : les trois postes les plus proches, à 5 km au plus (choix de l'outil), l'adresse pouvant dépendre d'un autre poste ou gestionnaire.
- Loyers au Royaume-Uni et en Irlande : valeurs locatives fiscales, affichées avec leur date d'évaluation (avril 2021 en Angleterre et au pays de Galles ; de 2011 à 2022
  selon le conseil irlandais), jamais données pour le loyer du jour. Irlande : médiane des surfaces de l'usage principal, sans réserves ni parkings.
- Locaux en Italie : estimations de l'OMI dans l'état courant de chaque zone (pour un commerce, sa position) ; 0 vaut « non coté » ; fourchette et médiane des zones de la commune, face à la médiane des
  zones du pays. La zone de l'adresse n'est pas située. Bureaux, commerces, hangars et ateliers, locaux industriels.
- Écrêtage : capacité minimale, sans pertes ni dimensionnement de batterie ; aucun rendement ni coût, faute de source.
- Raccordement flexible : l'offre et son échéance seulement ; ni délai gagné ni volume de limitation, non publiés.
- Délais de mise en service : moyennes et repères nationaux affichés côte à côte, hors verdict, jamais additionnés ni
  présentés comme une prévision ; le régime d'autorisation du projet n'est pas déterminé.
- Survie à 3 ans : un constat sur la zone d'emploi, pour information, hors verdict, lu en premier sauf devant un obstacle ; ni probabilité ni cause, jamais « vos chances ». Le détail dit que
  l'activité pèse davantage et qu'aucun effet du lieu n'est établi pour une antenne. Moins de 100 ouvertures dans le secteur : toutes activités ;
  moins de 100 en tout : « non évalué ». « Plus » ou « moins qu'en France » demande un écart de deux erreurs types.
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
- Carte : page HTML autonome, three.js embarqué, grille hexagonale maison, fausses couleurs réservées à « Décider », qui garde une lumière neutre ;
  elle s'ouvre sur « Territoire ».
- La carte reste en 3D (three.js, maquettes Blender, textures PBR, animations, sons) : ni version 2D, ni optimisation qui change le rendu.
- Les données envoyées à la page suivent `reporting/contrat_carte.py` : une donnée non conforme bloque la construction avec le nom de la clé ; une valeur
  inconnue vaut `null`, jamais 0.
- La page s'écrit en modules dans `reporting/page_carte/`, assemblés par `carte.py` en un seul fichier, sans import entre eux, impossible en `file://`.
- Démo en ligne : bâtie sur les seules adresses d'exemple, des lieux publics ou des voies d'activité, jamais sur la carte locale. Aucune requête vers un tiers. Pas d'indexation par
  les moteurs, condition de DVF ; friches sans leur nom, qui est parfois celui d'une personne ; sans la musique d'obstacle, dont la licence ne se vérifie plus.
  Une source muette n'y passe jamais pour « rien trouvé ».
- Lien vers une vue : dans la démo seulement, le fragment de l'URL porte l'adresse d'exemple, la vue, la caméra et la case. La carte locale n'en écrit ni n'en lit aucun.
- Fluidité : `?perf=1` affiche temps par image, appels de dessin, triangles, chargement et blocages. Objectifs à 1920 × 1080 : 22 ms par image en mouvement,
  33 ms à l'arrêt, 5 s de chargement. Tenus sur carte graphique dédiée (17 ms, 0,7 s) ; sur puce Intel UHD, la vue France reste à 33 ms en mouvement et
  50 ms à l'arrêt. À moins de 14 pixels, une maquette perd ses pièces plus petites qu'un pixel. Sur écran étroit, la fiche s'ouvre réduite.
- Vidéo : l'horloge de la page avance sur ordre, la carte n'a pas de mode vidéo ; aucun chiffre n'est écrit dans le script.
- « Décider » : couleur de la survie à 3 ans de la zone d'emploi face à la France, toutes activités (trop peu d'ouvertures par secteur), blanche si l'écart n'est pas
  établi, grise si non évalué. Une case prend la zone de la commune la plus proche de son centre, celle de l'adresse la zone de l'adresse. Un constat, ni l'effet du
  lieu ni les chances du projet. La note électrique d'une case se lit dans la fiche, indicative.
- Les deux vues portent les mêmes tuiles ; seuls le sol et le paysage changent.
- Hors de France : une teinte mauve par étendue des données, jamais par résultat, et une fiche de pays au clic. La survie s'y lit entre les régions du pays, pas d'un pays
  à l'autre ; les chiffres d'une adresse viennent de la commande `europe`. Vus de près, les voisins restent gris.
- Pôles de formation : pour information, hors verdict ; ils disent où l'on forme, pas qui est disponible. Les communes d'une
  même case s'additionnent ; campus à l'étranger écartés.
- Zone à 45 min : contour de l'IGN, enclaves non tracées, arrêté à la frontière ; il ne sort que sur la carte, pas en JSON.
  La clientèle n'est pas mesurée : les habitants de la zone n'en sont qu'un repère.
- Maquettes : un maillage par variante, partagé ; chacune se pose sur le point le plus haut du sol qu'elle couvre, son assise
  descend au plus bas. Sous 70 pixels à l'écran, une version lointaine la remplace : moins de facettes, sans les pièces minuscules.
  Au-delà de 260 pixels, elle reçoit ses détails fins (`<pièce>_zoom`), montés à la première approche.
  Architecture commune d'inspiration Anno 2205, solarpunk et Humankind (coques blanches, verre, toits plantés), sauf les friches et
  l'université, classique à dôme. Aucun panneau solaire sur poteau.
- Texte sur la carte : les villes des adresses et les 18 chefs-lieux de région (INSEE), rien d'autre. Une tuile se comprend par ses objets,
  son nom vient au survol et dans la fiche. L'export en image garde une légende sous la carte. Conventions : triangle jaune pour un danger (Seveso), médaillon rond pour une activité, aucun arbre devant le sujet.
  « Prix des locaux » montre une grande clé, une étiquette à code-barres des bureaux et un immeuble en chantier sous sa grue (décor : les ventes sur plan n'entrent pas dans le prix), sans symbole monétaire ; « Tissu économique »,
  une allée commerçante (poissonnier, boucher, primeur, banque) dont le camion et les billets sont un décor, sans texte ni symbole monétaire ; « Raccordement », une
  fiche électrique géante dans sa prise ; « Compétences », une diplômée sous une loupe, trois personnages au plus, chacun avec un visage.
- Forme : tuiles, dalles et parvis sont des hexagones tournés comme la grille ; hors pièces mobiles, rien ne dépasse du socle de plus de 0,025 (un
  test le mesure).
- Socle d'une tuile : vert favorable, rouge défavorable, noir si cela dépend du projet ou reste à vérifier. Il suit l'état du critère, le
  niveau ou le type : une centrale nucléaire est verte, atout qui vaut pour tout le réseau et non pour l'adresse ; les autres centrales, friches et trafic restent noirs ; « à vérifier » aussi. Repère de lecture, sans effet sur la conclusion.
- Crue, sans panneau : l'eau, seule matière transparente des tuiles, monte et se retire en 14 s ; contenue par une digue hors périmètre, dans la plaine au
  bord, par-dessus maisons et usine dans le périmètre. Sans animation, la carte la montre au plus haut.
- Décision sur la carte : le cercle et l'antenne du bâtiment vont du vert (rien de bloquant) au rouge (obstacle), par l'orange, d'autant
  plus foncé qu'il reste de conditions à lever. Une musique d'ambiance par conclusion (rien de bloquant, à lever, obstacle) ;
  confettis dans le premier cas seulement. La couleur suit la conclusion, elle n'est pas une note.
- Case choisie : elle et celles dont elle dépend restent en lumière chaude et s'animent ; le reste passe sous une brume froide, au clic sur l'adresse
  comme sur toute autre case ; ni ligne ni pointillé. La brume est la même dans les deux vues ; sans sélection, toute la carte est nette.
- Voisine mieux notée : liseré vert sur toute case mitoyenne dont la zone d'emploi est mieux placée face à la France (couleur de « Décider »), donc à la limite de
  deux zones seulement ; jamais face à une zone non évaluée. La fiche montre la meilleure et la case choisie à leur place réelle ; raison et caractère indicatif au
  survol et au lecteur d'écran. Elle compare des cases, jamais des adresses, et n'entre pas dans la conclusion.
- Niveaux des tuiles : trois par type, pour l'importance et non la qualité ; seuils pris dans la répartition des données, repères de
  lecture sans valeur officielle, affichés en légende. Les tuiles d'une case ne se touchent pas.
- Un critère non évalué n'a ni tuile ni ligne dans la fiche ; le compte des facteurs le nomme. Limites et dates de chargement se lisent dans le PDF et sous
  l'image exportée ; les fichiers d'origine (adresse, SHA-256, taille, date) dans la fiche, sous « Fichiers sources ».
- Liste d'une case : ce qui peut bloquer (raccordement, plan de prévention, eau), ce qui départage dans l'ordre de l'activité, puis le contexte ; à rang égal, défavorable, à vérifier, favorable.
  Parcelles, arbres, détail des bâtiments et mouvements sont un décor, et la légende le dit.
- Modèles Blender : le script est la source, le `.glb` son résultat. Le nom d'une matière est une teinte de la charte de la
  carte (« * » lueur, « % » verre, `accent` au choix de la pose) ; les creux sont assombris dans les couleurs de sommets.
  Une tuile est un nœud et ses pièces ; une pièce animée y nomme son mouvement, que `carte.html` calcule.
- Textures PBR : calculées dans Blender, sans fichier tiers ; « @roche » à la fin d'un nom de matière désigne la texture. Projetées
  en boîte, sans dépliage, et ramenées à leur moyenne : elles ne changent pas la teinte d'une pièce.
- Instances : les pièces les plus répétées (arbres, balises, conteneurs, halles, étages) partagent un maillage pour toute la carte ;
  le reste d'une maquette est fondu en un seul. Tout instancier multiplierait les appels de dessin.
- Fluidité : tant que la caméra bouge et que l'image dépasse 22 ms, la définition baisse par pas jusqu'à 60 % ; elle revient entière à l'arrêt.
  Vue de loin, la brume se peint en une passe au lieu de trois couches. Une vague ne recalcule que les cases qu'elle touche.
  Les shaders se compilent avant la première image, sans contrôle d'erreur : pour en déboguer un, remettre `checkShaderErrors`.
- Étalonnage : ASC CDL réglé dans Blender, lu dans le `.glb`, appliqué par chaque matière sans seconde passe ; nul dans « Décider ».
- Sons : œuvres existantes sous CC0, licence relue par le script sauf celle de la musique d'obstacle, dont la page a disparu, même niveau moyen. Bruits réels et brefs pour une case, musique d'ambiance en boucle de 32 s pour une conclusion.
- Animations : chaque pièce mobile suit une fonction du temps, sans état ; l'eau coule dans la matière. Seules les maquettes
  proches du regard s'animent, sans ombre portée, et rien ne bouge si le système demande moins d'animations.
- Charte unique dans `reporting/charte.py` ; ni Marianne ni identité de l'État.
- Application : `http.server` standard sur 127.0.0.1, deux adresses au plus. Le PDF et la comparaison reprennent l'analyse affichée
  (une heure au plus), sans relire les sources. Markdown et JSON restent en ligne de commande.
- Écran : la fiche donne la survie à 3 ans, le compte des facteurs, la conclusion et la démarche suivante (la conclusion d'abord devant un obstacle), puis chaque critère avec son état et sa valeur ; un clic déplie son détail,
  un seul à la fois. Commandes de carte repliées. Ni points, ni badges, ni classement.
- Démarrage : `app` et les questions, sauf `demo`, n'importent ni PySpark ni le chargement, réservés aux commandes qui chargent des données.
- Typage Spark : une seule action par jeu, les contrôles se lisent sur son résultat ; chaque action de plus recalculerait toute la table.
- Application Windows : données figées au dernier `refresh`, aucun chargement ; ni identifiant ni bronze, sauf les fonds de carte.
- PDF court : la limite qui pèse sur chaque critère et un conseil ; toutes les limites restent dans les sorties texte, Markdown et JSON.

**Code et tests**
- Code le plus simple possible ; commentaires sur la logique métier seulement (pourquoi on a besoin de la donnée).
- Une étape n'est validée qu'après `verifier.py` (ruff, pytest, essai réel).
- Un test reste s'il protège la conclusion, un chiffre affiché, l'arrivée des données ou une protection (identifiants, démo incomplète, fuite du futur).
  Une suppression qui laisserait sans test une règle de la conclusion ou un chiffre affiché se décide avec l'auteur du projet.
  Ni messages d'erreur, ni décor, ni mise en forme, déjà tenue par les sorties de référence, qu'on ne réécrit jamais pour faire passer une suppression.
- Sur les vraies données, l'arrivée et la qualité se contrôlent pendant `refresh`, par les tests dbt. Une table bronze vide est permise : dbt doit
  construire même si une source n'a pas répondu.
- Tests sans réseau ; `main` protégée (PR obligatoire, CI verte sur branche à jour).
- Plancher de couverture relevé à la main, jamais abaissé.