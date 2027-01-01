---
name: essai-carte
description: Générer la carte 3D pour une adresse et la vérifier dans le navigateur intégré (rendu, console, deux vues, sons). À utiliser après toute modification de reporting/carte.py, reporting/carte.html, reporting/page_carte/, reporting/contrat_carte.py, reporting/charte.py, reporting/app.py, ingestion/hexagones.py ou des modèles gold qu'affiche la carte.
---

# Essayer la carte

1. Générer sans ouvrir le navigateur du poste :
   `.\.venv\Scripts\python.exe -m ingestion.cli carte --adresse "Place Charles Valentin 59140 Dunkerque" --puissance 12 --sans-ouvrir`
   (`--reconstruire` si le gabarit ou les données ont changé et que la carte n'est pas refaite).
2. Servir `data/reports` : `preview_start` avec la configuration `carte` de
   `.claude/launch.json`, puis ouvrir `/carte.html`.
3. Contrôler : aucune erreur dans la console, la vue « Territoire » (touche 2) s'ouvre sur la carte
   de l'adresse avec sa fiche « Brancher ici ? », en couleurs réelles avec les massifs et les objets autour de
   l'adresse, la vue « Décider » (touche 1) colore les cases selon la survie à 3 ans, un clic sur une case qui joue un
   son bref (`son.el.dataset.son` donne son nom), la mer bleue dans les deux vues, les
   boutons de système électrique en bas à droite.
4. Capture d'écran comme preuve ; signaler tout écart avec les règles « Carte » de PLAN.md.
5. Si `reporting/app.py` ou le parcours a changé : `preview_start` avec la configuration `app`,
   « Nouvelle analyse », une adresse (conclusion, puis critères dépliés un par un) puis deux (côte à côte,
   onglets, caméra cadrée), jusqu'au rapport PDF.
