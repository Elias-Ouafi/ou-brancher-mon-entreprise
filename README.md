# Où brancher mon entreprise

> **Ouvrir une antenne ou déplacer ses locaux à cette adresse : bonne idée ? Ce qui peut bloquer, ce qui
> départage et la démarche suivante, en une commande, à partir des seules données publiques.**

![Démonstration en trois temps : la carte de France colorée par la survie des entreprises à 3 ans, une adresse saisie à Dunkerque, la réponse (ce qui bloque, ce qui aide, la démarche suivante) et un critère déplié ; puis le pipeline, des tables publiques à la carte 3D en passant par PySpark, dbt et DuckDB](docs/exemples/carte_demo.gif)

> **In English.** Should you open or move your business to this French address?
> This tool answers from public data only: what could block it (grid connection, zoning, flood and risk plans),
> what sets it apart (graduates nearby, sale prices of premises, road access, business survival) and the next step to take.
> It gives no score, and says "not available" rather than guess. It runs on your own machine, with a 3D map.
> Stack: about 50 public tables, PySpark, dbt, DuckDB, three.js. Interface and documentation are in French.

*Exemple de référence : un data center de 12 MW et 70 000 MWh par an à Dunkerque (59).*

## Pourquoi

Aider à la prise de décision si c'est une bonne idée de placer son entreprise à cette adresse.

L'outil s'adresse à toute personne qui a un pouvoir de décision dans une entreprise qui veut ouvrir une nouvelle
antenne ou déplacer ses locaux : dirigeant, direction financière, des ressources humaines, immobilière ou des
opérations, quels que soient la taille et le secteur. Qui décide et sur quoi : [PLAN.md](PLAN.md#persona).

## Ce que l'outil répond

Une adresse (et, si on les connaît, le type de projet, la puissance et la consommation) donne la survie à 3 ans observée dans la
zone d'emploi, le compte des critères favorables, à vérifier, défavorables et non évalués (sans note ni total), une conclusion et
la démarche suivante. Un obstacle passe devant tout le reste. La conclusion est l'une des trois :

- **Obstacle relevé** : par exemple, un terrain en zone agricole ou naturelle.
- **À lever d'abord** : un point peut bloquer, par exemple un plan de prévention des risques.
- **Poursuivre l'étude** : rien de bloquant dans les données publiques, ce qui n'est pas un accord.

Elle se lit en deux temps, puis à part ce qui ne change pas d'une adresse à l'autre :

| Temps | Critère | Ce qu'on regarde |
|---|---|---|
| Conditions à remplir | Raccordement | Domaine de tension (HTA, HTB), gestionnaire (Enedis, RTE, EDF SEI en Corse et outre-mer), distance à la ligne HTA d'Enedis et coût minimal pour la rejoindre, zone prioritaire RTE la plus proche |
| | Terrain | Zone du plan local d'urbanisme au point de l'adresse ; friches, zones d'activité et sites clés en main autour |
| | Risques | Périmètre des plans de prévention à l'adresse ou à moins de 250 m, sinon plans de la commune |
| Ce qui départage | Compétences, prix des locaux, accès, tissu économique, survie à 3 ans | Diplômés à 45 min (atout, dans la moyenne ou point faible face aux autres établissements français), prix des locaux vendus (atout, dans la moyenne ou point faible face à la médiane nationale, à 25 % près), minutes jusqu'à l'autoroute, établissements, part de ceux ouverts dans la zone d'emploi encore actifs 3 ans après ; trafic pour la recharge |
| Identique partout | Délai, carbone, facture | Repères nationaux ; en Corse et outre-mer, le carbone départage |

Chaque critère dit d'où vient sa réponse : mesuré à l'adresse, mesuré à la commune ou à la zone, repère national, ou non évalué.

L'ordre de ce qui départage suit le type de projet : c'est un jugement de synthèse, pas une note. Le zonage est lu en un
point : seul un certificat d'urbanisme engage la collectivité.

Le coût du raccordement est un **minimum tiré des barèmes publiés, pas un devis** : en HTA, l'extension jusqu'à la
ligne d'Enedis la plus proche (barème approuvé par la CRE en juillet 2026) ; en HTB, la quote-part due à RTE dans
sept zones mutualisées. Poste de livraison, renforcements et poste source restent sur devis et peuvent dominer.

La **survie à 3 ans** est un constat sur d'autres entreprises (Insee, base Sirene), pas la probabilité que le projet vive. Un modèle
prédictif a été entraîné sur les ouvertures passées : l'activité précise y compte plus que le lieu, qui n'améliore la prévision que de 0,5 % environ à activité égale, rien n'est établi
pour une antenne et ses probabilités ne sont pas assez fiables, donc l'outil ne les affiche pas ([résultats](PLAN.md#kpi-et-métriques)).

Avec `--surface`, le **prix des locaux est estimé à l'adresse** : un modèle statistique part des 100 ventes les plus proches (DVF) et donne un prix
au m², un coût d'achat et une fourchette où tombe une vente sur deux. Sur les ventes de 2025, qu'il n'avait pas vues, il réduit l'erreur de 23 % face à la
médiane de la commune ; l'erreur médiane reste de 32 %. Ce sont des ventes, pas des loyers, bureaux et entrepôts confondus ([résultats](PLAN.md#kpi-et-métriques)).

`sites` fait la recherche inverse : les friches et sites clés en main d'un département compatibles
avec le projet, sans classement ni preuve de capacité électrique.

`diagnose` ajoute les délais nationaux connus (raccordement et autorisations, jamais une prévision pour l'adresse),
les pièces du dossier de raccordement à rassembler (Enedis en HTA, RTE en HTB), la distance maximale au poste source
en HTA à partir de 5 MW, le volume national des projets qui demandent le réseau de RTE,
l'eau, le solaire, la main-d'œuvre, le tissu économique (commune et zone d'emploi), les bornes de recharge et le trafic autour du site,
pour un hub de recharge les aires de repos ou de service à moins de 5 km et qui peut y demander le raccordement, les grands permis
d'industrie et d'entrepôt des cinq dernières années, et une vue aérienne datée.

Il situe aussi la commune face à cinq à huit communes semblables (taille, activités, habitants à 30 km), avec la part d'établissements encore actifs
3 ans après dans leur zone d'emploi : un constat, sans classement. Non disponible pour les plus grandes villes, une grande partie de la banlieue
parisienne, la Corse et l'outre-mer.

## Bonnes pratiques de raccordement

- Le raccordement est de droit, mais sans priorité : le délai dépend de la file d'attente et de la
  saturation locale du poste. Demander tôt, avec une puissance honnête.
- Déclarer au gestionnaire la montée en charge, puissance par année (`--montee`) : il juge le
  calendrier, pas seulement le pic. Au-delà d'environ 40 MW, viser RTE ; vers 10 MW, plutôt
  la distribution (Enedis) ; ces seuils sont indicatifs.
- Le réseau est maillé : la capacité se juge par poste. L'outil situe le projet, l'étude d'Enedis ou
  de RTE tranche.
- Comparer plusieurs adresses avant de déposer une demande (`compare`), sans y chercher un classement.

![Dunkerque et Ajaccio côte à côte pour 12 MW : la conclusion de chacune, puis ce qui les distingue](docs/exemples/comparaison.png)

## Démarrer

Python 3.12 et Java 17 (pour PySpark). Tout tourne sur votre poste, sans compte ni hébergement.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e . dbt-duckdb matplotlib reportlab pytest pytest-cov pytest-httpx pypdf ruff scikit-learn
Copy-Item .env.example .env
```

**Essayer sans rien charger** (base synthétique, chiffres fictifs, une minute la première fois) :

```powershell
.\.venv\Scripts\python.exe -m ingestion.cli demo
```

**Vraies données** (une demi-heure environ, plus 4 Go de fichiers Sirene à télécharger une fois par an, effacés après calcul ; à relancer
pour les rafraîchir) :

```powershell
.\.venv\Scripts\python.exe -m ingestion.cli refresh --months 180
```

**Application** : le navigateur s'ouvre sur `http://127.0.0.1:8770/` ; on saisit une ou deux adresses,
le type de projet et sa puissance si on les connaît, puis « Analyser ». Choisir un type propose un ordre de grandeur, avec sa source, pour la puissance, la
consommation et la surface quand une source officielle sous licence ouverte en donne un (aucun pour un data center) ; une valeur saisie n'est jamais remplacée, et le rapport dit ce qui est
proposé et non saisi. La survie, le compte des critères, la conclusion et la démarche suivante s'affichent d'abord,
puis chaque critère avec son état et sa valeur ; un clic en déplie le détail. Le rapport PDF s'ouvre dans le navigateur
et s'enregistre sous `ou-brancher-son-entreprise.pdf`.

```powershell
.\.venv\Scripts\python.exe -m ingestion.cli app
```

**Ligne de commande** :

```powershell
.\.venv\Scripts\python.exe -m ingestion.cli essentiel --adresse "Place Charles Valentin 59140 Dunkerque" --puissance 12 --conso 70000 --activite data-center
```

```
Survie à 3 ans : 90,3 % des 714 établissements ouverts de 2018 à 2022 dans la zone d'emploi Dunkerque (toutes activités) étaient encore actifs 3 ans après, comme en France à activités égales (89,9 %).
Facteurs : 2 favorables (raccordement, prix des locaux), 1 à vérifier (risques), 0 défavorable ; 2 non évalués (compétences, accès).
Brancher ici ? À lever d'abord : risques.
Démarche suivante : lire le règlement et la carte du plan de prévention, en mairie ou sur georisques.gouv.fr.
Prix moyen : 0,0754 €/kWh HTVA, soit environ 5 280 000 € par an pour 70 000 MWh (tranche IF ; Eurostat)
Acheminement : environ 1 370 000 € HTVA par an, déjà compris dans le prix moyen (TURPE 7 HTA)
Coût du raccordement : au moins 8 090 € à 9 770 € HT pour rejoindre la ligne HTA souterraine d'Enedis à 24 m à vol d'oiseau ; si elle doit partir du poste source, environ 64 200 € par kilomètre hors grande agglomération
Électricité décarbonée : oui (France continentale), 51,9 gCO₂e/kWh, sous le seuil de 100
Locaux d'activité : 976 €/m² à la vente à Dunkerque (médiane de 321 ventes ; DVF), atout face à la médiane nationale de 1 429 €/m²
Zonage d'urbanisme : zone urbaine (UA1ap)
Périmètres de plans de prévention à moins de 250 m : PPRN Littoral Dunkerque Bray Dunes (à 240 m)
```

## Application Windows autonome

Un `.zip` à extraire puis `Ou brancher.exe` à lancer d'un double-clic, sans Python ni Java. Il se
construit depuis un poste où `refresh` a chargé les données :

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe infra/construire_windows.py
```

Le fichier sort dans `dist/` (165 Mo environ). Ses données sont celles du dernier `refresh` et ne se
mettent pas à jour ; Internet reste nécessaire pour trouver l'adresse et interroger les sources à la
demande. L'exécutable n'est pas signé : Windows peut demander une confirmation au premier lancement.

## Commandes

Toutes s'écrivent `.\.venv\Scripts\python.exe -m ingestion.cli <commande>` ; `--help` donne les options.

| Commande | Effet |
|---|---|
| `essentiel` | Réponse courte : survie à 3 ans, compte des critères, conclusion et démarche suivante, puis prix, carbone et locaux d'activité |
| `diagnose` | Diagnostic complet (texte, PDF, Markdown, JSON) |
| `compare` | 2 à 6 adresses : les différences d'abord, sans classement (texte, Markdown, CSV, JSON) |
| `sites` | `--departement 59 [--surface m²] [--puissance MW]` : friches et sites clés en main (texte, CSV, JSON) |
| `app` | Application locale dans le navigateur |
| `carte` | Carte 3D autonome (`data/reports/carte.html`) |
| `vitrine` | Démo statique de la carte dans `data/vitrine`, à publier à la main : cinq adresses d'exemple, aucune adresse saisie sur votre poste. Refuse de construire si une source ne répond pas ; `--brouillon` donne un aperçu marqué comme tel |
| `demo` | `essentiel` et la carte sur une base synthétique |
| `refresh` | Met à jour toutes les sources, puis `dbt build` et compactage du warehouse |
| `compacter` | Réécrit le warehouse sans ses lignes mortes ; `refresh` le fait déjà |
| `europe` | `--adresse "Via Torino 20, Milano, Italia" [--conso MWh] [--activite industrie]` : prix et carbone du pays (UE, Royaume-Uni, Suisse) ; selon les données ouvertes de chacun des onze pays couverts à l'adresse, survie à 3 ans de la région, diplômés de la commune ou du canton, prix des locaux en Italie et loyers fiscaux en Irlande, en Angleterre et au pays de Galles ; à défaut, terrain à bâtir ou logement ; puissance disponible des postes au Portugal et dans une partie du Royaume-Uni |
| `tempo`, `ecowatt`, `report` | Rapport mensuel carbone et créneaux Tempo (comptes RTE requis) |

Les autres commandes de `--help` (`extract`, `ingest`, `load`, `consolidate`, `prix`, `freshness`, `coverage`,
`geocode`) jouent ou contrôlent une étape isolée du chargement.

Options de projet communes à `essentiel`, `diagnose` et `compare` : `--puissance` (MW), `--conso`
(MWh par an), `--montee 2027:5,2028:12` (MW par année, à la place de `--puissance`),
`--activite data-center|irve|industrie|logistique`, `--surface` (m²), `--ca` et `--va`
(€, pour la part de la facture et l'accise réduite), `--courbe` (export CSV de la courbe de charge
Enedis, [exemple](docs/exemples/courbe_industrie_septembre.csv) ; avec un an de mesures en HTA ou
HTB, l'outil donne la puissance à souscrire par classe temporelle et l'économie attendue ; il chiffre
aussi la batterie nécessaire pour réduire la pointe, sans les pertes), `--solaire-kwc` (avec
`--courbe` : la production PVGIS de 2023 déduite heure par heure ; réseau requis).

`diagnose` et `compare` acceptent aussi `--postes` (postes à pourvoir) : les diplômés à 45 min en voiture sont
rapportés à ce nombre. Ce sont des habitants, retraités compris, pas des candidats : le rapport sert à comparer
des adresses (réseau requis).

`--marge-mensuelle` (€, `diagnose` et `compare`) chiffre un retard de mise en service : la marge non réalisée par
mois, puis sur les écarts de délai connus au niveau national. Ce n'est pas le retard prévu à l'adresse ; en HTB,
l'écart repose sur une fourchette sans source officielle trouvée.

Les identifiants RTE (`tempo`, `ecowatt` seulement) se mettent dans `identifiants.local.txt`
(modèle : `identifiants.exemple.txt`), ignoré par git.

## La carte

Une carte 3D hors ligne, générée en une page HTML (three.js embarqué). Deux vues, aux touches 1
et 2 : **Décider** (chaque case prend la couleur de la survie à 3 ans dans sa zone d'emploi face à la France, à activités égales : vert au-dessus,
rouge en dessous, blanc si l'écart n'est pas établi, gris si non évalué ; zones RTE et domaines de tension) et
**Territoire** (relief, massifs, forêts et parcelles de décor, prix moyen, carbone), affichée à l'ouverture. Les deux portent les mêmes
tuiles : critères de l'adresse, centrales, fret, formation, sites clés en main, friches, zones d'activité et Seveso.
La couleur est un constat sur la zone, ni l'effet du lieu ni les chances du projet : une case verte peut porter un obstacle, que ses tuiles signalent. Après un diagnostic complet, elle trace la zone à 45 min en voiture de l'adresse, avec les
diplômés et les habitants de 15 ans ou plus qu'elle compte, et place l'entrée d'autoroute la plus rapide à rejoindre. Un clic sur une case ouvre sa fiche et joue un son bref, celui de son attrait principal
(centrale, port, gare, montagne…) ; le bouton « Son » le coupe. Les seuls noms écrits sur la carte sont ceux des villes des adresses et des 18 chefs-lieux de
région ; ceux des autres lieux apparaissent au survol et dans la fiche. Un curseur horaire suit le carbone des îles.
Touche 0 : le monde en tuiles ; le bouton « Europe » cadre les pays renseignés. La teinte d'un pays dit ce que l'outil en connaît : étude complète (France), chiffres
locaux et électricité (les onze pays de la commande `europe`), prix et carbone de l'électricité seulement (le reste de l'Union européenne), rien. Un clic ouvre ses chiffres : survie à 3 ans
de la région la plus basse à la plus haute, diplômés, prix des locaux ou son remplaçant, puissance disponible, avec la source et l'année sous chaque case, « n.d. » quand rien n'est publié.

Chaque type de tuile (filières de production, ports, aéroports, chantiers rail-route, autoroute, formation, sites clés
en main, friches, zones d'activité, Seveso et critères de l'adresse) a trois niveaux d'importance : le socle gagne un
gradin par niveau et des balises, la tuile grandit et son contenu s'étoffe : un barrage a une chute d'eau, puis deux, puis trois. Les seuils, pris dans la répartition des
données, sont des repères de lecture sans valeur officielle ; la légende les donne. Sur la case de l'adresse, chaque critère
évalué a sa tuile (raccordement, plan de prévention, compétences, prix des locaux, tissu économique, trafic, restriction
d'eau) ; un critère non évalué n'en a pas. La crue du plan de prévention monte et se retire sur la sienne, et son eau transparente
laisse voir les maisons et l'usine englouties. « Compétences » montre une diplômée sous la loupe d'un recruteur, rejointe par
un technicien puis une chercheuse selon le nombre de diplômés à 45 min. « Tissu économique » est une allée commerçante où passe un camion de
ravitaillement et d'où s'envolent des billets ; « Prix des locaux » montre une clé géante et un immeuble en chantier : des décors, pas des mesures.

La case choisie reste en pleine lumière, avec celles dont elle dépend (pôle de fret le plus proche de chaque mode, entrée
d'autoroute) ; une brume froide couvre les autres. Sous la tuile, la fiche liste ce que porte la case : ce qui peut bloquer, ce qui
départage dans l'ordre du projet, puis le contexte. Si une case qui partage un bord avec elle est dans une zone d'emploi mieux placée face à la
France, un liseré vert la désigne sur la carte et la fiche montre les deux tuiles à leur place réelle, la meilleure en pleines couleurs ; la raison
se lit au survol et au lecteur d'écran. C'est indicatif et ne dit rien de l'adresse exacte.

Toutes les tuiles sont hexagonales et leur socle donne un avis : **vert** si la tuile sert le projet (fret, formation, zone
d'activité, site clé en main, raccordement courant, centrale nucléaire…), **rouge** si elle le dessert (Seveso, périmètre d'un plan de prévention,
restriction d'eau, vivier faible, locaux chers), **noir** si cela dépend du projet ou reste à vérifier (autre centrale, friche, trafic). L'atout
du nucléaire, électricité peu carbonée et production abondante, vaut pour tout le réseau : être à côté ne change ni le carbone ni la puissance raccordable.
C'est un repère de lecture : la conclusion ne vient que de la fiche.

Sous les critères, la fiche déplie les communes comparables et les fichiers sources : pour chaque jeu de données, l'adresse du fichier, son empreinte
SHA-256, sa taille et sa date de téléchargement. Un jeu chargé avant ce relevé affiche « non disponible » jusqu'au `refresh` qui le recharge.

La case de l'adresse porte la conclusion. Le cercle et l'antenne du bâtiment sont verts quand rien ne s'oppose au projet, orange
quand une condition reste à lever, d'autant plus rouges qu'il y en a, et rouges devant un obstacle. À l'arrivée puis à
chaque clic sur la case, une musique d'ambiance tourne en boucle, une par conclusion : lumineuse si rien ne s'oppose, avec des
confettis, en suspens si une condition reste à lever, mélancolique devant un obstacle. Le navigateur peut retenir le son jusqu'au
premier clic.

Les pièces et les tuiles sont modélisées dans [Blender](https://www.blender.org) 4.5 LTS par trois scripts :
`infra/modeliser_carte.py` fait les pièces, `infra/tuiles_carte.py` en compose les tuiles, `infra/matieres_carte.py`
calcule les textures PBR (enduit, tôle, bois, feuillage, roche, herbe, pavé : teinte, relief et rugosité) et règle
l'étalonnage des couleurs ; le premier écrit `reporting/modeles/carte.glb`, où une pièce répétée n'est stockée qu'une
fois. La carte ne calcule que les mouvements, l'eau et le terrain. L'étalonnage ne touche pas « Décider », où la
couleur d'une case est un constat.
Blender ne sert qu'à changer ces modèles ; le fichier `.blend` en option permet de les ouvrir :

```powershell
& "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe" --background --factory-startup --python infra/modeliser_carte.py -- build/carte.blend
```

Les sons et les musiques sont sous licence CC0 (libres de droits), trouvés sur [Openverse](https://openverse.org) et taillés par
`infra/preparer_sons.py` (même commande, avec ce script) ; ils illustrent la case, ce ne sont pas des données. Origine :
[vent](https://freesound.org/people/eguaus/sounds/321719) (eguaus), [montagne](https://freesound.org/people/kyles/sounds/454092) (kyles), [bourdonnement](https://freesound.org/people/alienistcog/sounds/125168) (alienistcog), [eau](https://freesound.org/people/kaldark/sounds/240333) (kaldark), [ressac](https://freesound.org/people/Yoyodaman234/sounds/331220) (Yoyodaman234), [port](https://freesound.org/people/coalcon/sounds/636075) (coalcon), [avion](https://freesound.org/people/PostProdDog/sounds/536510) (PostProdDog), [train](https://freesound.org/people/kyles/sounds/455775) (kyles), [oiseaux](https://freesound.org/people/BurghRecords/sounds/554513) (BurghRecords), et pour les musiques « [Good Morning Heaven](https://freesound.org/people/Drakensson/sounds/529624) » (Drakensson, rien ne s'oppose), « [Curious Ambience](https://freesound.org/people/Reg1n0ld/sounds/503244) » (Reg1n0ld, à lever) et « [Calm And Sad Ambient](https://freesound.org/people/Sami_Hiltunen/sounds/652432) » (Sami_Hiltunen, obstacle).

Les noms suivis d'une année, au survol dans la vue « Décider », sont les zones industrielles où RTE prévoit de renforcer
son réseau (schéma décennal SDDR 2025, fiche 5, février 2025). L'année est celle à partir de laquelle la
capacité supplémentaire est visée.

| Ce que dit RTE | Zones |
|---|---|
| Travaux lancés dès les autorisations obtenues | Dunkerque (2028), Le Havre et Fos-sur-Mer (2029) |
| Travaux seulement si les projets industriels de la zone se concrétisent | Vallée de la chimie et Plan-de-Campagne (2029), Loire-Estuaire, Valenciennes, Sud Alsace, Saint-Avold et Sud Île-de-France (2030) |
| Simples exemples d'accélération possible, sans date, sous engagement financier des industriels | Port-la-Nouvelle, Lacq, Châteauroux |

Être proche d'une zone ne donne aucun droit d'accès au réseau, et la zone est placée sur une commune de référence,
pas sur le poste. L'indication compte surtout pour un raccordement à RTE.

![La France en vue Décider : survie à 3 ans de la zone d'emploi, du rouge (moins qu'en France) au vert (plus qu'en France)](docs/exemples/carte_france.png)

### Démo à publier, image et vidéo

`vitrine` construit le dossier de la démo. L'image d'aperçu d'un lien se refait depuis lui avec Chrome ; relancer ensuite `vitrine`, qui la copie.
La vidéo de 30 secondes demande Windows, Chrome et Blender 4.5, et une minute et demie environ : elle écrit `data/video.mp4` et son aperçu
animé `data/video.webp`.

```powershell
.\.venv\Scripts\python.exe infra/image_partage.py data/vitrine
```

```powershell
.\.venv\Scripts\python.exe infra/video_carte.py data/vitrine
```

`?perf=1` à la fin de l'adresse de la carte affiche ses mesures de fluidité.

## Le rapport PDF

Le diagnostic complet de l'exemple tient en quatre pages :
[implantation_dunkerque.pdf](docs/exemples/implantation_dunkerque.pdf).

[![Haut du rapport de Dunkerque : la conclusion, la démarche suivante, huit critères et la vue aérienne du site](docs/exemples/rapport.png)](docs/exemples/implantation_dunkerque.pdf)

## Architecture

```mermaid
flowchart LR
    SRC[("Sources publiques<br>RTE · Enedis · Eurostat · ADEME<br>GASPAR · DVF · IGN · Insee · …")] -->|"ingestion/ (PySpark)"| B["Bronze<br>Parquet + DuckDB (MERGE)"]
    B -->|dbt| S["Silver<br>nettoyé, étoile (dimensions et faits)"]
    S -->|dbt| I["Intermédiaire<br>calculs isolés"]
    I --> G
    S -->|dbt| G["Gold<br>prix, carbone, risques, diagnostic"]
    SEEDS[("Seeds<br>tarifs, barèmes, limites")] --> G
    SEEDS -->|snapshots| H["Historique<br>versions des barèmes"]
    S --> SEM["Sémantique<br>métriques MetricFlow"]
    G --> SEM
    S --> OUT
    G --> OUT(["essentiel · diagnose · compare · carte · app"])
    API[("À la demande<br>BAN · Géorisques · Urbanisme · Réseau HTA · BD TOPO · VigiEau · PVGIS")] --> OUT
```

- **Bronze** : chaque lot est typé par PySpark, écrit en Parquet immuable
  (`data/bronze/<jeu>/ingest_date=…/`), puis fusionné par `MERGE` dans DuckDB : relancer ne duplique rien. Une source
  relue sans changement réutilise le Parquet déjà écrit ; seule sa date de chargement avance. Chaque fichier téléchargé laisse son adresse, son empreinte
  SHA-256, sa taille et sa date dans `bronze.manifeste_sources` : le retélécharger et recalculer l'empreinte dit si la source a changé.
- **Silver** : dbt-duckdb (`dbt/`). Le nettoyage reste en vues ; l'étoile (`dbt/models/silver/etoile/`, dimensions `dim_*` et faits `fct_*` au grain le
  plus fin) s'écrit une seule fois, en tables, pour gold, les sorties et l'analyse en SQL ou en outil de BI.
- **Intermédiaire** : étapes isolées d'un modèle trop long pour se lire d'une traite (`int_*`), calculs horaires et tables d'apprentissage des
  modèles statistiques.
- **Gold** : tables de décision reconstruites à chaque `refresh`. Les barèmes datés
  (TURPE, accise, facteurs ADEME) sont des seeds ; `limites_methodologiques` porte la limite de chaque indicateur.
- **Historique** : snapshots des grilles du TURPE et de l'accise. Une valeur corrigée dans un seed garde sa version d'avant,
  datée du chargement local ; effacer le warehouse efface cet historique.
- **Sémantique** : `dbt/models/semantique/`, sept métriques sur l'étoile et le bilan journalier de gold (consommation, production, émissions, intensité
  carbone, part de l'industrie). Aucune sortie du projet ne passe par elles.
- **À la demande** : ce qui dépend du point et change sans prévenir (urbanisme, réseau HTA, eau, solaire, itinéraires)
  est appelé au moment de la question, jamais stocké ; une source en panne est signalée dans sa section
  sans bloquer le reste.

### Stockage

DuckDB ne rend jamais la place libérée, et chaque fusion laisse des lignes mortes. À la fin de `refresh`, le compactage recopie
les lignes vivantes dans une base neuve, compare le nombre de lignes de chaque table, puis remplace l'ancienne ; en cas d'échec,
l'ancienne reste en place. Fermer l'application avant : Windows refuse de remplacer un fichier ouvert.

Les tables bronze n'ont pas de clé primaire, dont l'index pesait près d'un tiers de la base : la fusion garantit l'unicité et un test dbt la
contrôle sur chaque table. Avec les 50 tables bronze chargées, le warehouse occupe moins de 1 Go.

### Interroger les métriques

`mf` s'installe à part et se lance depuis `dbt/` :

```powershell
.\.venv\Scripts\python.exe -m pip install "dbt-metricflow>=0.16"
$env:ECO2MIX_DUCKDB_PATH = "$PWD\data\warehouse\eco2mix.duckdb"; $env:PYTHONUTF8 = 1; cd dbt
..\.venv\Scripts\dbt.exe parse --profiles-dir .
..\.venv\Scripts\mf.exe query --metrics intensite_carbone_g_kwh --group-by metric_time__year
```

### Essayer le modèle de survie

```powershell
.\.venv\Scripts\python.exe -m ingestion.modele_survie
```

Quatre années d'ouvertures, en une vingtaine de secondes. `--jugement` lira les ouvertures de 2023, quand leurs trois ans
seront publiés (fichier Sirene de décembre 2027).

### Évaluer le prix des locaux

```powershell
.\.venv\Scripts\python.exe -m ingestion.modele_prix_locaux
```

Une demi-minute environ : apprend sur les ventes passées, puis juge sur la dernière année. `refresh` entraîne le modèle sur toutes les ventes et range ses
arbres dans `gold.modele_prix_locaux`, que l'application lit sans scikit-learn. Sans scikit-learn au `refresh`, seule la médiane s'affiche.

### Où lire le code

| Dossier | Contenu |
|---|---|
| `ingestion/` | CLI (`cli.py`), un `extract_*.py` par source, chargement (`pipeline.py`, `warehouse.py`), calculs (`turpe.py`, `courbe.py`), évaluation des modèles de survie et d'implantation (`modele_survie.py`, `modele_implantation.py`, `lien_electricite.py`), prix des locaux (`modele_prix_locaux.py` apprend, `prix_locaux.py` estime), clients à la demande |
| `ingestion/diagnostic/` | `requetes` et `lecture` (warehouse), `modeles`, `lignes_*` (une ligne de sortie par indicateur), `verdict` (critères et conclusion), `essentiel`, `sections`, `completer` (sources à la demande) |
| `reporting/` | Carte 3D (`carte.py`, squelette `carte.html`, modules et styles dans `page_carte/`, contrat des données `contrat_carte.py`), démo en ligne (`vitrine.py`, `page_vitrine/`), application (`app.py` ; `lanceur.py` pour Windows), PDF, Markdown, charte graphique |
| `infra/` | Construction de l'application Windows (`construire_windows.py`), notice et licences livrées avec elle ; maquettes et sons de la carte ; image et vidéo de la démo (`image_partage.py`, `video_carte.py`) |
| `dbt/` | Modèles silver (dont l'étoile), intermédiaires, gold et sémantiques ; seeds, snapshots, tests de données et tests unitaires |
| `ingestion/tests/` | Tests sans réseau et base synthétique (`medallion.py`) |

Ajouter une source : producteur officiel, licence ouverte, extraction vers un Parquet bronze, `MERGE`,
modèles silver et gold, limite dans le seed `limites_methodologiques`.

## Adapter à un autre pays

Le code est sous licence MIT. La voie la plus courte : une source officielle sous licence ouverte par critère, chargée en bronze puis modelée en
silver et gold, avec sa limite dans `limites_methodologiques`. La commande `europe` montre ce qui existe déjà dans onze pays et ce qui y manque
([PLAN.md](PLAN.md#ordre-des-pays)). Un manque s'affiche « non disponible », jamais un chiffre estimé sans le dire.

## Tests

```powershell
.\.venv\Scripts\python.exe .claude/scripts/verifier.py
```

`ruff`, puis `pytest` (1 170 tests sans réseau, `dbt build` sur base synthétique, sorties de référence
figées, couverture plancher de 92,5 %), puis un essai réel sur cinq cas (warehouse et réseau requis). `--rapide` saute `pytest`,
`--sans-essai` saute l'essai réel. Après un changement voulu de libellé :
`pytest ingestion/tests/test_references.py --maj-references`. La CI GitHub Actions joue `ruff` et
`pytest` sous Ubuntu et Windows.

Code sous [licence MIT](LICENSE). [three.js](https://threejs.org) r186 (`reporting/vendor/`, MIT) ;
polices [Spectral](https://github.com/productiontype/Spectral) et [Inter](https://github.com/rsms/inter)
(`reporting/polices/`, SIL OFL 1.1).

État du projet et suite : [PLAN.md](PLAN.md).
