"""La barre latérale des cours, comme l'onglet EXPLORER d'Aether (20/12, Divin : « ça doit ressembler à Aether, avec
les mêmes fonctions », sauf la case de recherche, reprise de l'explorateur de NeoVim).

Relevé sur Aether en marche, rapporté aux rôles du thème :
- même fond que la page, aucune séparation avec le contenu (un premier jet copiait la barre de NeoVim, fond panel et
  séparateur │ : refusé) ;
- en-tête « > COURS ----[ n · A→Z ] » en texte, COURS en gras ;
- l'arbre : dossier « ▾ / ▸ » muted + icône + nom en texte (racine : icône ouverte en primary), cours « icône muted +
  nom sans .md » ; la ligne choisie en gras sur l'aplat selection, icône primary, nom warning.
La case de recherche est celle de NeoVim (Snacks) : cadre arrondi accent titré « Explorer », invite  info, compteur
« affichés/total » à droite.

Touches (Aether + JKLM de Divin) : K haut, L bas, J ferme le dossier (ou remonte au parent), M / Entrée ouvre le cours
ou le dossier ; / filtre (Entrée revient à la liste, Échap efface) ; n nouveau cours, N nouveau dossier, r renommer,
d supprimer (à la corbeille, jamais effacé : SEC_BRAIN est un dossier Syncthing sans historique). Alt+M rend la main au
cours, Alt+J la reprend.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.message import Message
from textual.screen import ModalScreen
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Static

from .themes import couleur as _t

LARGEUR = 38                      # largeur de départ (celle d'Aether) ; Ctrl+← / Ctrl+→ la changent, retenue
LARGEUR_MIN, LARGEUR_MAX = 24, 90


def _etat_path() -> Path:
    from .themes import _panels_path

    return _panels_path().with_name("explorateur")


def etat() -> dict:
    """Barre ouverte ou non, et sa largeur : ~/.config/logbook/explorateur (« ouverte=1 », « largeur=38 »). À part du
    fichier panneaux, qui ne retient que les cadres masqués : une barre OUVERTE n'y laissait aucune trace."""
    valeurs = {"ouverte": False, "largeur": LARGEUR}
    try:
        for ligne in _etat_path().read_text(encoding="utf-8").splitlines():
            cle, _, valeur = ligne.partition("=")
            if cle == "ouverte":
                valeurs["ouverte"] = valeur.strip() == "1"
            elif cle == "largeur" and valeur.strip().isdigit():
                valeurs["largeur"] = min(max(int(valeur), LARGEUR_MIN), LARGEUR_MAX)
    except OSError:
        pass
    return valeurs


def enregistre_etat(ouverte: bool, largeur: int) -> None:
    try:
        _etat_path().parent.mkdir(parents=True, exist_ok=True)
        _etat_path().write_text(f"ouverte={int(ouverte)}\nlargeur={largeur}\n", encoding="utf-8")
    except OSError:
        pass
DOSSIER, DOSSIER_OUVERT, COURS, INVITE = "\uf07b", "\uf07c", "\uf48a", "\uf105"


class Saisie(ModalScreen[str | None]):
    """Petit panneau façon Aether (comme « Rename Note » / « New Folder ») : titre en gras primary, consigne, la saisie,
    les touches en italique muted. Rend le texte, ou None (Échap). Sans texte à saisir : une simple confirmation, qui
    rend "" (o / Entrée) ou None."""

    BINDINGS = [Binding("escape", "annule", "Annuler", show=False)]

    def __init__(self, titre: str, consigne: str, texte: str = "", confirmation: bool = False) -> None:
        super().__init__()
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
        panneau.styles.width, panneau.styles.height = 50, 11
        panneau.styles.background = current().bg
        self._dessine()

    def _dessine(self) -> None:
        def centre(texte: str, style: str) -> Text:
            return Text(texte.center(50).rstrip(), style=_t(style))

        if self.confirmation:
            milieu = [centre(self.consigne, "bold $warning"), Text("")]
            touches = "o: Confirmer  |  Échap: Annuler"
        else:
            champ = Text("   " + self.texte, style=_t("$text"))
            champ.append("█", style=_t("$primary"))
            milieu = [Text("   " + self.consigne, style=_t("$text")), champ]
            touches = "Entrée: Valider  |  Échap: Annuler"
        lignes = [Text(""), Text("  " + self.titre, style=_t("bold $primary")), Text(""), Text(""), *milieu,
                  Text(""), centre(touches, "italic $muted")]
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
        elif car is not None and car not in "/\\":
            self.texte += car
        self._dessine()

    def action_annule(self) -> None:
        self.dismiss(None)


class Explorateur(Widget, can_focus=True):
    class Ouvre(Message):
        """Un cours choisi dans l'arbre."""

        def __init__(self, chemin: Path) -> None:
            super().__init__()
            self.chemin = chemin

    def __init__(self, racine: Path, actuel: Path | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.racine = Path(racine)
        self.actuel = Path(actuel).resolve() if actuel else None
        self.ouverts: set[Path] = {self.racine}
        self.filtre = ""
        self.saisie = False
        self.choix = 0
        self.haut = 0
        self.largeur = etat()["largeur"]
        self.styles.width = self.largeur
        self.styles.height = "1fr"
        if self.actuel is not None:
            # comme Aether et NeoVim : l'arbre s'ouvre jusqu'au cours ouvert, posé dessus
            for parent in self.actuel.parents:
                if parent == self.racine.resolve() or self.racine.resolve() in parent.parents:
                    self.ouverts.add(parent)
            self.choix = next((n for n, r in enumerate(self._rangs()) if r[0].resolve() == self.actuel), 0)

    # ── l'arbre ───────────────────────────────────────────────────────────────────────────────
    def _enfants(self, dossier: Path) -> list[Path]:
        try:
            enfants = [p for p in dossier.iterdir() if not p.name.startswith(".")
                       and (p.is_dir() or p.suffix == ".md")]
        except OSError:
            return []
        # dossiers d'abord, puis les cours, chacun de A à Z (« A→Z » d'Aether)
        return sorted(enfants, key=lambda p: (not p.is_dir(), p.name.lower()))

    def _nom(self, p: Path) -> str:
        return p.name if p.is_dir() else p.stem

    def _trouve(self, p: Path) -> tuple[int, int] | None:
        k = self._nom(p).lower().find(self.filtre.lower())
        return (k, k + len(self.filtre)) if k >= 0 else None

    def _contient(self, dossier: Path) -> bool:
        """Un dossier reste visible sous un filtre s'il mène à un résultat."""
        return any(self._trouve(p) or (p.is_dir() and self._contient(p)) for p in self._enfants(dossier))

    def _ouvert(self, p: Path) -> bool:
        return p.resolve() in {o.resolve() for o in self.ouverts}

    def _rangs(self) -> list[tuple[Path, bool, int, tuple[int, int] | None]]:
        """(chemin, dossier ?, profondeur, partie trouvée) de chaque ligne visible, la racine d'abord."""
        rangs = [(self.racine, True, 0, None)]

        def parcours(dossier: Path, profondeur: int) -> None:
            enfants = self._enfants(dossier)
            if self.filtre:
                enfants = [p for p in enfants if self._trouve(p) or (p.is_dir() and self._contient(p))]
            for p in enfants:
                rangs.append((p, p.is_dir(), profondeur, self._trouve(p) if self.filtre else None))
                if p.is_dir() and (self.filtre or self._ouvert(p)):
                    parcours(p, profondeur + 1)

        parcours(self.racine, 1)
        return rangs

    def _total(self) -> int:
        racine = self.racine
        return 1 + sum(1 for p in racine.rglob("*") if not any(x.startswith(".") for x in p.relative_to(racine).parts)
                       and (p.is_dir() or p.suffix == ".md"))

    # ── dessin ────────────────────────────────────────────────────────────────────────────────
    def render_line(self, y: int) -> Strip:
        fond = _t("on $bg")
        if y == 0 or not hasattr(self, "_cache"):
            self._cache = self._rangs()
            if self.filtre and not hasattr(self, "_total_cache"):
                self._total_cache = self._total()
        rangs = self._cache
        bord = _t("$accent")
        cadre = self.largeur - 2           # la case de recherche, une colonne d'air de chaque côté
        if y == 0:
            titre = " Explorer "
            gauche = (cadre - 2 - len(titre)) // 2
            ligne = Text(" ╭" + "─" * gauche + titre + "─" * (cadre - 2 - gauche - len(titre)) + "╮", style=bord)
        elif y == 1:
            compte = f"{len(rangs)}/{self._total_cache if self.filtre else len(rangs)}"
            ligne = Text.assemble(" ", ("│", bord), (INVITE + " ", _t("$info")), (self.filtre, _t("$text")),
                                  ("█" if self.saisie else "", _t("$primary")))
            ligne.truncate(cadre - 1 - len(compte), pad=True)     # même largeur que ╭─╮ et ╰─╯
            ligne.append(compte + " ", style=_t("$border-subtle"))
            ligne.append("│", style=bord)
        elif y == 2:
            ligne = Text(" ╰" + "─" * (cadre - 2) + "╯", style=bord)
        elif y == 4:
            # « > NOTES -----[ 2 · A→Z ] » d'Aether
            nombre = sum(1 for r in rangs if not r[1])
            fin = f"[ {nombre} · A→Z ]"
            ligne = Text.assemble(("  > ", _t("$text")), ("COURS", _t("bold $text")), " ")
            ligne.append("-" * max(1, self.largeur - len(ligne.plain) - len(fin) - 1) + fin, style=_t("$text"))
        elif y < 6:
            ligne = Text("")
        else:
            n = self.haut + y - 6
            ligne = Text("")
            if n < len(rangs):
                chemin, dossier, profondeur, trouve = rangs[n]
                choisi = n == self.choix
                ligne.append(" " + "  " * profondeur)
                nom = Text(self._nom(chemin), style=_t("$warning" if choisi else "$text"))
                if trouve:
                    nom.stylize(_t("$info"), *trouve)
                if dossier:
                    ouvert = n == 0 or self.filtre or self._ouvert(chemin)
                    ligne.append("▾ " if ouvert else "▸ ", style=_t("$muted"))
                    racine_ou_choisi = n == 0 or choisi
                    ligne.append((DOSSIER_OUVERT if ouvert else DOSSIER) + " ",
                                 style=_t("$primary" if racine_ou_choisi else "$muted"))
                else:
                    ligne.append("  ")
                    ligne.append(COURS + " ", style=_t("$primary" if choisi else "$muted"))
                ligne.append_text(nom)
                if choisi:
                    ligne.truncate(self.largeur, pad=True)
                    ligne.stylize(_t("bold on $selection"))
        ligne.truncate(self.largeur, pad=True)
        ligne.stylize_before(fond)
        return Strip(list(ligne.render(self.app.console)), self.largeur).apply_style(Style.parse(fond))

    def _rafraichit(self) -> None:
        for cache in ("_cache",) + (("_total_cache",) if not self.filtre else ()):
            if hasattr(self, cache):
                delattr(self, cache)
        rangs = self._rangs()
        self.choix = min(max(self.choix, 0), len(rangs) - 1)
        zone = max(1, self.size.height - 6)
        if self.choix < self.haut:
            self.haut = self.choix
        elif self.choix >= self.haut + zone:
            self.haut = self.choix - zone + 1
        self.refresh()

    # ── fonctions d'Aether : n N r d ──────────────────────────────────────────────────────────
    def _dossier_cible(self, chemin: Path, dossier: bool) -> Path:
        return chemin if dossier else chemin.parent

    def _nouveau(self, chemin: Path, dossier: bool, est_dossier: bool) -> None:
        cible = self._dossier_cible(chemin, dossier)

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
            self.ouverts.add(cible)
            self._rafraichit()
            self.choix = next((n for n, r in enumerate(self._rangs()) if r[0] == nouveau), self.choix)
            self._rafraichit()
            if not est_dossier:
                self.post_message(self.Ouvre(nouveau))

        titre, consigne = ("Nouveau dossier", "Nom du dossier :") if est_dossier else ("Nouveau cours", "Nom du cours :")
        self.app.push_screen(Saisie(titre, consigne), cree)

    def _renomme(self, chemin: Path, dossier: bool) -> None:
        if chemin == self.racine:
            return

        def renomme(nom: str | None) -> None:
            if not nom or nom == self._nom(chemin):
                return
            nouveau = chemin.with_name(nom if dossier or nom.endswith(".md") else nom + ".md")
            if nouveau.exists():
                self.app.notify(f"« {nouveau.name} » existe déjà.", severity="warning", timeout=3)
                return
            try:
                chemin.rename(nouveau)
            except OSError as erreur:
                self.app.notify(f"Renommage impossible : {erreur}", severity="error", timeout=5)
                return
            if self.actuel and (self.actuel == chemin.resolve() or chemin.resolve() in self.actuel.parents):
                # le cours ouvert a changé de nom : on le rouvre à sa nouvelle place
                self.actuel = nouveau.resolve() / self.actuel.relative_to(chemin.resolve()) if dossier else nouveau.resolve()
                self.post_message(self.Ouvre(self.actuel))
            self._rafraichit()

        titre = "Renommer le dossier" if dossier else "Renommer le cours"
        self.app.push_screen(Saisie(titre, "Nouveau nom :", self._nom(chemin)), renomme)

    def _supprime(self, chemin: Path, dossier: bool) -> None:
        if chemin == self.racine:
            return
        if self.actuel and (self.actuel == chemin.resolve() or chemin.resolve() in self.actuel.parents):
            self.app.notify("C'est le cours ouvert : ouvre-en un autre avant de le supprimer.", severity="warning",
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
            self.app.notify(f"« {self._nom(chemin)} » mis à la corbeille.", timeout=3)
            self._rafraichit()

        self.app.push_screen(Saisie("Supprimer", f"« {self._nom(chemin)[:34]} » à la corbeille ?", confirmation=True),
                             supprime)

    # ── touches ───────────────────────────────────────────────────────────────────────────────
    def on_key(self, event) -> None:
        touche = event.key
        # Alt+J arrive en vrai comme la touche « alt+j » AVEC le caractère « j » (parseur xterm de Textual) : sans ce filtre,
        # Alt+M dans la barre ouvrait l élément au lieu de rendre la main au contenu.
        car = event.character if event.is_printable and event.character and "+" not in event.key else None
        if self.saisie:
            if touche in ("escape", "enter"):
                self.saisie = False
            elif touche == "backspace":
                self.filtre = self.filtre[:-1]
            elif car is not None:
                self.filtre += car
            else:
                return
            if self.filtre:
                self.choix = 1
        else:
            rangs = self._rangs()
            chemin, dossier, _, _ = rangs[self.choix]
            if car == "k" or touche == "up":
                self.choix -= 1
            elif car == "l" or touche == "down":
                self.choix += 1
            elif car == "j" or touche == "left":
                if dossier and self._ouvert(chemin) and chemin != self.racine:
                    self.ouverts = {o for o in self.ouverts if o.resolve() != chemin.resolve()}
                else:
                    self.choix = next((n for n, r in enumerate(rangs) if r[0] == chemin.parent), 0)
            elif car == "m" or touche in ("right", "enter"):
                if dossier:
                    # M ouvre, J ferme (20/12, Divin) : M sur un dossier déjà ouvert ne le referme plus
                    if chemin != self.racine:
                        self.ouverts.add(chemin)
                else:
                    self.post_message(self.Ouvre(chemin))
            elif car == "/":
                self.saisie = True
            elif car in ("n", "N"):
                self._nouveau(chemin, dossier, car == "N")
            elif car == "r":
                self._renomme(chemin, dossier)
            elif car == "d":
                self._supprime(chemin, dossier)
            elif touche == "escape":
                if self.filtre:
                    self.filtre = ""
                else:
                    self.screen.focus_lecture()
            elif car == "g":
                self.choix = 0
            elif car == "G":
                self.choix = len(rangs) - 1
            else:
                return
        event.stop()
        event.prevent_default()
        self._rafraichit()

    def elargit(self, pas: int) -> None:
        """Ctrl+← / Ctrl+→ (20/12, Divin) : la largeur, deux colonnes à la fois, retenue au redémarrage."""
        self.largeur = min(max(self.largeur + pas, LARGEUR_MIN), LARGEUR_MAX)
        self.styles.width = self.largeur
        enregistre_etat(bool(self.display), self.largeur)

    def on_focus(self) -> None:
        self.refresh()
