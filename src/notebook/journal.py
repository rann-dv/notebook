"""(C) Le pont vers logbook, s'il est installé avec Notebook (27/12/2026, Divin : « il est toujours connecté au logbook »).

Une note qui est le cours d'un chapitre propose son questionnaire en la quittant, comme dans lgb. Sans logbook, Notebook marche
quand même : aucune note n'est un cours."""

from __future__ import annotations

from importlib import import_module


def _logbook(module: str):
    try:
        return import_module(f"mon_parcours_cyber.{module}")
    except ModuleNotFoundError as erreur:
        if erreur.name != "mon_parcours_cyber":
            raise                        # logbook est là mais cassé : le dire, pas le cacher
        return None


def rattache(store, chemin) -> tuple:
    """(module, chapitre) dont `chemin` est le cours."""
    cours = _logbook("cours")
    return cours.rattache(store, chemin) if cours else (None, None)


def questions(chemin) -> list:
    cours = _logbook("cours")
    return cours.questions(chemin) if cours else []


def questionnaire(store, chemin, module, chapitre):
    return _logbook("quiz").QuizScreen(store, chemin, module, chapitre)


def store():
    """Le journal tel qu'il est maintenant ; une erreur s'il n'y en a pas (l'app en prend alors un vide)."""
    principal = _logbook("__main__")
    if principal is None:
        raise LookupError("logbook n'est pas installé")
    return _logbook("storage").LogbookStore(principal._find_root(), notes_root=principal._notes_root())
