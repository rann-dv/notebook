"""NOTEBOOK (commande nb) : l'éditeur de logbook, seul (25/12/2026, Divin : « c'est devenu un vrai éditeur capable d'être
indépendant ; il est toujours connecté au logbook, mais je peux l'ouvrir, avoir une page d'accueil et commencer une
nouvelle note ou ouvrir depuis un dossier »).

Une app SŒUR, pas une copie : l'éditeur (lecteur.py), l'explorateur, la recherche et l'accueil sont ceux de logbook ; ce
fichier ne change que l'accueil, le dossier de travail et les mots (« note » au lieu de « cours »). Une amélioration de
l'éditeur sert donc aux deux.

  nb                 l'accueil, sur le dernier dossier ouvert
  nb DOSSIER         l'accueil, sur ce dossier
  nb NOTE.md         la note ; elle est créée si elle n'existe pas

Ce qui reste relié au logbook : le thème et les réglages d'affichage (communs), « c » qui ouvre le dossier des cours, et
une note qui est le cours d'un chapitre : la quitter propose son questionnaire et met le chapitre à jour, comme dans lgb.
Sans journal sur la machine, Notebook marche quand même.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.widgets import Button, Static

from .explorateur import Explorateur, Saisie
from .lecteur import Lecture, LecteurScreen
from .recherche import RechercheScreen
from .ui import APP_CSS, HomeScreen, LogbookApp, english_now

EXTENSIONS = {".md", ".markdown", ".txt"}
RECENTES = 5


# ══ ce que Notebook retient : le dossier et les dernières notes ═══════════════════════════════

def _etat_path() -> Path:
    racine = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return racine / "notebook" / "etat.json"


def lit_etat() -> dict:
    try:
        etat = json.loads(_etat_path().read_text(encoding="utf-8"))
        return etat if isinstance(etat, dict) else {}
    except (OSError, ValueError):
        return {}


def ecrit_etat(etat: dict) -> None:
    chemin = _etat_path()
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        temporaire = chemin.with_suffix(".tmp")
        temporaire.write_text(json.dumps(etat, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporaire, chemin)
    except OSError:
        pass                                  # confort seulement : jamais une raison de bloquer l'éditeur


def _tilde(chemin: Path) -> str:
    maison = str(Path.home())
    texte = str(chemin)
    return "~" + texte[len(maison):] if texte == maison or texte.startswith(maison + "/") else texte


class StoreVide:
    """Pas de journal sur cette machine : aucun module, donc aucun cours rattaché."""

    def __init__(self) -> None:
        self.root, self.modules, self.notes_root = Path.home(), [], None


# ══ les panneaux de l'éditeur, avec les mots de Notebook ══════════════════════════════════════

class ExplorateurNotes(Explorateur):
    TOUCHES = "  n note · N dossier · r renommer · d supprimer"
    MOTS = {"aucun": "aucune note", "ouvert": "la note ouverte", "nouveau": "Nouvelle note", "nom": "Nom de la note :",
            "renommer": "Renommer la note",
            "occupe": "C'est la note ouverte : ouvre-en une autre avant de la supprimer."}


class ChoixDossier(ExplorateurNotes):
    """Le même explorateur, qui rend un DOSSIER : la liste ne montre que les dossiers, l'aperçu ce qu'ils contiennent.
    M / J entrent et remontent comme d'habitude ; Entrée ouvre le dossier choisi, o celui où l'on se trouve."""

    TITRE = "Ouvrir un dossier"
    TOUCHES = "  Entrée ouvrir ce dossier · o celui où je suis · N créer"
    MOTS = {**ExplorateurNotes.MOTS, "aucun": "aucun sous-dossier · o l'ouvre"}

    def _enfants(self, dossier: Path, filtre: str = "") -> list[Path]:
        return [p for p in super()._enfants(dossier, filtre) if p.is_dir()]

    def _apercu_dossier(self, dossier: Path) -> list[Path]:
        return super()._enfants(dossier)

    def on_key(self, event) -> None:
        car = event.character if event.is_printable and "+" not in event.key else None
        if not self.saisie:
            choisi = self._choisi() if event.key == "enter" else self.dossier if car == "o" else None
            if choisi is not None or event.key == "enter":
                event.stop()
                event.prevent_default()
                self.dismiss(choisi or self.dossier)
                return
            if car in ("n", "r", "d"):
                event.stop()                  # ici on choisit : renommer et supprimer restent dans l'explorateur
                event.prevent_default()
                return
        # Textual appelle aussi le on_key de la classe mère, sauf après prevent_default : rien à relayer


class RechercheNotes(RechercheScreen):
    MOTS = {"invite": "Chercher une note...", "taper": "Taper pour chercher une note...", "aucun": "Aucune note trouvée"}


def _en_notes(texte: str) -> str:
    for cours, note in (("Cours ouvert précédent", "Note précédente"), ("Cours ouvert suivant", "Note suivante"),
                        ("Cours ouverts", "Notes ouvertes"), ("Autres cours ouverts", "Autres notes ouvertes"),
                        ("les autres cours", "les autres notes"), ("tous les cours", "toutes les notes"),
                        ("des cours", "des notes"), ("un cours", "une note"), ("ce cours", "cette note"),
                        ("Quitter → questionnaire", "Fermer la note")):
        texte = texte.replace(cours, note)
    return texte


# ══ l'éditeur ═════════════════════════════════════════════════════════════════════════════════

class NoteScreen(LecteurScreen, inherit_bindings=False):
    NOM = "notebook"
    AIDE = "Entrée plier  q fermer"
    BINDINGS = [Binding(b.key, b.action, _en_notes(b.description), show=b.show) for b in LecteurScreen.BINDINGS]
    LEADER_SIMPLES = tuple((t, a, _en_notes(d)) for t, a, d in LecteurScreen.LEADER_SIMPLES)
    LEADER_GROUPS = {
        touche: (_en_notes(nom), tuple((t, a, _en_notes(d)) for t, a, d in entrees))
        for touche, (nom, entrees) in LecteurScreen.LEADER_GROUPS.items()
    }

    def __init__(self, *args, neuve: bool = False) -> None:
        super().__init__(*args)
        self.neuve = neuve

    def on_mount(self) -> None:
        # celui de LecteurScreen est appelé par Textual, lui aussi
        self.app.retient(self.chemin)
        if self.neuve:
            self.call_after_refresh(self._commence)

    def _commence(self) -> None:
        """Une note neuve s'ouvre prête à écrire, sous son titre."""
        lecture = self.query_one(Lecture)
        lecture.entre_edition()
        lecture._instantane()
        if lecture.brut[-1]:
            lecture.brut.append("")
        lecture.brut.append("")
        lecture.ligne_ed, lecture.col_ed = len(lecture.brut) - 1, 0
        lecture.mode = "insertion"
        lecture._reconstruit()
        self.etat()

    def racine(self) -> Path:
        return self.app.dossier

    def action_explorateur(self) -> None:
        # la note peut venir d'ailleurs que du dossier de travail : l'explorateur s'ouvre alors chez elle
        racine = self.racine()
        if racine.resolve() not in self.chemin.resolve().parents:
            racine = self.chemin.parent
        self.app.push_screen(ExplorateurNotes(racine, self.chemin),
                             lambda chemin: self._ouvre_resultat((chemin, None)) if chemin else self.refresh())

    def action_recherche(self, onglet: str = "contenu") -> None:
        self.app.push_screen(RechercheNotes(self.racine(), onglet), self._ouvre_resultat)

    def _quitte(self) -> None:
        from . import cours

        if self.chapitre is not None and cours.questions(self.chemin):
            # le journal est RELU juste avant : Notebook reste ouvert des heures, et le questionnaire réécrit tout l'état ;
            # avec celui du démarrage, il effacerait ce que lgb a enregistré entre-temps
            self.app.relit_journal()
            self.store = self.app.store
            self.module, self.chapitre = cours.rattache(self.store, self.chemin)
            super()._quitte()
        else:
            self.app.pop_screen()


# ══ l'accueil ═════════════════════════════════════════════════════════════════════════════════

def _libelle(touche: str, texte: str, largeur: int) -> Content:
    texte = texte if len(texte) <= largeur else texte[: largeur - 1] + "…"
    # assemblé, pas du balisage : un nom de fichier peut contenir des crochets
    return Content.assemble((touche, "bold $lb-primary"), "  ", ("·", "$lb-muted"), "  ", texte.ljust(largeur))


class AccueilNotebook(HomeScreen, inherit_bindings=False):
    LOGO = "NOTEBOOK"
    PREMIER = "#nb-nouvelle"
    # SA COULEUR A LUI (26/12/2026, Divin : « change le rose de l accueil ») : sauge desaturee, meme douceur que le rose de
    # lgb (qui le garde), lueur presque blanche teintee de vert
    LOGO_COULEURS = ((150, 178, 160), (232, 244, 236))   # #96b2a0 / #e8f4ec
    BOUTONS = (
        ("n", "nouvelle", "Nouvelle note"),
        ("o", "dossier", "Ouvrir un dossier"),
        ("e", "explorer", "Explorer le dossier"),
        ("f", "chercher", "Chercher une note"),
        ("c", "cours", "Cours du logbook"),
    )
    BINDINGS = [
        *(Binding(touche, action, nom) for touche, action, nom in BOUTONS),
        Binding("s", "chercher('contenu')", "Chercher dans toutes les notes"),
        *(Binding(str(n), f"recente({n})", "", show=False) for n in range(1, RECENTES + 1)),
        Binding("q", "quit", "Quitter"),
        Binding("k,up,ctrl+k", "focus_menu_up", "Monter", show=False),
        Binding("l,down,ctrl+l", "focus_menu_down", "Descendre", show=False),
        Binding("j,left", "colonne(0)", show=False),
        Binding("m,right", "colonne(1)", show=False),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="home-layout"):
            with Vertical(id="home-content"):
                yield Static("", id="brand-title", markup=False)
                yield Static("", id="brand-subtitle", markup=False)
            with Vertical(id="home-panel-center"):
                with Vertical(id="home-card"):
                    with Horizontal(id="home-menu"):
                        with Vertical(id="nb-actions"):
                            for touche, action, nom in self.BOUTONS:
                                yield Button(_libelle(touche, nom, 19), id=f"nb-{action}")
                        with Vertical(id="nb-recentes"):
                            for n in range(1, RECENTES + 1):
                                yield Button("", id=f"nb-recente-{n}")
                            yield Static("Tes dernières notes\nviendront ici.", id="nb-vide")
                    yield Static("", id="home-status", markup=False)

    def on_screen_resume(self) -> None:
        self._refresh_recentes()

    def on_resize(self) -> None:
        self.call_after_refresh(self._refresh_recentes)

    def _refresh_recentes(self) -> None:
        if not self.query("#nb-recentes"):
            return
        self.query_one("#brand-subtitle", Static).update(_tilde(self.app.dossier))
        self.recentes = self.app.recentes()
        # les deux colonnes calées à gauche pareil : les libellés remplissent la case
        place = max(10, self.query_one("#nb-recentes").size.width - 11)
        for touche, action, nom in self.BOUTONS:
            self.query_one(f"#nb-{action}", Button).label = _libelle(touche, nom, place)
        for n in range(1, RECENTES + 1):
            bouton = self.query_one(f"#nb-recente-{n}", Button)
            bouton.display = n <= len(self.recentes)
            if bouton.display:
                bouton.label = _libelle(str(n), self.recentes[n - 1].stem, place)
        self.query_one("#nb-vide").display = not self.recentes

    def _refresh_meta(self) -> None:
        self.query_one("#home-status", Static).update(english_now(datetime.now()))

    def _fetch_weather(self) -> None:
        """Pas de météo ici : Notebook n'envoie rien sur le réseau."""

    def _actions_boutons(self) -> dict:
        actions = {f"nb-{action}": getattr(self, f"action_{action}") for _t, action, _n in self.BOUTONS}
        for n in range(1, RECENTES + 1):
            actions[f"nb-recente-{n}"] = lambda n=n: self.action_recente(n)
        return actions

    # ── déplacements : deux colonnes ──────────────────────────────────────────────────────────
    def _colonnes(self) -> list[list[Button]]:
        return [[b for b in self.query(f"{nom} Button") if b.display] for nom in ("#nb-actions", "#nb-recentes")]

    def _ou(self) -> tuple[int, int]:
        for c, boutons in enumerate(self._colonnes()):
            if self.app.focused in boutons:
                return c, boutons.index(self.app.focused)
        return 0, 0

    def _move_menu_focus(self, offset: int) -> None:
        c, n = self._ou()
        boutons = self._colonnes()[c]
        boutons[min(max(n + offset, 0), len(boutons) - 1)].focus()

    def action_colonne(self, cible: int) -> None:
        boutons = self._colonnes()[cible]
        if boutons:
            boutons[min(self._ou()[1], len(boutons) - 1)].focus()

    # ── actions ───────────────────────────────────────────────────────────────────────────────
    def action_nouvelle(self) -> None:
        self.app.push_screen(Saisie("Nouvelle note", "Nom de la note :"),
                             lambda nom: self.app.cree(self.app.dossier / nom) if nom else None)

    def action_dossier(self) -> None:
        dossier, maison = self.app.dossier, Path.home()
        racine = maison if maison in dossier.parents or dossier == maison else Path("/")
        self.app.push_screen(ChoixDossier(racine, dossier if dossier != racine else None),
                             lambda choisi: self._change(choisi) if choisi else None)

    def _change(self, dossier: Path) -> None:
        self.app.change_dossier(dossier)
        self._refresh_recentes()

    def action_explorer(self) -> None:
        self.app.push_screen(ExplorateurNotes(self.app.dossier), lambda chemin: self.app.ouvre(chemin) if chemin else None)

    def action_chercher(self, onglet: str = "fichiers") -> None:
        self.app.push_screen(RechercheNotes(self.app.dossier, onglet),
                             lambda r: self.app.ouvre(r[0], r[1] if r[1] else None) if r else None)

    def action_cours(self) -> None:
        cours = getattr(self.store, "notes_root", None)
        if cours is None or not Path(cours).is_dir():
            self.notify("Le dossier des cours du logbook est introuvable.", severity="warning", timeout=4)
            return
        self._change(Path(cours))
        self.action_explorer()

    def action_recente(self, n: int) -> None:
        if n <= len(self.recentes):
            self.app.ouvre(self.recentes[n - 1])


# ══ l'app ═════════════════════════════════════════════════════════════════════════════════════

class NotebookApp(LogbookApp):
    TITLE = "Notebook"
    CSS = APP_CSS + """
    /* deux colonnes de 5 cases de 3 lignes, une ligne d'air, la date, le contour */
    #home-card { height: 19; max-height: 19; }
    /* MOINS DE CADRES (26/12, Divin : « sature, pas tres beau ») : plus de contour autour de chaque case, seul le cadre
       exterieur reste ; la case choisie est marquee par un fond discret, le survol par le texte */
    #home-menu Button { border: none; height: 3; content-align: left middle; padding: 0 2; }
    #home-menu Button:focus { border: none; background: $lb-border 40%; }
    #home-menu Button:hover { border: none; color: $lb-primary; }
    #home-menu { height: 15; }
    #nb-actions { width: 1fr; height: 15; margin: 0 1 0 0; }
    #nb-recentes { width: 1fr; height: 15; margin: 0 0 0 1; }
    #nb-vide { height: 15; content-align: center middle; text-align: center; color: $lb-muted; }
    """

    def __init__(self, fabrique, dossier: Path | None = None, note: Path | None = None) -> None:
        self.fabrique = fabrique                      # construit le store du journal ; peut échouer
        super().__init__(self._journal())
        etat = lit_etat()
        cours = getattr(self.store, "notes_root", None)
        retenu = Path(etat["dossier"]) if isinstance(etat.get("dossier"), str) else None
        self.dossier = next((Path(d) for d in (dossier, retenu, cours) if d and Path(d).is_dir()), Path.home())
        if dossier is not None:
            self.change_dossier(dossier)
        self.open_course = note

    def _journal(self):
        try:
            return self.fabrique()
        except Exception:
            return StoreVide()

    def relit_journal(self) -> None:
        self.store = self._journal()

    def accueil(self) -> AccueilNotebook:
        return AccueilNotebook(self.store)

    def lecteur(self, chemin, ligne: int | None = None, neuve: bool = False) -> NoteScreen:
        from .cours import rattache

        module, chapitre = rattache(self.store, chemin)
        return NoteScreen(self.store, Path(chemin), module, chapitre, ligne, neuve=neuve)

    def ouvre(self, chemin: Path, ligne: int | None = None) -> None:
        if not Path(chemin).is_file():
            self.notify("Cette note n'existe plus.", severity="warning", timeout=3)
            return
        self.push_screen(self.lecteur(chemin, ligne))

    def cree(self, chemin: Path) -> None:
        chemin = chemin if chemin.suffix in EXTENSIONS else chemin.with_name(chemin.name + ".md")
        if chemin.exists():
            self.notify(f"« {chemin.name} » existe déjà : je l'ouvre.", timeout=3)
            self.ouvre(chemin)
            return
        try:
            nouvelle_note(chemin)
        except OSError as erreur:
            self.notify(f"Création impossible : {erreur}", severity="error", timeout=5)
            return
        self.push_screen(self.lecteur(chemin, neuve=True))

    def change_dossier(self, dossier: Path) -> None:
        self.dossier = Path(dossier)
        ecrit_etat({**lit_etat(), "dossier": str(self.dossier)})

    def recentes(self) -> list[Path]:
        connues = lit_etat().get("recentes", [])
        return [Path(c) for c in connues if isinstance(c, str) and Path(c).is_file()][:RECENTES]

    def retient(self, chemin: Path) -> None:
        chemin = str(Path(chemin).resolve())
        etat = lit_etat()
        connues = [c for c in etat.get("recentes", []) if isinstance(c, str) and c != chemin]
        ecrit_etat({**etat, "recentes": [chemin, *connues][:20]})


def nouvelle_note(chemin: Path) -> None:
    # « x » : jamais par-dessus un fichier apparu entre-temps
    with chemin.open("x", encoding="utf-8") as sortie:
        sortie.write(f"# {chemin.stem}\n")


def main() -> None:
    os.environ.setdefault("LOGBOOK_APP", "notebook")   # son propre theme (themes._theme_path, 26/12)
    lecteur = argparse.ArgumentParser(prog="nb", description="Notebook : l'éditeur de notes de logbook.")
    lecteur.add_argument("chemin", nargs="?", help="un dossier, ou une note (créée si elle n'existe pas)")
    chemin = lecteur.parse_args().chemin
    dossier = note = None
    if chemin:
        cible = Path(chemin).expanduser().resolve()
        if cible.is_dir():
            dossier = cible
        else:
            if not cible.suffix and not cible.exists():
                cible = cible.with_name(cible.name + ".md")
            if cible.suffix.lower() not in EXTENSIONS:
                lecteur.error(f"« {cible.name} » : Notebook ouvre les notes ({', '.join(sorted(EXTENSIONS))}).")
            try:
                if not cible.exists():
                    nouvelle_note(cible)
                cible.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as erreur:
                lecteur.error(f"impossible d'ouvrir « {cible} » : {erreur}")
            note = cible

    from .__main__ import _find_root, _notes_root
    from .storage import LogbookStore

    NotebookApp(lambda: LogbookStore(_find_root(), notes_root=_notes_root()), dossier, note).run()


if __name__ == "__main__":
    sys.exit(main())
