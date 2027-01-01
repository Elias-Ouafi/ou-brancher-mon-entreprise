# Où brancher mon entreprise : consignes pour Claude

Le projet se décrit dans [README.md](README.md) (usage, architecture) et [PLAN.md](PLAN.md) (état,
étapes, décisions en vigueur). Les lire avant toute étape ; ce fichier ne les répète pas. La
prochaine étape se lit dans « Prochaines étapes » de PLAN ; une étape finie en sort pour devenir une
ligne de « État » (skill `cloturer-etape`).

Objectif : aider à décider s'il est judicieux d'implanter son entreprise à une adresse. Un travail qui
ne change pas cette décision passe après les étapes du plan.

## Environnement

- Windows, PowerShell. Python 3.12 dans `.venv` (pas de `uv` sur ce poste), Java 17 pour PySpark.
- Tout se lance par `.\.venv\Scripts\python.exe -m …` depuis la racine du dépôt.
- `data/` (bronze, warehouse DuckDB, rapports) n'est pas versionné et se recrée par
  `python -m ingestion.cli refresh --months 180`. DuckDB n'accepte qu'un writer : pas de session
  `duckdb` ouverte pendant un `refresh` (une demi-heure environ) ou un `dbt build`.
- L'application Windows se construit par `infra/construire_windows.py` ; `build/` et `dist/` ne sont
  pas versionnés. Elle n'embarque ni PySpark ni dbt : `app` ne doit jamais les importer.
- `reporting/modeles/carte.glb` sort de Blender 4.5 LTS : modifier `infra/modeliser_carte.py` (pièces), `infra/tuiles_carte.py` (tuiles) ou `infra/matieres_carte.py` (textures, étalonnage) et relancer le premier (commande
  dans « La carte » du README), jamais le fichier à la main. Ni les tests ni l'application n'ont besoin de Blender.
- `identifiants.local.txt` et `.env` ne se lisent pas et ne se citent jamais.
- `prive/` est ignoré par git : rien n'en sort vers README, PLAN ou un commit.

## Vérifier

`python .claude/scripts/verifier.py` joue dans l'ordre ce que la CI joue, puis l'essai réel :

1. `ruff check .` et `ruff format --check .`
2. `pytest` (1 171 tests sans réseau, couverture mesurée, plancher 92,5 %, dont un `dbt build` sur base synthétique ;
   sorties de référence réécrites par `pytest ingestion/tests/test_references.py --maj-references`)
3. essai réel, cinq cas avec leur attendu (warehouse et réseau requis) : `essentiel` à
   Dunkerque (12 MW et 70 000 MWh), `diagnose` à 45 MW, `compare`, Ajaccio, `/api/analyse`

`python .claude/scripts/epreuve.py` rejoue vingt adresses et leur conclusion attendue : à lancer après tout changement du verdict.

`--rapide` saute pytest, `--sans-essai` saute l'essai réel, `--complet` ajoute un `diagnose` avec
les sources à la demande. Une étape du plan n'est cochée qu'après
les trois, sur un cas du persona (12 MW à Dunkerque par défaut).

## Règles du projet

- Persona : toute personne qui a un pouvoir de décision dans une entreprise qui veut ouvrir une antenne ou
  déplacer ses locaux, toutes tailles et tous secteurs, bureaux compris (« Persona » de PLAN). Les projets de
  1 à 50 MW en sont le cas le plus exigeant en électricité, pas la limite.
- Local et à la demande : jamais de tâche planifiée, cron, workflow programmé ni Airflow. L'analyse se lance
  sur son poste ; seule une démo statique de la carte peut être en ligne, sans serveur, compte ni suivi des
  visiteurs, publiée à la main. Le projet se présente à des recruteurs depuis le dépôt GitHub.
- Nouvelle source : producteur officiel, licence ouverte ; bronze Parquet immuable + `MERGE`
  DuckDB, silver et gold en dbt, limite dans le seed `limites_methodologiques`
  (skill `nouvelle-source`).
- Code le plus simple possible ; commentaires sur la logique seulement (règle, piège d'une source,
  raison d'un choix), jamais d'en-tête d'utilité par fonction ou par modèle.
- Documentation en français (sauf un résumé de cinq lignes en anglais en tête du README), dans README et PLAN
  seulement, au présent : ni historique, ni intention abandonnée, ni date de jalon (git garde la chronologie).
  Tout chiffre a sa source et sa limite ;
  « non disponible » plutôt qu'un chiffre inventé. Le PDF fait exception : court et visuel, il ne
  garde que la limite de chaque critère ; texte, Markdown et JSON les portent toutes.
- Application : deux adresses au plus, saisies dans la fenêtre d'accueil ; au-delà, `compare`.
- Tests sans réseau : API simulées (`pytest-httpx`), fixture `no_network`, `medallion_db` pour dbt.

## Git

`main` est protégée (PR obligatoire, CI verte sur branche à jour). Travailler sur une branche,
messages de commit en français, puis PR. Ne jamais pousser sur `main` ni forcer un push.
