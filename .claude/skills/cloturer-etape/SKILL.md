---
name: cloturer-etape
description: Clore une étape du plan : vérification complète (ruff, pytest, essai réel), mise à jour de README et PLAN, branche, commit et PR. À utiliser quand une étape de PLAN.md est terminée ou que l'utilisateur dit « c'est fini », « on clôt l'étape ».
---

# Clore une étape

1. **Vérifier** : `.\.venv\Scripts\python.exe .claude/scripts/verifier.py`. Tout doit être vert,
   y compris l'essai réel. Si le warehouse est absent ou périmé, proposer un `refresh` (une
   demi-heure environ) plutôt que sauter l'essai. Ajouter un essai réel propre à l'étape, sur un
   cas du persona (12 MW et 70 000 MWh à Dunkerque par défaut, sinon le type d'entreprise que
   l'étape vise), et en citer la sortie.
2. **PLAN.md** : ligne dans le tableau « État », étape retirée de « Prochaines étapes », règle (sans date) dans
   « Décisions en vigueur » si un choix a été fait ; la limite nouvelle d'une source va dans le seed
   `limites_methodologiques`. Ni date de jalon ni historique : le plan dit l'état présent.
3. **README.md** : commandes et options ; sources et licences dans
   `infra/windows/SOURCES-ET-LICENCES.txt`. Si la suite de tests a changé, nombre de tests
   dans README, PLAN et CLAUDE.md.
4. **Git** : branche depuis `main` à jour, commit en français (titre court, corps qui dit l'étape
   et le pourquoi), push, PR vers `main`. Ne jamais pousser sur `main`.
5. Rapporter : ce qui est vérifié, ce qui ne l'est pas, le lien de la PR.
