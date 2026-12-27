# Notebook

Éditeur de notes Markdown dans le terminal (Textual).

```bash
nb              # l'accueil
nb DOSSIER      # ce dossier
nb NOTE.md      # cette note (créée si elle n'existe pas)
```

`Espace` montre toutes les touches. `socle.py` est partagé avec logbook, qui dépend de ce dépôt ; `journal.py` est le seul lien
dans l'autre sens, facultatif. Tests : `uv run python -m unittest tests/test_notebook.py`.
