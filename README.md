# Où brancher mon entreprise

> **Un projet de 1 à 50 MW peut-il se brancher à cette adresse ? Qui le raccorde, dans quel délai,
> à quel coût ? Réponse en une commande, à partir des seules données publiques.**

![La carte 3D plonge du monde vers une adresse de Dunkerque, reverdit autour du site, lit un par un les cinq critères du verdict « Brancher ici ? », puis montre le port et les centrales animés en vue Territoire](docs/exemples/carte_demo.gif)

*Exemple de référence : un data center de 12 MW et 70 000 MWh par an à Dunkerque (59).*

## Pourquoi

Plus de 200 projets industriels, près de 33 GW, attendent un raccordement au réseau haute tension
([RTE, juillet 2026](https://www.rte-france.com/actualites/2026-07-03-reussir-electrification-france)).
Pour un projet de 1 à 50 MW, l'électricité peut éliminer un site : le prix est le même
partout (péréquation), mais **la puissance disponible, son délai et le gestionnaire qui raccorde**
dépendent du lieu. Elle ne suffit pas à le choisir : dans les enquêtes auprès de décideurs, la main-d'œuvre
est le critère le plus constant ([critères et sources](PLAN.md#critères-dimplantation)). L'outil rassemble ce que l'open data permet de dire, avec la source et la limite
de chaque chiffre, et écrit « non disponible » plutôt que de deviner.

## Ce que l'outil répond

Une adresse (et, si on les connaît, la puissance et la consommation) donne un verdict « Brancher
ici ? » en cinq critères :

| Critère | Ce qu'on regarde |
|---|---|
| Raccordement | Domaine de tension (HTA, HTB), gestionnaire (Enedis, RTE, EDF SEI en Corse et outre-mer), zone prioritaire RTE la plus proche |
| Risques | Plans de prévention de la commune, sismicité, voisinage (Seveso, installations classées, sols pollués, argiles) |
| Carbone | Facteur du système électrique face au seuil de 100 gCO₂e/kWh, heure par heure sur les îles |
| Facture | Prix moyen par tranche de consommation, part acheminement (TURPE 7), accise réduite possible |
| Foncier | Friches, zones d'activité, sites clés en main, prix des locaux, desserte |

`sites` fait la recherche inverse : les friches et sites clés en main d'un département compatibles
avec le projet, sans classement ni preuve de capacité électrique.

`diagnose` ajoute les délais nationaux connus (raccordement et autorisations, jamais une prévision pour l'adresse),
les pièces du dossier de raccordement à rassembler (Enedis en HTA, RTE en HTB),
l'eau, le solaire, la main-d'œuvre, le tissu économique (commune et zone d'emploi), les bornes de recharge et le trafic autour du site, les grands permis
d'industrie et d'entrepôt des cinq dernières années, et une vue aérienne datée.

**Ce que l'outil ne dit pas**, faute de source publique : la capacité réellement disponible au poste
en consommation (Caparéseau ne publie que la production ; seule l'étude d'Enedis ou de RTE fait foi),
le délai de raccordement propre à l'adresse, le droit effectif à un tarif d'accise réduit, le loyer des locaux.

## Bonnes pratiques de raccordement

- Le raccordement est de droit, mais sans priorité : le délai dépend de la file d'attente et de la
  saturation locale du poste. Demander tôt, avec une puissance honnête.
- Déclarer au gestionnaire la montée en charge, puissance par année (`--montee`) : il juge le
  calendrier, pas seulement le pic. Au-delà d'environ 40 MW, viser RTE ; vers 10 MW, plutôt
  la distribution (Enedis) ; ces seuils sont indicatifs.
- Le réseau est maillé : la capacité se juge par poste. L'outil situe le projet, l'étude d'Enedis ou
  de RTE tranche.
- Comparer plusieurs adresses avant de déposer une demande (`compare`), sans y chercher un classement.

![Dunkerque et Ajaccio côte à côte pour 12 MW : même facture, carbone, risques et gestionnaire différents](docs/exemples/comparaison.png)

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

**Vraies données** (une demi-heure environ ; à relancer pour les rafraîchir) :

```powershell
.\.venv\Scripts\python.exe -m ingestion.cli refresh --months 180
```

**Application** : le navigateur s'ouvre sur `http://127.0.0.1:8770/` ; on saisit une ou deux adresses,
le type de projet et sa puissance si on les connaît, puis « Analyser ». Les cinq critères se lisent
un par un sur une ligne électrique qui s'allume au fil de la lecture (elle compte les critères lus, elle
ne note pas le site) ; le rapport PDF s'ouvre dans le navigateur
et s'enregistre sous `ou-brancher-son-entreprise.pdf`.

```powershell
.\.venv\Scripts\python.exe -m ingestion.cli app
```

**Ligne de commande** :

```powershell
.\.venv\Scripts\python.exe -m ingestion.cli essentiel --adresse "Place Charles Valentin 59140 Dunkerque" --puissance 12 --conso 70000 --activite data-center
```

```
Prix moyen : 0,0754 €/kWh HTVA, soit environ 5 280 000 € par an pour 70 000 MWh (tranche IF ; Eurostat)
Acheminement : environ 1 370 000 € HTVA par an, déjà compris dans le prix moyen (TURPE 7 HTA)
Électricité décarbonée : oui (France continentale), 51,9 gCO₂e/kWh, sous le seuil de 100
Locaux d'activité : 976 €/m² à la vente à Dunkerque (médiane de 321 ventes ; DVF)
Brancher ici ? À vérifier avant de s'engager : risques.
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
| `essentiel` | Réponse courte : prix, carbone, locaux d'activité, verdict |
| `diagnose` | Diagnostic complet (texte, PDF, Markdown, JSON) |
| `compare` | 2 à 6 adresses côte à côte, sans classement (texte, Markdown, CSV, JSON) |
| `sites` | `--departement 59 [--surface m²] [--puissance MW]` : friches et sites clés en main (texte, CSV, JSON) |
| `app` | Application locale dans le navigateur |
| `carte` | Carte 3D autonome (`data/reports/carte.html`) |
| `demo` | `essentiel` et la carte sur une base synthétique |
| `refresh` | Met à jour toutes les sources, puis `dbt build` |
| `europe` | Prix et carbone du pays, dans l'UE |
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
et 2 : **Raccorder** (cases notées du rouge au vert, zones RTE, sites clés en main, centrales) et
**Territoire** (relief, massifs, forêts et parcelles de décor, prix moyen, carbone, friches, zones d'activité, Seveso,
fret et pôles de formation). Après un diagnostic complet, elle trace la zone à 45 min en voiture de l'adresse, avec les
diplômés et les habitants de 15 ans ou plus qu'elle compte, et place l'entrée d'autoroute la plus rapide à rejoindre. Un clic sur une case ouvre sa fiche et joue un son bref, celui de son attrait principal
(centrale, port, gare, montagne…) ; le bouton « Son » le coupe. Un curseur horaire suit le carbone des îles.
Touche 0 : le monde en tuiles.

Les noms suivis d'une année, dans la vue « Raccorder », sont les zones industrielles où RTE prévoit de renforcer
son réseau (schéma décennal SDDR 2025, fiche 5, février 2025). L'année est celle à partir de laquelle la
capacité supplémentaire est visée.

| Ce que dit RTE | Zones |
|---|---|
| Travaux lancés dès les autorisations obtenues | Dunkerque (2028), Le Havre et Fos-sur-Mer (2029) |
| Travaux seulement si les projets industriels de la zone se concrétisent | Vallée de la chimie et Plan-de-Campagne (2029), Loire-Estuaire, Valenciennes, Sud Alsace, Saint-Avold et Sud Île-de-France (2030) |
| Simples exemples d'accélération possible, sans date, sous engagement financier des industriels | Port-la-Nouvelle, Lacq, Châteauroux |

Être proche d'une zone ne donne aucun droit d'accès au réseau, et le nom est posé sur une commune de référence,
pas sur le poste. L'indication compte surtout pour un raccordement à RTE.

![La France en vue Raccorder : cases notées du rouge (défavorable) au vert (favorable)](docs/exemples/carte_france.png)

## Le rapport PDF

Le diagnostic complet de l'exemple tient en trois pages :
[implantation_dunkerque.pdf](docs/exemples/implantation_dunkerque.pdf).

[![Haut du rapport de Dunkerque : le verdict en six lignes et la vue aérienne du site](docs/exemples/rapport.png)](docs/exemples/implantation_dunkerque.pdf)

## Architecture

```mermaid
flowchart LR
    SRC[("Sources publiques<br>RTE · Enedis · Eurostat · ADEME<br>GASPAR · DVF · IGN · …")] -->|"ingestion/ (PySpark)"| B["Bronze<br>Parquet + DuckDB (MERGE)"]
    B -->|dbt| S["Silver<br>nettoyé, codes INSEE"]
    S -->|dbt| G["Gold<br>prix, carbone, risques, diagnostic"]
    SEEDS[("Seeds<br>tarifs, barèmes, limites")] --> G
    G --> ETOILE["Étoile<br>dimensions et faits"]
    G --> OUT(["essentiel · diagnose · compare · carte · app"])
    API[("À la demande<br>BAN · Géorisques · BD TOPO · VigiEau · PVGIS")] --> OUT
```

- **Bronze** : chaque lot est typé par PySpark, écrit en Parquet immuable
  (`data/bronze/<jeu>/ingest_date=…/`), puis fusionné par `MERGE` dans DuckDB : relancer ne duplique rien.
- **Silver et gold** : dbt-duckdb (`dbt/`), reconstruits à chaque `refresh`. Les barèmes datés
  (TURPE, accise, facteurs ADEME) sont des seeds ; `limites_methodologiques` porte la limite de chaque indicateur.
- **Étoile** : `dbt/models/etoile/` (dimensions `dim_*`, faits `fct_etoile_*` tirés des `fct_*` de gold), pour l'analyse en SQL ou en outil de BI.
- **À la demande** : ce qui dépend du point et change sans prévenir (eau, solaire, itinéraires)
  est appelé au moment de la question, jamais stocké ; une source en panne est signalée dans sa section
  sans bloquer le reste.

### Où lire le code

| Dossier | Contenu |
|---|---|
| `ingestion/` | CLI (`cli.py`), un `extract_*.py` par source, chargement (`pipeline.py`, `warehouse.py`), calculs (`turpe.py`, `courbe.py`), évaluation du modèle d'implantation (`modele_implantation.py`, `lien_electricite.py`), clients à la demande |
| `ingestion/diagnostic/` | `requetes` et `lecture` (warehouse), `modeles`, `lignes_*` (une ligne de sortie par indicateur), `verdict` (cinq critères), `essentiel`, `sections`, `completer` (sources à la demande) |
| `reporting/` | Carte 3D (`carte.py`, `carte.html`), application (`app.py` ; `lanceur.py` pour Windows), PDF, Markdown, charte graphique |
| `infra/` | Construction de l'application Windows (`construire_windows.py`), notice et licences livrées avec elle |
| `dbt/` | Modèles bronze, silver, gold, étoile ; seeds et leurs tests |
| `ingestion/tests/` | Tests sans réseau et base synthétique (`medallion.py`) |

Ajouter une source : producteur officiel, licence ouverte, extraction vers un Parquet bronze, `MERGE`,
modèles silver et gold, limite dans le seed `limites_methodologiques`.

## Tests

```powershell
.\.venv\Scripts\python.exe .claude/scripts/verifier.py
```

`ruff`, puis `pytest` (925 tests sans réseau, `dbt build` sur base synthétique, sorties de référence
figées, couverture plancher de 92,5 %), puis un essai réel sur cinq cas (warehouse et réseau requis). `--rapide` saute `pytest`,
`--sans-essai` saute l'essai réel. Après un changement voulu de libellé :
`pytest ingestion/tests/test_references.py --maj-references`. La CI GitHub Actions joue `ruff` et
`pytest` sous Ubuntu et Windows.

## Sources et licence

Toutes les sources sont officielles et en licence ouverte : [ODRÉ](https://odre.opendatasoft.com)
(RTE), [Eurostat](https://ec.europa.eu/eurostat), [ADEME](https://data.ademe.fr),
[BAN](https://adresse.data.gouv.fr), [Géorisques](https://www.georisques.gouv.fr),
[Enedis](https://opendata.enedis.fr), [EDF SEI](https://opendata.edf.fr),
[Ember](https://ember-energy.org), [DVF](https://www.data.gouv.fr/en/datasets/dvf),
[Cartofriches](https://cartofriches.cerema.fr), [France Chaleur Urbaine](https://www.data.gouv.fr/datasets/64f05d3568e4d575eb454ffe),
[Insee](https://www.insee.fr), [France Travail](https://www.data.gouv.fr/datasets/561fa564c751df4f2acdbb48),
[Urssaf](https://www.data.gouv.fr/datasets/5efd242c72595ba1a48628f2) (salariés par commune et activité, ODbL),
ministère chargé de l'Enseignement supérieur ([étudiants inscrits par établissement](https://data.enseignementsup-recherche.gouv.fr/explore/dataset/fr-esr-atlas_regional-effectifs-d-etudiants-inscrits-detail_etablissements/)),
[IGN](https://geoservices.ign.fr) (BD TOPO, BD ORTHO, altimétrie),
[VigiEau](https://vigieau.gouv.fr), [Sandre](https://www.sandre.eaufrance.fr),
[PVGIS](https://joint-research-centre.ec.europa.eu/photovoltaic-geographical-information-system-pvgis_en),
[transport.data.gouv.fr](https://transport.data.gouv.fr/datasets/base-nationale-des-points-de-recharge-pour-vehicules-electriques-en-france-irve) (bornes de recharge),
[trafic du réseau routier national](https://www.data.gouv.fr/datasets/trafic-moyen-journalier-annuel-sur-le-reseau-routier-national),
SDES ([fret maritime](https://www.data.gouv.fr/datasets/maritime-transport-de-marchandises),
[permis de construire Sitadel](https://www.data.gouv.fr/datasets/689c42fa521ccf80ce954f83/)),
[DGAC](https://www.data.gouv.fr/datasets/64808a5811da153f1439914c),
[SNCF Réseau](https://www.data.gouv.fr/datasets/chantiers-de-transport-combines),
[Natural Earth](https://www.naturalearthdata.com), [Nominatim](https://nominatim.openstreetmap.org) (© OpenStreetMap),
barèmes de la CRE (TURPE 7), schéma décennal de RTE (SDDR 2025), textes de [Légifrance](https://www.legifrance.gouv.fr) (accise, obligations de solarisation).
La licence de chaque jeu livré avec l'application Windows est dans
[SOURCES-ET-LICENCES.txt](infra/windows/SOURCES-ET-LICENCES.txt).

Code sous [licence MIT](LICENSE). [three.js](https://threejs.org) r186 (`reporting/vendor/`, MIT) ;
polices [Spectral](https://github.com/productiontype/Spectral) et [Inter](https://github.com/rsms/inter)
(`reporting/polices/`, SIL OFL 1.1).

État du projet et suite : [PLAN.md](PLAN.md).
