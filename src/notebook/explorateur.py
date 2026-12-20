"""La barre latérale des cours, comme l'explorateur de NeoVim (Snacks explorer) de Divin (20/12 : « la barre latérale
de recherche doit être la même que Neovim »).

Relevé sur son NeoVim en marche (thème Tokyo Night), rapporté aux rôles du thème :
- 40 colonnes, fond panel ; à sa droite le séparateur de fenêtre │ (fond element) ;
- en haut, la case de filtre : cadre arrondi accent titré « Explorer », invite  (info), le texte, et à droite le
  compteur « affichés/total » en border-subtle ;
- l'arbre : la racine « 󰝰 nom » en primary, puis chaque entrée derrière ses traits ├╴ └╴ │ (border-dimmest) ;
  dossiers en primary (󰉋 fermé, 󰝰 ouvert), cours 󰍔 en texte ; ligne choisie sur l'aplat selection ; avec un filtre,
  la partie trouvée du nom en info, et les dossiers qui mènent aux résultats ouverts d'office.

Touches (sa config Snacks, en JKLM) : K haut, L bas, J ferme le dossier (ou remonte au parent), M / Entrée ouvre le
cours ou le dossier ; / ou i écrit dans le filtre, Entrée y retourne à la liste, Échap efface le filtre puis rend la
main au cours.
"""

from __future__ import annotations

from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

from .themes import couleur as _t

LARGEUR = 40
DOSSIER, DOSSIER_OUVERT, COURS, AUTRE, INVITE = "\U000f024b", "\U000f0770", "\U000f0354", "\uf4ed", "\uf105"


class Explorateur(Widget, can_focus=True):
    class Ouvre(Message):
        """Un cours choisi dans l'arbre."""

        def __init__(self, chemin: Path) -> None:
            super().__init__()
            self.chemin = chemin

    def __init__(self, racine: Path, actuel: Path | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.racine = Path(racine)
        self.ouverts: set[Path] = {self.racine}
        self.filtre = ""
        self.saisie = False
        self.choix = 0
        self.haut = 0
        self.styles.width = LARGEUR + 1          # + le séparateur de fenêtre
        self.styles.height = "1fr"
        if actuel is not None:
            # comme NeoVim : l'arbre s'ouvre jusqu'au fichier courant, posé dessus
            actuel = Path(actuel).resolve()
            for parent in actuel.parents:
                if parent == self.racine.resolve() or self.racine.resolve() in parent.parents:
                    self.ouverts.add(parent)
            rangs = self._rangs()
            self.choix = next((n for n, r in enumerate(rangs) if r[1].resolve() == actuel), 0)

    # ── l'arbre ───────────────────────────────────────────────────────────────────────────────
    def _enfants(self, dossier: Path) -> list[Path]:
        try:
            enfants = [p for p in dossier.iterdir() if not p.name.startswith(".")
                       and (p.is_dir() or p.suffix == ".md")]
        except OSError:
            return []
        # dossiers d'abord, puis les fichiers, chacun dans l'ordre alphabétique (Snacks)
        return sorted(enfants, key=lambda p: (not p.is_dir(), p.name.lower()))

    def _trouve(self, nom: str) -> tuple[int, int] | None:
        k = nom.lower().find(self.filtre.lower())
        return (k, k + len(self.filtre)) if k >= 0 else None

    def _contient(self, dossier: Path) -> bool:
        """Un dossier reste visible sous un filtre s'il mène à un résultat."""
        for p in self._enfants(dossier):
            if self._trouve(p.name) is not None or (p.is_dir() and self._contient(p)):
                return True
        return False

    def _rangs(self) -> list[tuple[str, Path, bool, int, tuple[int, int] | None]]:
        """(traits, chemin, dossier ?, profondeur, partie trouvée) de chaque ligne visible, la racine d'abord."""
        rangs = [("", self.racine, True, 0, None)]

        def parcours(dossier: Path, traits: str, profondeur: int) -> None:
            enfants = self._enfants(dossier)
            if self.filtre:
                enfants = [p for p in enfants if self._trouve(p.name) or (p.is_dir() and self._contient(p))]
            for k, p in enumerate(enfants):
                dernier = k == len(enfants) - 1
                rangs.append((traits + ("└╴" if dernier else "├╴"), p, p.is_dir(), profondeur, self._trouve(p.name)
                              if self.filtre else None))
                if p.is_dir() and (p in self.ouverts or self.filtre):
                    parcours(p, traits + ("  " if dernier else "│ "), profondeur + 1)

        parcours(self.racine, "", 1)
        return rangs

    def _total(self) -> int:
        return sum(1 for _ in self.racine.rglob("*") if not any(x.startswith(".") for x in _.relative_to(self.racine).parts)
                   and (_.is_dir() or _.suffix == ".md")) + 1

    # ── dessin ────────────────────────────────────────────────────────────────────────────────
    def render_line(self, y: int) -> Strip:
        fond = _t("on $panel")
        if y == 0 or not hasattr(self, "_cache"):
            self._cache = self._rangs()
            if self.filtre and not hasattr(self, "_total_cache"):
                self._total_cache = self._total()
        rangs = self._cache
        bord = _t("$accent on $panel")
        if y == 0:
            titre = " Explorer "
            gauche = (LARGEUR - 2 - len(titre)) // 2
            ligne = Text("╭" + "─" * gauche + titre + "─" * (LARGEUR - 2 - gauche - len(titre)) + "╮", style=bord)
        elif y == 1:
            compte = f"{len(rangs)}/{self._total_cache if self.filtre else len(rangs)}"
            texte = self.filtre + ("█" if self.saisie else "")
            ligne = Text.assemble(("│", bord), (INVITE + " ", _t("$info on $panel")), (texte, _t("$text on $panel")))
            ligne.truncate(LARGEUR - 2 - len(compte), pad=True)
            ligne.append(compte + " ", style=_t("$border-subtle on $panel"))
            ligne.append("│", style=bord)
        elif y == 2:
            ligne = Text("╰" + "─" * (LARGEUR - 2) + "╯", style=bord)
        else:
            n = self.haut + y - 3
            ligne = Text(" ", style=fond)
            if n < len(rangs):
                traits, chemin, dossier, _, trouve = rangs[n]
                if n == 0:
                    ligne.append(DOSSIER_OUVERT + " " + self.racine.name, style=_t("$primary"))
                else:
                    ligne.append(traits, style=_t("$border-dimmest"))
                    if dossier:
                        icone = DOSSIER_OUVERT if (chemin in self.ouverts or self.filtre) else DOSSIER
                        nom = Text(chemin.name, style=_t("$primary"))
                        ligne.append(icone + " ", style=_t("$primary"))
                    else:
                        nom = Text(chemin.name, style=_t("$text"))
                        ligne.append((COURS if chemin.suffix == ".md" else AUTRE) + " ",
                                     style=_t("$text" if chemin.suffix == ".md" else "$warning"))
                    if trouve:
                        nom.stylize(_t("$info"), *trouve)
                    ligne.append_text(nom)
                if n == self.choix:
                    ligne.truncate(LARGEUR, pad=True)
                    ligne.stylize(_t("on $selection"))
        ligne.truncate(LARGEUR, pad=True)
        ligne.stylize_before(fond)
        # le séparateur de fenêtre de NeoVim, à droite de la barre
        ligne.append("│", style=_t("bold $bg on $element"))
        return Strip(list(ligne.render(self.app.console)), LARGEUR + 1).apply_style(Style.parse(fond))

    def _rafraichit(self) -> None:
        if hasattr(self, "_cache"):
            del self._cache
        if not self.filtre and hasattr(self, "_total_cache"):
            del self._total_cache
        rangs = self._rangs()
        self.choix = min(max(self.choix, 0), len(rangs) - 1)
        zone = max(1, self.size.height - 3)
        if self.choix < self.haut:
            self.haut = self.choix
        elif self.choix >= self.haut + zone:
            self.haut = self.choix - zone + 1
        self.refresh()

    # ── touches ───────────────────────────────────────────────────────────────────────────────
    def on_key(self, event) -> None:
        touche = event.key
        car = event.character if event.is_printable and event.character else None
        if self.saisie:
            if touche in ("escape", "enter"):
                self.saisie = False
            elif touche == "backspace":
                self.filtre = self.filtre[:-1]
            elif car is not None:
                self.filtre += car
            else:
                return
            self.choix = 1 if self.filtre else self.choix
        else:
            rangs = self._rangs()
            traits, chemin, dossier, _, _ = rangs[self.choix]
            if car in ("k",) or touche == "up":
                self.choix -= 1
            elif car in ("l",) or touche == "down":
                self.choix += 1
            elif car in ("j",) or touche == "left":
                if dossier and chemin in self.ouverts and chemin != self.racine:
                    self.ouverts.discard(chemin)
                else:
                    self.choix = next((n for n, r in enumerate(rangs) if r[1] == chemin.parent), 0)
            elif car in ("m",) or touche in ("right", "enter"):
                if dossier:
                    if chemin != self.racine:
                        self.ouverts ^= {chemin}
                else:
                    self.post_message(self.Ouvre(chemin))
            elif car in ("/", "i"):
                self.saisie = True
            elif touche == "escape":
                if self.filtre:
                    self.filtre = ""
                else:
                    # rend la main au cours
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

    def on_focus(self) -> None:
        self.refresh()

    def on_blur(self) -> None:
        self.refresh()
