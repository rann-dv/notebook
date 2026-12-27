"""NOTEBOOK (commande nb) : l'éditeur de logbook, seul (25/12/2026, Divin : « c'est devenu un vrai éditeur capable d'être
indépendant ; il est toujours connecté au logbook, mais je peux l'ouvrir, avoir une page d'accueil et commencer une
nouvelle note ou ouvrir depuis un dossier »).

Une app SŒUR, pas une copie : l'éditeur (lecteur.py), l'explorateur et la recherche sont ceux de logbook ; ce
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
from pathlib import Path

from rich.cells import cell_len
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Static

from . import recuperation, tmux
from .fenetres import Noeud
from .explorateur import COURS, Explorateur, Saisie
from .lecteur import LecteurScreen
from .recherche import RechercheScreen, fichiers_md
from .themes import couleur as _t
from .ui import (GLOW_FPS, GLOW_HALF_WIDTH, GLOW_PAUSE, GLOW_SLANT, GLOW_STEP, LogbookApp, ScreenCursor,
                 render_glowing_logo, render_logo)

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
                        ("des cours", "des notes"), ("un cours", "une note"), ("vers ce cours", "vers cette note"), ("ce cours", "cette note"),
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
        self.session: dict | None = None         # à remettre en place une fois l'écran dessiné
        self._photo_ecrite = None

    def on_mount(self) -> None:
        # celui de LecteurScreen est appelé par Textual, lui aussi
        if self.neuve:
            self.call_after_refresh(self._commence)
        if self.session:
            self.call_after_refresh(self._remet)

    # ── la dernière session (27/12, Divin) : notes, fenêtres et lignes, comme « Restore Session » de LazyVim ──
    # Écrite à chaque changement de fenêtre ou de note, pas seulement en quittant : kitty peut se fermer d'un coup.
    def _photo(self) -> dict:
        def prend(element) -> dict:
            if isinstance(element, Noeud):
                return {"sens": element.sens, "poids": list(element.poids), "enfants": [prend(e) for e in element.enfants]}
            ligne = element.ligne_fichier()
            return {"note": str(element.doc.chemin.resolve()), "ligne": ligne or 0}

        # en quittant, les widgets sont déjà détachés de l'écran : l'arbre gardé, lui, dit encore tout
        return {"arbre": prend(self._arbre.racine), "ici": self._arbre.toutes().index(self.lecture),
                "onglets": [str(Path(t).resolve()) for t in self.tampons()]}

    def etat(self) -> None:
        super().etat()
        if self.session is None and self.query("#lecteur-fenetres"):
            forme = (self.lectures().index(self.lecture) if self.lecture in self.lectures() else -1,
                     tuple(str(l.doc.chemin) for l in self.lectures()),
                     tuple((n.sens, tuple(n.poids)) for n in self.fenetres._noeuds()), tuple(map(str, self.tampons())))
            if forme[0] >= 0 and forme != self._photo_ecrite:
                self._photo_ecrite, self._arbre = forme, self.fenetres
                self._garde_session()

    def _garde_session(self) -> None:
        ecrit_etat({**lit_etat(), "session": self._photo()})

    def on_unmount(self) -> None:
        if self.session is None and self._photo_ecrite is not None:
            self._garde_session()                # avec la ligne où l'on était

    def _remet(self) -> None:
        """Refait les découpes, du dehors vers le dedans : chaque fenêtre est d'abord coupée, puis sa part se recoupe."""
        fenetres, places = self.fenetres, []

        def pose(element: dict, lecture) -> None:
            if "note" in element:
                chemin = Path(element["note"])
                if lecture.doc.chemin.resolve() != chemin:
                    self._bascule(chemin, element["ligne"], lecture)
                places.append(lecture)
                return
            ouvertes = [(element["enfants"][0], lecture)]
            for enfant in element["enfants"][1:]:
                nouvelle = lecture._copie()
                if not fenetres.coupe(ouvertes[-1][1], nouvelle, element["sens"]):
                    break                        # terminal plus petit que la dernière fois : ce qui tient
                ouvertes.append((enfant, nouvelle))
            noeud = fenetres._au_dessus(lecture)
            for enfant, fenetre in ouvertes:
                pose(enfant, fenetre)
            if noeud is not None and len(noeud.enfants) == len(element["poids"]):
                noeud.poids = list(element["poids"])

        session = self.session
        pose(session["arbre"], self.lecture)
        fenetres.redispose()
        self.tampons()[:] = list(dict.fromkeys([*(Path(t) for t in session["onglets"]), *self.tampons()]))
        self._va(places[min(session["ici"], len(places) - 1)])
        self.session = None
        self.etat()

    def _arrive(self) -> None:
        super()._arrive()
        self.app.retient(self.chemin)

    def _commence(self) -> None:
        """Une note neuve s'ouvre prête à écrire, sous son titre."""
        lecture = self.lecture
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

    def _explorateur(self):
        # la note peut venir d'ailleurs que du dossier de travail : l'explorateur s'ouvre alors chez elle
        racine = self.racine()
        if racine.resolve() not in self.chemin.resolve().parents:
            racine = self.chemin.parent
        return ExplorateurNotes(racine, self.chemin)

    def _recherche(self, onglet: str):
        return RechercheNotes(self.racine(), onglet)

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

class Menu(Widget):
    """L'accueil de Tsuzuri, relevé le 26/12 sur 150 × 45, 80 × 24 et 60 × 20 (Divin : « à la place du panneau énorme avec
    des énormes encadrés, fais comme ils ont fait ») : le logo, une phrase en muted, puis une liste sans
    cadre de 76 colonnes (56 chez eux ; élargie le 26/12, Divin : « élargis l'espace » entre noms et touches) : l'icône en primary à 2 colonnes, le nom à 5, la touche en muted au bout ; la ligne choisie en
    gras primary sur l'aplat element. Dessous, les dernières notes, puis le compte des notes et le dossier.
    Fenêtre trop basse pour le logo : « N O T E B O O K » sur une ligne, comme eux."""

    LARGE = 76
    # SA COULEUR A LUI (26/12/2026, Divin : « change le rose de l accueil ») : sauge desaturee, meme douceur que le rose de
    # lgb (qui le garde), lueur presque blanche teintee de vert
    LOGO_COULEURS = ((150, 178, 160), (232, 244, 236))   # #96b2a0 / #e8f4ec

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.choix = 0
        self.lueur = -float(GLOW_HALF_WIDTH)
        self._bout = 0.0                        # position où la lueur a quitté le logo
        self._rangs: dict[int, int] = {}        # ligne dessinée → entrée, pour la souris

    # La lueur de l'accueil de lgb, mêmes réglages : un minuteur rapide pendant le passage seulement, rien en pause ni
    # sous un autre écran.
    def on_mount(self) -> None:
        self._images = self.set_interval(1 / GLOW_FPS, self._image, pause=True)
        self._attente = self.set_timer(0.6, self._part)

    def _part(self) -> None:
        self.lueur = -float(GLOW_HALF_WIDTH)
        self._images.resume()

    def _image(self) -> None:
        self.lueur += GLOW_STEP
        if self.lueur > self._bout:
            self._images.pause()
            self._attente = self.set_timer(GLOW_PAUSE, self._part)
        self.refresh()

    def arrete(self) -> None:
        self._images.pause()
        self._attente.stop()

    def reprend(self) -> None:
        self.arrete()
        self._attente = self.set_timer(0.3, self._part)

    def _rangee(self, entree, choisie: bool, large: int) -> Text:
        touche, icone, nom, _action = entree
        note = touche.isdigit()
        place = large - 8
        t = Text("  ")
        t.append(icone, style=_t("$info" if note else "$primary"))
        t.append("  ")
        libelle = Text(nom, style=_t("bold $primary" if choisie else "$text"))
        libelle.truncate(place - 1, overflow="ellipsis")
        libelle.pad_right(place - libelle.cell_len)
        t.append_text(libelle)
        t.append(f" {touche} ", style=_t("$muted"))
        if choisie:
            t.stylize_before(_t("on $element"))
        return t

    def render(self) -> Text:
        accueil = self.screen
        large, haut = self.size
        entrees = accueil.entrees()
        menu = [e for e in entrees if not e[0].isdigit()]
        notes = [e for e in entrees if e[0].isdigit()]
        self.choix = min(self.choix, len(entrees) - 1)
        liste = min(self.LARGE, large)
        corps = len(menu) + (len(notes) + 2 if notes else 0) + 6        # vides, phrase et compte compris
        logo = render_logo(large, "NOTEBOOK").splitlines()
        if len(logo) + corps > haut or max(map(cell_len, logo)) > large - 2:
            logo = [" ".join("NOTEBOOK")]
        larg_logo = max(map(cell_len, logo))
        self._bout = larg_logo + GLOW_HALF_WIDTH + len(logo) * GLOW_SLANT
        lignes = list(render_glowing_logo("\n".join(ligne.ljust(larg_logo) for ligne in logo), self.lueur,
                                          self.LOGO_COULEURS).split("\n"))
        lignes += [Text(""), Text("des notes en simples fichiers Markdown", style=_t("$muted")), Text("")]
        self._rangs = {}
        for n, entree in enumerate(entrees):
            if notes and n == len(menu):
                titre = Text("  \U000f02da  Récentes", style=_t("$muted"))
                titre.pad_right(liste - titre.cell_len)
                lignes += [Text(""), titre]
            self._rangs[len(lignes)] = n
            lignes.append(self._rangee(entree, n == self.choix, liste))
        lignes += [Text(""), Text(accueil.compte(), style=_t("$muted"))]
        marge = max(0, (haut - len(lignes)) // 2)
        self._rangs = {y + marge: n for y, n in self._rangs.items()}
        centrees = [Text.assemble(" " * max(0, (large - ligne.cell_len) // 2), ligne) for ligne in lignes]
        return Text("\n").join([Text("")] * marge + centrees)

    def _sous(self, event) -> int | None:
        large = min(self.LARGE, self.size.width)
        gauche = (self.size.width - large) // 2
        return self._rangs.get(event.y) if gauche <= event.x < gauche + large else None

    def on_mouse_move(self, event) -> None:
        n = self._sous(event)
        if n is not None and n != self.choix:
            self.choix = n
            self.refresh()

    def on_click(self, event) -> None:
        n = self._sous(event)
        if n is not None:
            self.choix = n
            self.refresh()
            self.screen.action_ouvre_choix()


class AccueilNotebook(ScreenCursor, Screen):
    # (touche, icône, nom, action) ; les icônes sont celles de Tsuzuri, plus le dossier et le livre
    MENU = (
        ("n", "\uf15b", "Nouvelle note", "nouvelle"),
        ("f", "\U000f0349", "Chercher une note", "chercher"),
        ("e", "\U000f0645", "Explorateur", "explorer"),
        ("o", "\uf07c", "Ouvrir un dossier", "dossier"),
        ("c", "\uf02d", "Cours du logbook", "cours"),
        ("r", "\U000f099b", "Reprendre la dernière session", "reprendre"),
        ("p", "\U000f03d8", "Thèmes", "themes"),
        ("q", "\U000f0a48", "Quitter", "quit"),
    )
    BINDINGS = [
        # p est déjà à l'app, partout ; ? et Espace ouvrent le menu des touches (which-key), sans ligne ici (27/12, Divin)
        *(Binding(touche, action, nom) for touche, _i, nom, action in MENU if touche != "p"),
        Binding("s", "chercher('contenu')", "Chercher dans toutes les notes"),
        *(Binding(str(n), f"recente({n})", "", show=False) for n in range(1, RECENTES + 1)),
        Binding("k,up", "bouge(-1)", show=False),
        Binding("l,down", "bouge(1)", show=False),
        Binding("m,right,enter", "ouvre_choix", show=False),
    ]
    DEFAULT_CSS = """
    AccueilNotebook { background: $lb-bg; }
    #nb-menu { width: 1fr; height: 1fr; }
    #nb-etat { height: 1; }
    """

    def __init__(self, store) -> None:
        super().__init__()
        self.store = store
        self.recentes: list[Path] = []
        self.nombre: str | None = None

    def compose(self) -> ComposeResult:
        yield Menu(id="nb-menu")
        yield Static("", id="nb-etat", markup=False)

    def on_mount(self) -> None:
        self.rafraichit()
        self.call_after_refresh(self._annonce_copies)

    def _annonce_copies(self) -> None:
        if not self.is_current:
            return                       # une note s'ouvre directement : elle posera la question elle-même
        perdues = [chemin.stem for chemin in recuperation.orphelines() if chemin.exists()]
        if perdues:
            self.app.notify("Modifications retrouvées : " + ", ".join(perdues[:3]) + (" …" if len(perdues) > 3 else "")
                            + ". Ouvre la note pour les reprendre.", timeout=8)

    def on_screen_resume(self) -> None:
        super().on_screen_resume()
        self.rafraichit()
        self.query_one(Menu).reprend()

    def on_screen_suspend(self) -> None:
        self.query_one(Menu).arrete()

    def on_resize(self) -> None:
        self.call_after_refresh(self.recolor)

    def rafraichit(self) -> None:
        """Dernières notes et dossier ont pu changer ; le compte se fait à part, un grand dossier prend du temps."""
        if not self.query("#nb-menu"):
            return
        self.recentes = self.app.recentes()
        self.run_worker(self._compte, thread=True, exclusive=True, group="compte")
        self.recolor()

    def _compte(self) -> None:
        dossier = self.app.dossier
        trouves, coupe = fichiers_md(dossier)
        self.app.call_from_thread(self._pose_compte, dossier, f"{len(trouves)}{'+' if coupe else ''}", len(trouves))

    def _pose_compte(self, dossier: Path, texte: str, nombre: int) -> None:
        if dossier == self.app.dossier:         # on a pu changer de dossier entre-temps
            self.nombre = f"{texte} note{'s' if nombre > 1 else ''}"
            self.recolor()

    def recolor(self) -> None:
        """Redessine ; appelé aussi par l'app à chaque changement de thème."""
        if not self.query("#nb-menu"):
            return
        self.query_one(Menu).refresh()
        barre = self.query_one("#nb-etat", Static)
        gauche = Text.assemble((" notebook  ", _t("$muted")), (" ACCUEIL ", _t("bold $bg on $muted")))
        droite = Text(f"\U000f024b  {self.app.dossier.name or '/'} ", style=_t("$muted"))
        barre.update(Text.assemble(gauche, " " * max(1, self.size.width - gauche.cell_len - droite.cell_len), droite))

    def compte(self) -> str:
        dossier = _tilde(self.app.dossier)
        return f"{self.nombre}  ·  {dossier}" if self.nombre else dossier

    def entrees(self) -> list[tuple[str, str, str, str]]:
        menu = [e for e in self.MENU if e[0] != "r" or self.app.session()]
        return [*menu, *((str(n), COURS, note.stem, "recente") for n, note in enumerate(self.recentes, 1))]

    def action_bouge(self, pas: int) -> None:
        menu = self.query_one(Menu)
        menu.choix = min(max(menu.choix + pas, 0), len(self.entrees()) - 1)
        menu.refresh()

    def action_ouvre_choix(self) -> None:
        touche, _icone, _nom, action = self.entrees()[self.query_one(Menu).choix]
        if touche.isdigit():
            self.action_recente(int(touche))
        else:
            getattr(self, f"action_{action}")()

    def action_themes(self) -> None:
        self.app.action_choose_theme()

    def action_quit(self) -> None:
        self.app.exit()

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
        self.nombre = None
        self.app.change_dossier(dossier)
        self.rafraichit()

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

    def action_reprendre(self) -> None:
        self.app.reprend()

    def action_recente(self, n: int) -> None:
        if n <= len(self.recentes):
            self.app.ouvre(self.recentes[n - 1])


# ══ l'app ═════════════════════════════════════════════════════════════════════════════════════

class NotebookApp(LogbookApp):
    TITLE = "Notebook"
    # l'accueil n'a pas de fenêtres : Alt+J K L M va droit aux panneaux de tmux (l'éditeur a les siennes, et passe avant)
    BINDINGS = [Binding(f"alt+{cote}", f"tmux('{cote}')", show=False) for cote in "jklm"]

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

    def action_tmux(self, cote: str) -> None:
        tmux.passe(cote)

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

    def session(self) -> dict | None:
        """La dernière session, sans les notes disparues depuis ; None s'il n'en reste rien."""
        def garde(element) -> dict | None:
            if "note" in element:
                return {"note": str(element["note"]), "ligne": int(element["ligne"])} if Path(element["note"]).is_file() else None
            paires = [(e, int(p)) for e, p in zip(map(garde, element["enfants"]), element["poids"]) if e and int(p) > 0]
            if len(paires) < 2:
                return paires[0][0] if paires else None
            return {"sens": "v" if element["sens"] == "v" else "s", "enfants": [e for e, _ in paires],
                    "poids": [p for _, p in paires]}

        try:
            session = lit_etat()["session"]
            arbre = garde(session["arbre"])
            onglets = [str(t) for t in session["onglets"] if Path(t).is_file()]
            return {"arbre": arbre, "ici": max(int(session["ici"]), 0), "onglets": onglets} if arbre else None
        except (KeyError, TypeError, ValueError, AttributeError):
            return None                      # jamais écrite, ou écrite par une autre version

    def reprend(self) -> None:
        session = self.session()
        if session is None:
            self.notify("Pas de session à reprendre.", timeout=2)
            return
        premiere = session["arbre"]
        while "note" not in premiere:
            premiere = premiere["enfants"][0]
        ecran = self.lecteur(Path(premiere["note"]), premiere["ligne"])
        ecran.session = session
        self.push_screen(ecran)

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
    tmux.annonce()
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
