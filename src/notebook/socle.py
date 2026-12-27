"""(C) Ce que Notebook et logbook ont en commun, en plus de l'éditeur (séparés le 27/12/2026, Divin) : l'app de base (thème, contour
du terminal, menu Espace), le logo et sa lueur, le choix du thème, la complétion, les mots et marques à la vim.

logbook dépend de Notebook, jamais l'inverse : rien ici ne connaît les modules, les sessions ni le journal (voir journal.py)."""

from __future__ import annotations

import os
import subprocess
import sys
import termios
from contextlib import contextmanager
from typing import Any

from pyfiglet import Figlet
from rich.style import Style
from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.errors import NoWidget
from textual.events import AppFocus
from textual.screen import ModalScreen, Screen
from textual.widget import Widget
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from . import themes
from .themes import couleur as _t

SOCLE_CSS = """
Screen {
    background: $lb-bg;
    color: $lb-text;
}
/* Panneau which-key (preset helix de LazyVim) : boîte arrondie en bas à
   droite, par-dessus l'écran, sans voile. */
WhichKeyScreen {
    background: transparent;
    align: right bottom;
}
#wk-box {
    width: auto;
    min-width: 32;
    max-width: 62;
    height: auto;
    max-height: 75%;
    border: round $lb-border-active;
    border-title-align: left;
    border-title-color: $lb-primary;
    border-subtitle-align: right;
    border-subtitle-color: $lb-muted;
    background: $lb-panel;
    padding: 0 1;
    margin: 0 1 1 0;
    overflow-y: auto;
    scrollbar-size-vertical: 1;
}
#wk-list {
    width: auto;
    height: auto;
}
/* Menu de complétion : flotte au-dessus de l'écran, sous le mot. */
#completion {
    overlay: screen;
    position: absolute;
    constrain: inside inflect;
    display: none;
    width: auto;
    height: auto;
    max-height: 8;
    background: $lb-panel;
    border: round $lb-border;
    padding: 0;
}
/* Sélecteur de thème : même carte que la confirmation (voile, coins ronds),
   le titre dans le cadre comme les panneaux de saisie. */
ThemeScreen {
    align: center middle;
    background: $lb-veil 60%;
}
#theme-card {
    width: 52;
    height: auto;
    border: round $lb-primary;
    border-title-color: $lb-primary;
    border-title-style: bold;
    background: $lb-bg;
    padding: 1 2;
}
#theme-list {
    height: auto;
    border: none;
    background: $lb-bg;
    padding: 0;
}
#theme-list:focus {
    border: none;
    background-tint: transparent;
}
#theme-list > .option-list--option {
    padding: 0 1;
    color: $lb-text-soft;
}
#theme-list > .option-list--option-highlighted,
#theme-list:focus > .option-list--option-highlighted {
    background: $lb-selection;
    color: $lb-text;
    text-style: bold;
}
#theme-list > .option-list--option-hover {
    background: $lb-element;
}
#theme-help {
    height: 1;
    margin: 1 0 0 0;
}
"""


def render_logo(columns: int, texte: str = "LOGBOOK") -> str:
    width = max(40, columns)
    artwork = Figlet(font="ansi_shadow", width=width, justify="left").renderText(
        texte
    ).rstrip()
    if max(map(len, artwork.splitlines()), default=0) > columns:
        artwork = Figlet(font="small", width=width, justify="left").renderText(
            texte
        ).rstrip()
    return artwork


# ---- Accueil : logo à lueur, ligne météo / date (13/12, Divin) ----------
# Rose désaturé fixe (quel que soit le thème) ; la lueur est une bande plus
# claire qui traverse le logo de gauche à droite, puis une pause.
LOGO_PINK = (201, 160, 180)        # #c9a0b4


LOGO_GLOW = (250, 232, 240)        # #fae8f0


GLOW_HALF_WIDTH = 7                # demi-largeur de la bande, en colonnes


GLOW_STEP = 1.5                    # colonnes parcourues par image


GLOW_FPS = 24


GLOW_PAUSE = 1.0                   # secondes entre deux passages


GLOW_SLANT = 2.5                   # décalage par ligne : la bande penche en « / »


def render_glowing_logo(artwork: str, position: float, couleurs=None) -> Text:
    """Logo en rose, éclairci près de la colonne `position` (courbe douce,
    pour une lueur et pas un bloc qui se déplace). Les espaces restent sans
    style : seul le dessin s'allume."""
    text = Text(no_wrap=True)
    styles: dict[int, Style] = {}
    for line_index, line in enumerate(artwork.splitlines()):
        if line_index:
            text.append("\n")
        for column, char in enumerate(line):
            if char == " ":
                text.append(char)
                continue
            # Plus bas = plus à gauche : la lueur penche en diagonale (« / »).
            distance = abs(column + line_index * GLOW_SLANT - position) / GLOW_HALF_WIDTH
            amount = 0.0 if distance >= 1 else (1 - distance * distance) ** 2
            level = round(amount * 16)
            style = styles.get(level)
            if style is None:
                mix = level / 16
                r, g, b = (
                    round(base + (glow - base) * mix)
                    for base, glow in zip(*(couleurs or (LOGO_PINK, LOGO_GLOW)))
                )
                style = styles[level] = Style(color=f"#{r:02x}{g:02x}{b:02x}", bold=True)
            text.append(char, style)
    return text


class ScreenCursor:
    """Rétablit le curseur à chaque reprise d'écran.

    Textual ne renvoie la forme du pointeur (OSC 22) que si `_pointer_shape`
    change : en revenant d'un écran de saisie, l'accueil garde donc l'I-beam
    alors qu'aucun champ n'y est éditable. On réaffirme aussi que le curseur
    matériel du terminal reste caché, car Textual dessine le sien dans les
    Input/TextArea.
    """

    def on_screen_resume(self) -> None:
        # Remise à zéro immédiate : sans elle, le pointeur « text » de
        # l'écran qu'on vient de quitter reste affiché jusqu'au prochain
        # mouvement de souris.
        self._pointer_shape = "default"
        self.app._set_pointer_shape("default")
        self.app._hide_terminal_cursor()
        self.call_after_refresh(self.refresh_screen_cursor)

    def refresh_screen_cursor(self) -> None:
        """Réapplique la forme réellement attendue sous la souris."""
        pointer_shape = self._pointer_shape_under_mouse()
        self._pointer_shape = pointer_shape
        self.app._set_pointer_shape(pointer_shape)
        self.app._hide_terminal_cursor()

    def _pointer_shape_under_mouse(self) -> str:
        """Calcule la forme du pointeur sans dépendre de `app.mouse_over`.

        `app.mouse_over` peut encore pointer sur un widget de l'écran
        précédent au moment de la reprise ; le calcul se base donc sur la
        position réelle de la souris dans cet écran.
        """
        try:
            widget, _ = self.get_widget_at(*self.app.mouse_position)
        except NoWidget:
            return "default"
        for node in widget.ancestors_with_self:
            if isinstance(node, Widget):
                if node.loading:
                    return "wait"
                if (shape := node.styles.pointer) != "default":
                    return shape
        return "default"


class ThemeScreen(ModalScreen[None]):
    """Sélecteur de thème (p, ou Espace puis p), à la place de la palette de Textual.

    Le thème s'applique dès que le curseur passe dessus : on juge sur l'écran
    réel, derrière. Entrée le garde (et l'enregistre pour les prochains
    lancements), Échap remet celui d'avant.
    """

    BINDINGS = [
        Binding("l", "cursor_down", "Descendre", show=False),
        Binding("k", "cursor_up", "Monter", show=False),
        Binding("escape", "cancel", "Annuler"),
    ]
    # Rôles montrés en pastilles : le texte, puis les accents. (La couleur de
    # sélection disparaissait sur la ligne surlignée, qui en est faite.)
    SWATCH_ROLES = ("text", "primary", "secondary", "accent", "success", "info", "warning", "error")

    def __init__(self) -> None:
        super().__init__()
        self.initial_key = themes.current().key

    def compose(self) -> ComposeResult:
        with Vertical(id="theme-card"):
            yield OptionList(*self._options(), id="theme-list")
            yield Static(id="theme-help")

    def on_mount(self) -> None:
        card = self.query_one("#theme-card")
        card.border_title = "Thème"
        keys = [palette.key for palette in themes.PALETTES]
        options = self.query_one("#theme-list", OptionList)
        options.highlighted = keys.index(self.initial_key)
        options.focus()
        self._refresh_help()

    def _options(self) -> list[Option]:
        options = []
        for palette in themes.PALETTES:
            prompt = Text(no_wrap=True)
            prompt.append(f"{palette.label:<20}")
            for role in self.SWATCH_ROLES:
                prompt.append("●", style=palette.roles()[role])
                prompt.append(" ")
            options.append(Option(prompt, id=palette.key))
        return options

    def _refresh_help(self) -> None:
        help_text = Text(justify="center")
        for key, label in (("k l", "choisir"), ("entrée", "garder"), ("échap", "annuler")):
            if help_text:
                help_text.append("   ")
            help_text.append(key, style=_t("bold $primary"))
            help_text.append(f" {label}", style=_t("$text-soft"))
        self.query_one("#theme-help", Static).update(help_text)

    def action_cursor_down(self) -> None:
        self.query_one("#theme-list", OptionList).action_cursor_down()

    def action_cursor_up(self) -> None:
        self.query_one("#theme-list", OptionList).action_cursor_up()

    @on(OptionList.OptionHighlighted, "#theme-list")
    def preview_theme(self, event: OptionList.OptionHighlighted) -> None:
        self.app.apply_palette(event.option.id or "")
        self._refresh_help()

    @on(OptionList.OptionSelected, "#theme-list")
    def keep_theme(self, event: OptionList.OptionSelected) -> None:
        self.app.apply_palette(event.option.id or "")
        themes.save_key(themes.current().key)
        self.dismiss()

    def action_cancel(self) -> None:
        self.app.apply_palette(self.initial_key)
        self.dismiss()


JK_DELAY = 0.3  # timeoutlen de LazyVim : j puis k en moins de 300 ms = Échap


def _char_class(char: str) -> int:
    """Classe d'un caractère pour les mots de Vim : espace, lettre/chiffre,
    ponctuation. Un « mot » est une suite de la même classe (hors espace)."""
    if char.isspace():
        return 0
    return 1 if char.isalnum() or char == "_" else 2


def _word_start_after(line: str, col: int) -> int:
    """w : début du mot suivant sur la ligne (len(line) s'il n'y en a pas)."""
    if col < len(line) and _char_class(line[col]):
        kind = _char_class(line[col])
        while col < len(line) and _char_class(line[col]) == kind:
            col += 1
    while col < len(line) and line[col].isspace():
        col += 1
    return col


def _word_end_after(line: str, col: int) -> int:
    """e : dernier caractère du mot qui finit après le curseur (-1 : aucun)."""
    col += 1
    while col < len(line) and line[col].isspace():
        col += 1
    if col >= len(line):
        return -1
    kind = _char_class(line[col])
    while col + 1 < len(line) and _char_class(line[col + 1]) == kind:
        col += 1
    return col


def _word_start_before(line: str, col: int) -> int:
    """b : début du mot qui commence avant le curseur (-1 : aucun)."""
    col -= 1
    while col >= 0 and line[col].isspace():
        col -= 1
    if col < 0:
        return -1
    kind = _char_class(line[col])
    while col > 0 and _char_class(line[col - 1]) == kind:
        col -= 1
    return col


def _word_bounds(line: str, col: int, around: bool) -> tuple[int, int] | None:
    """iw / aw : bornes [début, fin[ du mot sous le curseur ; aw prend aussi
    les espaces qui suivent (ou, en fin de ligne, ceux qui précèdent)."""
    if not line:
        return None
    col = min(col, len(line) - 1)
    kind = _char_class(line[col])
    start = end = col
    while start > 0 and _char_class(line[start - 1]) == kind:
        start -= 1
    while end < len(line) and _char_class(line[end]) == kind:
        end += 1
    if around and kind:
        if end < len(line) and line[end].isspace():
            while end < len(line) and line[end].isspace():
                end += 1
        else:
            while start > 0 and line[start - 1].isspace():
                start -= 1
    return start, end


# Mise en forme du mode visuel (v, puis Espace) : touche, libellé, marqueur.
VISUAL_STYLES = (
    ("c", "Code `…`", "`"),
    ("g", "Gras **…**", "**"),
    ("i", "Italique *…*", "*"),
    ("b", "Barré ~~…~~", "~~"),
)


_STYLE_MARKERS = ("~~", "**", "`", "*")  # les longs d'abord : ** n'est pas *


def restyle_segment(line: str, start: int, end: int, marker: str) -> tuple[str, int]:
    """Met line[start:end] dans le style `marker` ("" = retirer). Un style
    déjà là (marqueurs dans la sélection ou juste autour) est remplacé ;
    le même style redemandé est retiré. Les espaces de bord restent dehors :
    « ** mot** » n'ouvre rien en Markdown. Rend la ligne et le début du
    segment mis en forme."""
    while start < end and line[start].isspace():
        start += 1
    while end > start and line[end - 1].isspace():
        end -= 1
    if start == end:
        return line, start
    core, before, after = line[start:end], line[:start], line[end:]
    old = ""
    for candidate in _STYLE_MARKERS:
        size = len(candidate)
        if len(core) > 2 * size and core.startswith(candidate) and core.endswith(candidate):
            old, core = candidate, core[size:-size]
            break
        if before.endswith(candidate) and after.startswith(candidate):
            old, before, after = candidate, before[:-size], after[size:]
            break
    new = "" if marker == old else marker
    return before + new + core + new + after, len(before)


class CompletionMenu(Static):
    """Propositions de complétion sous le curseur (13/12, Divin : « une
    proposition de complétion », comme dans LazyVim). Il flotte au-dessus de
    l'écran (overlay) et ne prend jamais le focus : on continue d'écrire."""

    def __init__(self) -> None:
        super().__init__("", id="completion")
        self.choices: list[str] = []
        self.index = 0

    @property
    def current(self) -> str:
        return self.choices[self.index]

    def show(self, choices: list[str], x: int, y: int) -> None:
        self.choices, self.index = choices, 0
        # Bord (1) et espace (1) avant le mot : la proposition s'aligne sur
        # le début du mot tapé.
        self.styles.offset = (max(x - 2, 0), y + 1)
        self._draw()
        self.display = True

    def move(self, step: int) -> None:
        self.index = (self.index + step) % len(self.choices)
        self._draw()

    def close(self) -> None:
        if self.choices:
            self.choices = []
            self.display = False

    def _draw(self) -> None:
        text = Text(no_wrap=True)
        for number, word in enumerate(self.choices):
            if number:
                text.append("\n")
            style = _t("bold $bg on $primary") if number == self.index else _t("$text")
            text.append(f" {word} ", style=style)
        self.update(text)


@contextmanager
def _terminal_theme_session(bg_hex: str | None = None):
    """Applique la couleur de fond et l'opacité Kitty sur tout le terminal."""
    if not sys.stdout.isatty() or os.environ.get("TMUX"):
        yield
        return
    kitty_id = os.environ.get("KITTY_WINDOW_ID")
    bg_hex = bg_hex or themes.current().bg
    try:
        sys.stdout.write(f"\x1b]11;{bg_hex}\x1b\\")
        sys.stdout.flush()
        if kitty_id:
            try:
                # ATTENTION : Kitty répond TOUJOURS à une commande distante, par
                # une séquence DCS écrite sur l'entrée du terminal. Lancée en
                # Popen (sans attente), personne ne lisait cette réponse :
                # Textual l'interprétait comme des frappes (« o » ouvrait les
                # modules) et l'app démarrait sur le mauvais écran. En run(),
                # le client kitten consomme sa propre réponse avant de rendre
                # la main.
                subprocess.run(
                    ["kitten", "@", "set-background-opacity", "--match", f"id:{kitty_id}", "1"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=3,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            # Filet de sécurité : rien de ce qui traîne ne doit être lu comme
            # une frappe au démarrage.
            try:
                termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
            except (OSError, ValueError, termios.error):
                pass
        yield
    finally:
        sys.stdout.write("\x1b]111\x1b\\")
        sys.stdout.flush()
        if kitty_id:
            try:
                subprocess.run(
                    ["kitten", "@", "set-background-opacity", "--match", f"id:{kitty_id}", "0.85"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            except OSError:
                pass


_WK_KEY_ICONS = {
    "ctrl": "󰘴 ", "alt": "󰘵 ", "shift": "󰘶 ",
    "escape": "󱊷 ", "enter": "󰌑 ", "space": "󱁐 ", "tab": "󰌒 ",
    "backspace": "󰁮 ", "delete": "󰁮 ", "up": " ", "down": " ",
    "left": " ", "right": " ",
    "slash": "/",
}


# Icône + rôle de couleur par mot de la description (les « règles » de
# which-key). Premier mot trouvé gagne ; sans règle, pas d'icône.
_WK_ICON_RULES = (
    ("thème", "󰏘 ", "$accent"),
    ("masquer", "󰈉 ", "$warning"),
    ("afficher", "󰈈 ", "$success"),
    ("quitter", "󰈆 ", "$error"),
    ("retour", "󰁍 ", "$muted"),
    ("nouvelle", "󰏫 ", "$success"),
    ("entrée", "󰈙 ", "$info"),
    ("module", "󰆧 ", "$primary"),
    ("révision", "󰑓 ", "$warning"),
    ("chapitre", "󰉋 ", "$secondary"),
    ("tâche", "󰄲 ", "$success"),
    ("critère", "󰄬 ", "$secondary"),
    ("panneau", "󰕰 ", "$info"),
    ("chrono", "󱎫 ", "$warning"),
    ("enregistr", "󰆓 ", "$success"),
    ("aperçu", "󰈈 ", "$info"),
    ("onglet", "󰓩 ", "$primary"),
    ("monter", "󰁝 ", "$muted"),
    ("descendre", "󰁅 ", "$muted"),
    ("modifier", "󰏫 ", "$warning"),
    ("ouvrir", "󰉖 ", "$primary"),
    ("déplier", "󰉖 ", "$primary"),
    ("replier", "󰉋 ", "$primary"),
)


_WK_SIGNES = {"minus": "-", "vertical_line": "|", "equals_sign": "=", "plus": "+", "comma": ",", "full_stop": ".",
              "colon": ":", "semicolon": ";", "less_than_sign": "<", "greater_than_sign": ">", "underscore": "_"}


def _wk_key_label(key: str) -> str:
    *mods, base = key.split("+")
    # Textual nomme les signes en toutes lettres (minus, vertical_line…) : on montre le signe qu'on tape.
    base = _WK_SIGNES.get(base, base)
    label = "".join(_WK_KEY_ICONS.get(mod, mod + "-") for mod in mods)
    return label + _WK_KEY_ICONS.get(base, base).strip() if base in _WK_KEY_ICONS else label + base


# (touche, action de l'app, description) accessibles seulement par Espace.
LEADER_KEYS = (
    ("p", "choose_theme", "Thème"),
)


_WK_MOVES = {
    "cursor_up", "cursor_down", "scroll_up", "scroll_down",
    "focus_menu_up", "focus_menu_down",
    "screen.detail_move(-1)", "screen.detail_move(1)",
    "screen.tasks_move(-1)", "screen.tasks_move(1)",
    # Passer d'un panneau à l'autre (Alt+J/K/L/M, Ctrl+J/K/L/M, Alt+0…6) :
    # connu aussi, comme les fenêtres de NeoVim ; which-key ne les liste pas.
    "focus_list", "screen.focus_list", "focus_actions", "focus_editor_up", "focus_editor_down",
    "focus_editor", "focus_view", "focus_preview",
    "tab_left", "tab_right", "previous_panel", "next_panel",
    "jump_panel(0)", "jump_panel(1)", "jump_panel(2)",
    "jump_panel(3)", "jump_panel(4)", "jump_panel(5)",
    "prev_option", "next_option",
    # Ctrl+W n'est que le raccourci du groupe « w » : une seule ligne pour les fenêtres.
    "menu_fenetres", "fenetre('j')", "fenetre('k')", "fenetre('l')", "fenetre('m')", "taille('v', 2)", "taille('v', -2)", "taille('s', 2)", "taille('s', -2)",
    # Lecteur de cours : haut, bas, demi-page, début / fin, titre précédent / suivant (20/12, Divin : « les trucs de
    # direction, je les connais déjà »).
    "bouge(-1)", "bouge(1)", "demi(-1)", "demi(1)", "extremite(0)", "extremite(1)", "titre(-1)", "titre(1)",
}


def _own_bindings(cls: type) -> set[tuple[str, str]]:
    """(action, touche) déclarées dans nos classes, pas dans celles de Textual."""
    own = set()
    for klass in cls.__mro__:
        if not klass.__module__.startswith(("mon_parcours_cyber", "notebook")):
            continue
        for item in klass.__dict__.get("BINDINGS", []):
            binding = item if isinstance(item, Binding) else Binding(*item)
            for key in binding.key.split(","):
                own.add((binding.action, key.strip()))
    return own


def _which_key_entries(app: App) -> list[tuple[str, str, str, Any, str]]:
    """(touche, libellé, description, nœud, action) des raccourcis actifs
    là où est le focus ; une action n'apparaît qu'une fois (sa touche
    affichée d'abord), le leader lui-même est exclu."""
    found: dict[tuple[int, str], tuple] = {}
    for key, active in app.active_bindings.items():
        binding = active.binding
        if not active.enabled or not binding.description or binding.action == "which_key":
            continue
        # Seulement les raccourcis de logbook : ceux hérités de Textual
        # (défilement, focus suivant, copier…) sont en anglais et noieraient
        # la liste.
        if (binding.action, key) not in _own_bindings(type(active.node)):
            continue
        # Les déplacements (monter, descendre, défiler) se savent déjà : comme
        # dans LazyVim, which-key ne les liste pas.
        if binding.action in _WK_MOVES:
            continue
        ident = (id(active.node), binding.action)
        candidate = (key, _wk_key_label(key), binding.description, active.node, binding.action, binding.show)
        current = found.get(ident)
        # Garder la touche « officielle » (montrée) plutôt qu'un doublon caché,
        # et la plus simple à taper.
        if current is None or (candidate[5], -len(key)) > (current[5], -len(current[0])):
            found[ident] = candidate
    entries = [entry[:5] for entry in found.values()]
    # Raccourcis « derrière le leader », comme <leader>p dans LazyVim : ils
    # n'existent que dans le panneau (Espace puis la lettre) et passent avant
    # une touche de l'écran qui porterait la même lettre.
    leader_keys = {key for key, _, _ in LEADER_KEYS}
    entries = [entry for entry in entries if entry[0] not in leader_keys]
    entries += [
        (key, _wk_key_label(key), description, app, action)
        for key, action, description in LEADER_KEYS
    ]
    # Espace Espace : action propre au panneau où l'on est, s'il en a une.
    # Sinon, celle de l'écran (modules : le chapitre sélectionné à droite).
    focused = app.focused
    if focused is None or not hasattr(focused, "LEADER_SPACE"):
        focused = app.screen
    if hasattr(focused, "LEADER_SPACE"):
        action, description = focused.LEADER_SPACE
        entries = [entry for entry in entries if entry[0] != "space"]
        entries.append(("space", _wk_key_label("space"), description, focused, action))
    # Touches simples propres à l'écran, derrière le leader (le lecteur :
    # Espace e explorateur, Espace f fichier… comme <leader>e de LazyVim).
    screen = app.screen
    simples = getattr(screen, "LEADER_SIMPLES", ())
    if simples:
        cles = {key for key, _, _ in simples}
        entries = [entry for entry in entries if entry[0] not in cles]
        entries += [(key, _wk_key_label(key), description, screen, action) for key, action, description in simples]
    # Groupes propres à l'écran (comme <leader>u « ui » dans LazyVim) : la
    # lettre ouvre une sous-liste ; leur action est la liste des enfants.
    groups = getattr(screen, "LEADER_GROUPS", {})
    entries = [entry for entry in entries if entry[0] not in groups]
    for key, (name, children) in groups.items():
        sub = [
            (
                child_key,
                _wk_key_label(child_key),
                screen.leader_label(action, description)
                if hasattr(screen, "leader_label")
                else description,
                screen,
                action,
            )
            for child_key, action, description in children
        ]
        entries.append((key, _wk_key_label(key), f"+{name}", screen, sub))

    def order(entry: tuple) -> tuple:
        key, node, action = entry[0], entry[3], entry[4]
        # D'abord ce qui est propre au panneau où l'on est, puis les touches
        # de l'écran et de l'app, et les groupes (+Interface…) tout en bas.
        if isinstance(action, list):
            rank = 2
        elif node is app or node is app.screen:
            rank = 1
        else:
            rank = 0
        has_mod = "+" in key
        base = key.split("+")[-1]
        # Puis le tri de which-key : lettres/chiffres d'abord, minuscules
        # avant majuscules, touches à modificateur en dernier.
        return (rank, has_mod, len(base) > 1, base.lower(), base != base.lower(), key)

    return sorted(entries, key=order)


class WhichKeyScreen(ModalScreen[None]):
    """Le panneau lui-même : n'importe quelle touche listée lance son action."""

    def __init__(self, entries: list[tuple[str, str, str, Any, Any]]) -> None:
        super().__init__()
        self.entries = entries
        # Groupes ouverts (u…) : la liste d'avant et la touche, pour Retour
        # arrière et pour le titre (« 󱁐 u »), comme which-key.
        self.stack: list[tuple[list, str]] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="wk-box"):
            yield Static("", id="wk-list")

    def on_mount(self) -> None:
        self._render_entries()

    def _render_entries(self) -> None:
        box = self.query_one("#wk-box")
        path = " ".join(key for _, key in self.stack)
        box.border_title = f" {_WK_KEY_ICONS['space'].strip()} {path} ".replace("  ", " ")
        box.border_subtitle = (
            f"{_WK_KEY_ICONS['backspace'].strip()} retour  {_WK_KEY_ICONS['escape'].strip()} fermer"
            if self.stack
            else f"{_WK_KEY_ICONS['escape'].strip()} fermer"
        )
        width = max(len(label) for _, label, *_ in self.entries)
        text = Text(no_wrap=True, overflow="ellipsis")
        for number, (_, label, description, _, _) in enumerate(self.entries):
            if number:
                text.append("\n")
            text.append(label.rjust(width), style=_t("$primary"))
            text.append(" ➜ ", style=_t("$muted"))
            if description.startswith("+"):
                # Un groupe : « +nom » dans sa propre couleur, comme which-key.
                text.append(description, style=_t("$accent"))
                continue
            lowered = description.lower()
            for word, icon, role in _WK_ICON_RULES:
                if word in lowered:
                    text.append(icon, style=_t(role))
                    break
            text.append(description, style=_t("$text"))
        self.query_one("#wk-list", Static).update(text)

    async def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        if event.key == "backspace" and self.stack:
            self.entries, _ = self.stack.pop()
            self._render_entries()
            return
        # Une entrée « Espace » (Espace Espace) passe avant la fermeture.
        listed = {key for key, *_ in self.entries}
        if event.key in ("escape", "space", "ctrl+space", "question_mark", "backspace") and event.key not in listed:
            self.dismiss()
            return
        for key, _, _, node, action in self.entries:
            if key == event.key and isinstance(action, list):
                self.stack.append((self.entries, key))
                self.entries = action
                self._render_entries()
                return
            if key == event.key:
                self.dismiss()
                # Après la fermeture : l'action retrouve l'écran et le focus
                # tels qu'ils étaient avant le panneau.
                self.app.call_later(self.app.run_action, action, node)
                return
        # Touche inconnue : which-key ferme sans rien faire.
        self.dismiss()


# Les touches qui n'écrivent rien seules, telles que kitty les annonce (27/12).
MODIFICATEURS = frozenset(
    f"{cote}_{nom}" for cote in ("left", "right") for nom in ("shift", "control", "alt", "super", "hyper", "meta")
) | {"iso_level3_shift", "iso_level5_shift", "caps_lock", "num_lock", "scroll_lock"}


class AppSocle(App[None]):
    CSS = SOCLE_CSS
    # La palette de commandes de Textual ne servait qu'à changer de thème, et
    # ses thèmes ignoraient les couleurs de logbook : Espace puis p ouvre le nôtre.
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        # Espace = le leader de LazyVim : il ouvre le panneau des raccourcis.
        # Dans un champ de saisie, l'espace reste un espace (le champ le prend
        # avant) : Ctrl+Espace l'ouvre de partout.
        Binding("space", "which_key", "Raccourcis", show=False),
        # p seul ouvre le thème sur tous les écrans (aucun ne prend la
        # lettre) ; dans un champ de saisie, le champ la garde pour lui.
        Binding("p", "choose_theme", "Thème", show=False),
        Binding("ctrl+space", "which_key", "Raccourcis", show=False, priority=True),
        Binding("question_mark", "which_key", "Raccourcis", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        # Les thèmes doivent exister avant la lecture du CSS, qui utilise
        # leurs variables ($lb-primary…).
        for palette in themes.PALETTES:
            self.register_theme(themes.textual_theme(palette))
        self.theme = f"logbook-{themes.activate(themes.saved_key()).key}"
        # Réglages d'affichage retenus d'un lancement à l'autre (~/.config/logbook/panneaux), communs aux deux apps.
        self.module_panels = themes.saved_panels()
        self.open_course = None          # la note (le cours) à ouvrir au lancement

    def on_mount(self) -> None:
        # Le contour du terminal suit ce qui se passe à l'écran : un panneau qui voile la page l'assombrit aussi
        # (20/12, Divin : « les contours du terminal doivent toujours suivre la couleur du thème et ce qui se passe
        # dessus »).
        self.screen_change_signal.subscribe(self, lambda _ecran: self.call_after_refresh(self.bord_terminal))
        self.push_screen(self.accueil())
        self.ouvre_au_depart()

    def ouvre_au_depart(self) -> None:
        if self.open_course is not None:
            # nb NOTE.md, lgb lire <cours> : l'éditeur directement, par-dessus l'accueil
            self.push_screen(self.lecteur(self.open_course))

    def accueil(self) -> Screen:
        raise NotImplementedError

    def lecteur(self, chemin):
        raise NotImplementedError

    async def on_event(self, event: events.Event) -> None:
        # Textual demande à kitty d'annoncer TOUTES les touches : AltGr arrive donc avant le | qu'il sert à écrire, et
        # Maj avant le M. Le menu Espace y voyait une touche inconnue et se fermait ; le | se perdait, et l'Échap
        # d'après quittait la note (Divin). Seule, une telle touche ne veut rien dire ici : personne ne la reçoit.
        if isinstance(event, events.Key) and event.key in MODIFICATEURS:
            return
        await super().on_event(event)

    def action_which_key(self) -> None:
        if isinstance(self.screen, ModalScreen):
            return
        entries = _which_key_entries(self)
        if not entries:
            self.notify("Aucun raccourci ici.", timeout=2)
            return
        self.push_screen(WhichKeyScreen(entries))

    def action_choose_theme(self) -> None:
        if not isinstance(self.screen, ThemeScreen):
            self.push_screen(ThemeScreen())

    def apply_palette(self, key: str) -> None:
        """Passe au thème `key` sans relancer : CSS, texte coloré, fond du terminal."""
        if key not in themes.PALETTE_BY_KEY or key == themes.current().key:
            return
        palette = themes.activate(key)
        self.theme = f"logbook-{key}"
        for screen in self.screen_stack:
            recolor = getattr(screen, "recolor", None)
            if recolor is not None:
                recolor()
        # Le fond du terminal (bords hors de l'app, transparence Kitty) suit.
        self.bord_terminal()

    def bord_fond(self) -> str:
        """La couleur que doit prendre le contour du terminal : le fond du thème, sous les voiles des écrans
        translucides (panneaux) empilés au-dessus du dernier écran opaque, dans le même ordre qu'à l'écran."""
        from textual.color import Color

        couleur = Color.parse(themes.current().bg)
        for ecran in self.screen_stack:
            fond = ecran.styles.background
            if fond.a >= 1:
                couleur = Color.parse(themes.current().bg)      # un écran opaque repart du fond du thème
            elif fond.a > 0:
                couleur = couleur.blend(fond.with_alpha(1), fond.a)
        return couleur.hex

    def bord_terminal(self) -> None:
        couleur = self.bord_fond()
        if couleur == getattr(self, "_bord_envoye", None):
            return
        self._bord_envoye = couleur
        if not self.is_headless and self._driver is not None:
            self._driver.write(f"\x1b]11;{couleur}\x1b\\")

    async def action_quit(self) -> None:
        # Ctrl+Q dans l'éditeur jetait les modifications sans un mot (25/12)
        from .lecteur import ConfirmeModifs, LecteurScreen

        if isinstance(self.screen, ConfirmeModifs):
            return                       # la question est déjà posée
        editeur = next((s for s in self.screen_stack if isinstance(s, LecteurScreen)), None)
        if editeur is not None:
            editeur.apres_tout(self.exit)
            return
        self.exit()

    def _hide_terminal_cursor(self) -> None:
        """Le curseur du terminal reste caché : le nôtre est dessiné."""
        if not self.is_headless and self._driver is not None:
            self._driver.write("\x1b[?25l\x1b[0 q")

    def on_app_focus(self, _: AppFocus) -> None:
        # Certains terminaux (Kitty) réaffichent leur curseur au retour de
        # focus ; sans ce rappel, une barre blanche reste sur l'accueil.
        self._hide_terminal_cursor()

    def run(self, **kwargs):
        if kwargs.get("headless"):
            return super().run(**kwargs)
        with _terminal_theme_session():
            return super().run(**kwargs)
