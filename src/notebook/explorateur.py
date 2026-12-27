"""L'explorateur des cours en panneau flottant (20/12, Divin : « au lieu d'un truc latéral, un explorateur en
panneau flottant comme la recherche ; essaie d'innover »). Il remplace la barre latérale façon Aether.

Même famille que le panneau Recherche (sans cadre, sur le fond de la page, la page voilée, mêmes marges : une ligne
vide, le titre en gras primary et « esc », deux lignes vides…), mais en COLONNES, comme la vue en colonnes du Finder :
  dossier parent │ dossier ouvert │ aperçu
L'aperçu montre ce qu'on trouverait en entrant : le contenu d'un dossier, ou le PLAN d'un cours (ses titres), pour
choisir un cours à son sommaire sans l'ouvrir. En haut, le chemin en fil d'Ariane à la place des onglets.

Touches (JKLM de Divin) : K / L monter / descendre ; J remonte au dossier parent ; M ou Entrée entre dans le dossier ou
ouvre le cours ; / filtre la colonne (Entrée garde le filtre, Échap l'efface) ; n nouveau cours, N nouveau dossier,
r renommer, d supprimer (à la corbeille, jamais effacé : SEC_BRAIN est un dossier Syncthing sans historique) ; g / G
premier / dernier ; Échap ou Alt+M ferme.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Static

from .themes import couleur as _t

DOSSIER, DOSSIER_OUVERT, COURS = "\uf07b", "\uf07c", "\uf48a"


class Saisie(ModalScreen[str | None]):
    """Petit panneau façon Aether (comme « Rename Note » / « New Folder ») : titre en gras primary, consigne, la saisie,
    les touches en italique muted. Rend le texte, ou None (Échap). Sans texte à saisir : une simple confirmation, qui
    rend "" (o / Entrée) ou None."""

    BINDINGS = [Binding("escape", "annule", "Annuler", show=False)]

    def __init__(self, titre: str, consigne: str, texte: str = "", confirmation: bool = False,
                 libre: bool = False) -> None:
        super().__init__()
        self.libre = libre          # texte libre (tâche, lien) : / et \\ permis, interdits dans un nom de fichier
        self.titre, self.consigne, self.texte, self.confirmation = titre, consigne, texte, confirmation

    def compose(self) -> ComposeResult:
        yield Static("", id="saisie-panneau")

    def on_mount(self) -> None:
        from textual.color import Color

        from .themes import current

        # posés en ligne : le CSS de l'app gagne sur celui d'un écran
        self.styles.background = Color.parse(current().roles()["veil"]).with_alpha(0.6)
        self.styles.align = ("center", "middle")
        panneau = self.query_one("#saisie-panneau")
        panneau.styles.width, panneau.styles.height = 50, 10
        panneau.styles.background = current().bg
        self._dessine()

    def _dessine(self) -> None:
        # Relevé sur Aether (New Note, Rename Note, Confirm Delete) le 26/12, Divin : « y a pas autant de marge dans
        # Aether » : 10 lignes, une vide entre chacune, deux sous les touches, tout centré sauf le titre.
        def centre(*morceaux) -> Text:
            t = Text.assemble(*morceaux)
            return Text.assemble(" " * ((50 - t.cell_len + 1) // 2), t)

        if self.confirmation:
            detail = self.texte if len(self.texte) <= 44 else self.texte[:43] + "…"
            consigne, champ = centre((self.consigne, _t("bold $error"))), centre((detail, _t("$text")))
            touches = "o: Confirmer  |  Échap: Annuler"
        else:
            # plus long que le panneau : on en voit la fin, là où l'on tape
            visible = self.texte if len(self.texte) <= 42 else "…" + self.texte[-41:]
            consigne = centre((self.consigne, _t("$text")))
            champ = centre(("> ", _t("$warning")), (visible + "█", _t("$text")))
            touches = "Entrée: Valider  |  Échap: Annuler"
        lignes = [Text(""), Text.assemble("  ", (self.titre, _t("bold $primary"))), Text(""), consigne, Text(""), champ,
                  Text(""), centre((touches, _t("italic $muted")))]
        self.query_one("#saisie-panneau", Static).update(Text("\n").join(lignes))

    def on_key(self, event) -> None:
        touche = event.key
        car = event.character if event.is_printable and event.character and "+" not in event.key else None
        if touche == "escape":
            return
        event.stop()
        event.prevent_default()
        if self.confirmation:
            if car in ("o", "y") or touche == "enter":
                self.dismiss("")
            return
        if touche == "enter":
            self.dismiss(self.texte.strip() or None)
        elif touche == "backspace":
            self.texte = self.texte[:-1]
        elif car is not None and (self.libre or car not in "/\\"):
            self.texte += car
        self._dessine()

    def on_paste(self, event) -> None:
        # un lien se colle plus souvent qu'il ne se tape
        event.stop()
        colle = " ".join(event.text.split())
        self.texte += colle if self.libre else colle.replace("/", "").replace("\\", "")
        self._dessine()

    def action_annule(self) -> None:
        self.dismiss(None)


class Explorateur(ModalScreen[Path | None]):
    """Rend le cours à ouvrir, ou None."""

    BINDINGS = [Binding("escape", "ferme", "Fermer", show=False), Binding("alt+m", "ferme", "Fermer", show=False)]

    TITRE = "Explorateur"
    TOUCHES = "  n cours · N dossier · r renommer · d supprimer"
    MOTS = {"aucun": "aucun cours", "ouvert": "le cours ouvert", "nouveau": "Nouveau cours", "nom": "Nom du cours :",
            "renommer": "Renommer le cours",
            "occupe": "C'est le cours ouvert : ouvre-en un autre avant de le supprimer."}

    def _apercu_dossier(self, dossier: Path) -> list[Path]:
        return self._enfants(dossier)

    def __init__(self, racine: Path, actuel: Path | None = None) -> None:
        super().__init__()
        self.racine = Path(racine)
        self.actuel = Path(actuel) if actuel else None
        self.dossier = self.actuel.parent if self.actuel and self.racine.resolve() in self.actuel.resolve().parents \
            else self.racine
        self.choix: dict[Path, int] = {}         # la ligne choisie dans chaque dossier visité : on la retrouve en revenant
        self.filtre, self.saisie = "", False
        self.haut = 0
        self.decoupe: str | None = None          # Ctrl+V / Ctrl+S : ouvrir dans une nouvelle fenêtre (27/12)
        if self.actuel:
            self.choix[self.dossier] = next((n for n, p in enumerate(self._enfants(self.dossier)) if p == self.actuel), 0)

    def compose(self) -> ComposeResult:
        yield Static("", id="explorateur-panneau")

    def on_mount(self) -> None:
        from textual.color import Color

        from .themes import current

        # posés en ligne : le CSS de l'app gagne sur celui d'un écran
        self.styles.background = Color.parse(current().roles()["veil"]).with_alpha(0.6)
        self.styles.align = ("center", "middle")
        self.query_one("#explorateur-panneau").styles.background = current().bg
        self._dessine()

    def on_resize(self, _event) -> None:
        self._dessine()

    # ── l'arbre ───────────────────────────────────────────────────────────────────────────────
    def _enfants(self, dossier: Path, filtre: str = "") -> list[Path]:
        try:
            enfants = [p for p in dossier.iterdir() if not p.name.startswith(".") and (p.is_dir() or p.suffix == ".md")]
        except OSError:
            return []
        if filtre:
            enfants = [p for p in enfants if filtre.lower() in self._nom(p).lower()]
        # dossiers d'abord, puis les cours, chacun de A à Z
        return sorted(enfants, key=lambda p: (not p.is_dir(), p.name.lower()))

    def _nom(self, p: Path) -> str:
        return p.name if p.is_dir() else p.stem

    def _liste(self) -> list[Path]:
        return self._enfants(self.dossier, self.filtre)

    def _choisi(self) -> Path | None:
        liste = self._liste()
        if not liste:
            return None
        n = min(max(self.choix.get(self.dossier, 0), 0), len(liste) - 1)
        self.choix[self.dossier] = n
        return liste[n]

    def _plan(self, cours: Path) -> list[tuple[int, str]]:
        """Les titres du cours (niveau, texte), hors blocs de code."""
        titres, code = [], False
        try:
            lignes = cours.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        for ligne in lignes:
            if ligne.lstrip().startswith("```"):
                code = not code
            elif not code:
                m = re.match(r"(#{1,4})\s+(.*)", ligne)
                if m:
                    titres.append((len(m.group(1)), m.group(2).strip()))
        return titres

    # ── dessin ────────────────────────────────────────────────────────────────────────────────
    def _taille(self) -> tuple[int, int]:
        # la taille du panneau Recherche (onglet Contenu), 110 × 25 sur 150 × 45 ; le trop d'espace venait du haut (deux
        # lignes vides sous le titre), pas de la hauteur (Divin 20/12)
        largeur, hauteur = self.size
        # agrandi (Divin 20/12) : 130 × 33 sur 150 × 45, contour compris
        return max(70, min(largeur - 6, round(largeur * 130 / 150))), max(14, min(hauteur - 4, round(hauteur * 33 / 45)))

    def _entree(self, p: Path, largeur: int, choisi: bool, actif: bool, filtre: str = "") -> Text:
        """Une ligne de colonne : icône, nom (la partie filtrée en gras warning), › pour un dossier. Choisie dans la
        colonne active : gras primary sur l'aplat selection ; dans la colonne du parent : aplat element, sans gras."""
        dossier = p.is_dir()
        ouvert_ici = self.actuel is not None and (p == self.actuel or (dossier and p in self.actuel.parents))
        t = Text(" ")
        icone = (DOSSIER_OUVERT if choisi else DOSSIER) if dossier else COURS
        t.append(icone + " ", style=_t("$primary" if choisi and actif else "$muted"))
        nom = Text(self._nom(p), style=_t("bold $primary" if choisi and actif else ("$accent" if ouvert_ici else "$text")))
        if filtre:
            k = self._nom(p).lower().find(filtre.lower())
            if k >= 0:
                nom.stylize(_t("bold $warning"), k, k + len(filtre))
        t.append_text(nom)
        fin = " ›" if dossier else ""
        if len(t.plain) + len(fin) + 1 > largeur:
            t.truncate(largeur - len(fin) - 2)
            t.append("…")
        t.truncate(largeur - len(fin) - 1, pad=True)
        t.append(fin + " ", style=_t("$muted"))
        if choisi:
            t.stylize(_t("on $selection" if actif else "on $element"))
        return t

    def _dessine(self) -> None:
        from textual.color import Color

        from .themes import current

        if not self.is_mounted:
            return
        largeur, hauteur = self._taille()
        panneau = self.query_one("#explorateur-panneau", Static)
        # un contour arrondi dans la couleur des bordures du thème (Divin 20/12) ; deux colonnes et deux lignes de
        # plus pour lui, le dessin garde sa largeur
        panneau.styles.width, panneau.styles.height = largeur + 2, hauteur + 2
        panneau.styles.border = ("round", Color.parse(current().roles()["border"]))
        fond, muted = _t("on $bg"), _t("$muted on $bg")

        def ligne(*morceaux) -> Text:
            t = Text.assemble(*morceaux)
            t.truncate(largeur, pad=True)
            t.stylize_before(fond)
            return t

        lignes = [ligne(), ligne(("  ", fond), (self.TITRE, _t("bold $primary on $bg")),
                                 (" " * max(1, largeur - len(self.TITRE) - 2 - 5), fond), ("esc", muted)), ligne()]
        # une seule ligne vide sous le titre (deux laissaient un trou, Divin 20/12)
        # le fil d'Ariane, à la place des onglets de la recherche
        parties = [self.racine.name] + list(self.dossier.relative_to(self.racine).parts)
        ariane = Text("   ")
        for k, partie in enumerate(parties):
            if k:
                ariane.append(" › ", style=_t("$muted"))
            ariane.append(partie, style=_t("bold $primary" if k == len(parties) - 1 else "$muted"))
        lignes += [ligne(ariane), ligne()]
        if self.saisie or self.filtre:
            lignes.append(ligne(("   ", fond), ("/", muted), (self.filtre, _t("$text on $bg")),
                                ("█" if self.saisie else "", _t("$primary on $bg"))))
        else:
            lignes.append(ligne(("   / pour filtrer", muted)))
        lignes.append(ligne(("  ", fond), ("─" * (largeur - 4), muted)))

        zone = hauteur - len(lignes) - 2
        interieur = largeur - 4
        # 32 / 34 / reste : à 24 % le parent coupait tous les noms de modules (« 02 Linux et ligne … »)
        g = interieur * 32 // 100                  # le parent
        c = interieur * 34 // 100                  # le dossier ouvert
        a = interieur - g - c - 2                  # l'aperçu
        liste = self._liste()
        n = self.choix.get(self.dossier, 0)
        if n < self.haut:
            self.haut = n
        elif n >= self.haut + zone:
            self.haut = n - zone + 1

        # colonne du parent (vide à la racine), centrée sur le dossier ouvert
        parent = []
        if self.dossier != self.racine:
            freres = self._enfants(self.dossier.parent)
            ici = next((k for k, p in enumerate(freres) if p == self.dossier), 0)
            debut = max(0, min(ici - zone // 2, len(freres) - zone))
            parent = [self._entree(p, g, p == self.dossier, False) for p in freres[debut:debut + zone]]

        centre = [self._entree(p, c, k == n, True, self.filtre) for k, p in enumerate(liste)][self.haut:self.haut + zone]
        if not liste:
            centre = [Text("  " + self.MOTS["aucun"] if not self.filtre else "  aucun résultat", style=_t("italic $muted"))]

        apercu: list[Text] = []
        choisi = self._choisi()
        if choisi is not None and choisi.is_dir():
            enfants = self._apercu_dossier(choisi)
            apercu = [self._entree(p, a, False, False) for p in enfants[:zone]] or [
                Text("  dossier vide", style=_t("italic $muted"))]
        elif choisi is not None:
            apercu = [Text.assemble(" ", (choisi.stem, _t("bold $primary")))]
            if self.actuel is not None and choisi == self.actuel:
                apercu.append(Text(" " + self.MOTS["ouvert"], style=_t("italic $accent")))
            apercu.append(Text(""))
            couleurs = {1: "$primary", 2: "$accent", 3: "$info", 4: "$muted"}
            for niveau, titre in self._plan(choisi):
                if len(apercu) >= zone:
                    break
                t = Text(" " + "  " * (niveau - 1))
                t.append("▸ " if niveau > 1 else "▾ ", style=_t("$muted"))
                t.append(titre, style=_t(couleurs[niveau] + (" bold" if niveau == 1 else "")))
                apercu.append(t)
            if len(apercu) <= 2:
                apercu.append(Text(" aucun titre", style=_t("italic $muted")))
        for k in range(zone):
            colonnes = []
            for morceaux, w in ((parent, g), (centre, c), (apercu, a)):
                t = morceaux[k].copy() if k < len(morceaux) else Text("")
                if len(t.plain) > w:
                    t.truncate(w - 1)
                    t.append("…", style=_t("$muted"))
                t.truncate(w, pad=True)
                colonnes.append(t)
            lignes.append(ligne(("  ", fond), colonnes[0], ("│", muted), colonnes[1], ("│", muted), colonnes[2]))
        touches = self.TOUCHES
        compte = f"{n + 1}/{len(liste)}" if liste else "0/0"
        lignes.append(ligne((touches[:largeur - len(compte) - 4], _t("italic $muted on $bg")),
                            (" " * max(1, largeur - len(touches) - len(compte) - 2), fond), (compte, muted)))
        lignes.append(ligne())
        panneau.update(Text("\n").join(lignes))

    # ── fonctions d'Aether : n N r d ──────────────────────────────────────────────────────────
    def _tampons(self) -> list[Path]:
        return getattr(self.app, "_tampons", [])

    def _editeurs(self) -> list:
        return [e for e in self.app.screen_stack if hasattr(e, "suit_renommage")]

    def _nouveau(self, est_dossier: bool) -> None:
        cible = self.dossier

        def cree(nom: str | None) -> None:
            if not nom:
                return
            nouveau = cible / (nom if est_dossier else (nom if nom.endswith(".md") else nom + ".md"))
            if nouveau.exists():
                self.app.notify(f"« {nouveau.name} » existe déjà.", severity="warning", timeout=3)
                return
            try:
                if est_dossier:
                    nouveau.mkdir()
                else:
                    nouveau.write_text(f"# {Path(nom).stem}\n", encoding="utf-8")
            except OSError as erreur:
                self.app.notify(f"Création impossible : {erreur}", severity="error", timeout=5)
                return
            if est_dossier:
                self.choix[cible] = next((k for k, p in enumerate(self._liste()) if p == nouveau), 0)
                self._dessine()
            else:
                self.dismiss(nouveau)          # un nouveau cours s'ouvre tout de suite, comme dans Aether

        titre, consigne = ("Nouveau dossier", "Nom du dossier :") if est_dossier else (self.MOTS["nouveau"], self.MOTS["nom"])
        self.app.push_screen(Saisie(titre, consigne), cree)

    def _renomme(self, chemin: Path) -> None:
        dossier = chemin.is_dir()

        def renomme(nom: str | None) -> None:
            if not nom or nom == self._nom(chemin):
                return
            nouveau = chemin.with_name(nom if dossier or nom.endswith(".md") else nom + ".md")
            if nouveau.exists():
                self.app.notify(f"« {nouveau.name} » existe déjà.", severity="warning", timeout=3)
                return
            from . import liens

            coffre = liens.coffre(chemin, self.racine)
            avant = liens.vers(chemin, coffre)        # qui pointait ici, tant que l'ancien nom existe
            try:
                chemin.rename(nouveau)
            except OSError as erreur:
                self.app.notify(f"Renommage impossible : {erreur}", severity="error", timeout=5)
                return
            # les documents et les onglets ouverts suivent le nouveau nom
            for ecran in self._editeurs():
                ecran.suit_renommage(chemin, nouveau)
            tampons = self._tampons()
            for k, t in enumerate(tampons):
                if t == chemin or chemin in t.parents:
                    tampons[k] = nouveau / t.relative_to(chemin) if dossier else nouveau
            if self.actuel and (self.actuel == chemin or chemin in self.actuel.parents):
                # le cours ouvert a changé de nom ou de dossier : on le rouvre à sa nouvelle place
                self.dismiss(nouveau / self.actuel.relative_to(chemin) if dossier else nouveau)
            else:
                self._dessine()
            corrections = liens.a_corriger(avant, chemin, nouveau, coffre)
            if corrections:
                app = self.app
                app.call_later(self._demande_liens, app, corrections)

        titre = "Renommer le dossier" if dossier else self.MOTS["renommer"]
        self.app.push_screen(Saisie(titre, "Nouveau nom :", self._nom(chemin)), renomme)

    @staticmethod
    def _demande_liens(app, corrections: dict) -> None:
        """Renommer casserait les liens vers l'ancien nom (27/12, Divin). On demande : ça écrit dans d'autres notes, et
        SEC_BRAIN n'a pas d'historique."""
        from . import liens
        from .lecteur import PanneauQuestion

        textes, total = {}, 0
        for note, table in corrections.items():
            try:
                texte = note.read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            nouveau, compte = liens.corrige(texte, table)
            if compte:
                textes[note], total = (texte, nouveau), total + compte
        if not total:
            return
        s, x = "s" if total > 1 else "", "s" if len(textes) > 1 else ""

        class Question(PanneauQuestion):
            TITRE = "Liens à mettre à jour"
            ALERTE = f"{total} lien{s} vers l'ancien nom, dans {len(textes)} note{x}."
            QUESTION = "Les corriger ?"
            TOUCHES = "o: Corriger  |  n: Laisser  |  Échap: Laisser"

        def choisi(choix: str | None) -> None:
            if choix != "enregistre":
                return
            rates = []
            for note, (texte, nouveau) in textes.items():
                try:
                    fait = liens.ecrit(note, texte, nouveau)
                except OSError:
                    fait = False
                if not fait:
                    rates.append(note.stem)
                    continue
                for ecran in app.screen_stack:
                    if hasattr(ecran, "suit_renommage"):
                        ecran.liens_corriges(note, corrections[note], texte, nouveau)
            if rates:
                app.notify("Pas corrigé (note changée ou protégée) : " + ", ".join(rates[:3]), severity="warning", timeout=6)
            else:
                app.notify(f"{total} lien{s} corrigé{s}.", timeout=3)

        app.push_screen(Question(), choisi)

    def _supprime(self, chemin: Path) -> None:
        ouverts = [d.chemin for e in self._editeurs() for d in e.documents()] + ([self.actuel] if self.actuel else [])
        if any(o == chemin or chemin in o.parents for o in ouverts):
            self.app.notify(self.MOTS["occupe"], severity="warning",
                            timeout=4)
            return

        def supprime(reponse: str | None) -> None:
            if reponse is None:
                return
            # à la corbeille (gio trash), jamais effacé : on peut toujours le récupérer
            resultat = subprocess.run(["gio", "trash", str(chemin)], capture_output=True, text=True)
            if resultat.returncode != 0:
                self.app.notify(f"Suppression impossible : {resultat.stderr.strip()}", severity="error", timeout=5)
                return
            tampons = self._tampons()
            tampons[:] = [t for t in tampons if not (t == chemin or chemin in t.parents)]
            self.app.notify(f"« {self._nom(chemin)} » mis à la corbeille.", timeout=3)
            self._dessine()

        self.app.push_screen(Saisie("Supprimer", "Mettre à la corbeille ?", self._nom(chemin), confirmation=True),
                             supprime)

    # ── touches ───────────────────────────────────────────────────────────────────────────────
    def on_key(self, event) -> None:
        touche = event.key
        car = event.character if event.is_printable and event.character and "+" not in event.key else None
        if self.saisie:
            if touche == "escape":
                self.saisie, self.filtre = False, ""
            elif touche == "enter":
                self.saisie = False
            elif touche == "backspace":
                self.filtre = self.filtre[:-1]
            elif car is not None:
                self.filtre += car
            else:
                return
            self.choix[self.dossier] = 0
        else:
            liste = self._liste()
            choisi = self._choisi()
            n = self.choix.get(self.dossier, 0)
            if car == "k" or touche == "up":
                self.choix[self.dossier] = max(n - 1, 0)
            elif car == "l" or touche == "down":
                self.choix[self.dossier] = min(n + 1, max(len(liste) - 1, 0))
            elif car == "j" or touche in ("left", "backspace"):
                if self.dossier != self.racine:
                    quitte, self.dossier, self.filtre = self.dossier, self.dossier.parent, ""
                    self.choix[self.dossier] = next((k for k, p in enumerate(self._liste()) if p == quitte), 0)
                    self.haut = 0
            elif car == "m" or touche in ("right", "enter"):
                if choisi is None:
                    pass
                elif choisi.is_dir():
                    self.dossier, self.filtre, self.haut = choisi, "", 0
                else:
                    event.stop()
                    event.prevent_default()        # arrêtée AVANT de fermer : l'Entrée filait au lecteur
                    self.dismiss(choisi)
                    return
            elif touche in ("ctrl+v", "ctrl+s") and choisi is not None and not choisi.is_dir():
                # à droite / en dessous, comme les panneaux de LazyVim
                event.stop()
                event.prevent_default()
                self.decoupe = "v" if touche == "ctrl+v" else "s"
                self.dismiss(choisi)
                return
            elif car == "/":
                self.saisie = True
            elif touche == "escape" and self.filtre:
                self.filtre = ""
            elif car in ("n", "N"):
                self._nouveau(car == "N")
            elif car == "r" and choisi is not None:
                self._renomme(choisi)
            elif car == "d" and choisi is not None:
                self._supprime(choisi)
            elif car == "g":
                self.choix[self.dossier] = 0
            elif car == "G":
                self.choix[self.dossier] = max(len(liste) - 1, 0)
            else:
                return
        event.stop()
        event.prevent_default()
        self._dessine()

    def action_ferme(self) -> None:
        if self.saisie or self.filtre:
            self.saisie, self.filtre = False, ""
            self._dessine()
            return
        self.dismiss(None)
