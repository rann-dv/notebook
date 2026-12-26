"""Thèmes de logbook : les rôles de couleur de Myx (src/theme.rs, repris de noodle).

Un élément de l'interface ne demande jamais une teinte (« bleu », « orange ») :
il demande un RÔLE — principal, bordure, texte atténué, alerte… Chaque thème
donne une couleur à chacun des 16 rôles. Changer de thème ne peut donc plus
laisser une couleur au mauvais endroit : c'est le rôle qui décide.

- CSS : variables `$lb-<rôle>` (`$lb-primary`, `$lb-border`…).
- Texte coloré écrit en Python : `couleur("bold $primary")`.

Règle d'usage, pour garder la cohérence :
- `primary`   : ce qui est actif ou focalisé (cadre où l'on écrit, onglet,
                touches du bas, titres de module) ;
- `secondary` : titres de section, deuxième niveau ;
- `accent`    : la marque (logo) — rare ;
- `warning`   : SEULEMENT ce qui demande d'agir (chrono en pause, échéance
                dépassée, module bloqué). L'orange attire l'œil : il ne sert
                pas à décorer ;
- `error` / `success` / `info` : états ;
- `text` / `muted` : texte normal / aides, placeholders, libellés éteints ;
- `bg` < `panel` < `element` : trois fonds pour la profondeur ;
- `border`, `border-active`, `border-subtle`, `border-dimmest` : hiérarchie
  des traits.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, fields
from functools import lru_cache
from pathlib import Path

from textual.theme import Theme


@dataclass(frozen=True)
class Palette:
    key: str
    label: str
    # Rôles
    primary: str
    secondary: str
    accent: str
    # États
    error: str
    warning: str
    success: str
    info: str
    # Texte
    text: str
    muted: str
    # Trois fonds
    bg: str
    panel: str
    element: str
    # Quatre bordures
    border: str
    border_active: str
    border_subtle: str
    border_dimmest: str
    dark: bool = True
    # Fond d'une rangée sélectionnée, quand `border` (sa valeur par défaut) est trop clair pour en servir : avec
    # Tokyo Night, border #737aa2 était presque la couleur du texte atténué, la ligne du curseur devenait illisible
    # dans les menus comme dans le lecteur (20/12, Divin).
    selection: str = ""

    def roles(self) -> dict[str, str]:
        """Les 16 rôles, plus trois couleurs qui s'en déduisent."""
        values = {
            field.name.replace("_", "-"): getattr(self, field.name)
            for field in fields(self)
            if field.name not in ("key", "label", "dark", "selection")
        }
        # Libellés un cran sous le texte (STATUT, aides de saisie) : Myx n'a
        # que texte / atténué, logbook a besoin d'un palier entre les deux.
        values["text-soft"] = _mix(self.muted, self.text, 0.62)
        # Fond d'une rangée sélectionnée : un cran au-dessus d'« element ».
        # Assombri (éclairci en thème clair) jusqu'à rester lisible : voir _selection_lisible.
        values["selection"] = _selection_lisible(self.selection or self.border, self.bg, self.muted)
        # Voile derrière une fenêtre modale.
        values["veil"] = _mix(self.bg, "#000000", 0.4)
        return values


def _mix(first: str, second: str, amount: float) -> str:
    a = [int(first[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(second[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


def _contraste(first: str, second: str) -> float:
    """Rapport de contraste WCAG (1 = invisible, 21 = noir sur blanc)."""
    def luminance(couleur: str) -> float:
        canaux = [int(couleur[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canaux)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    a, b = luminance(first), luminance(second)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


@lru_cache(maxsize=None)
def _selection_lisible(selection: str, bg: str, muted: str) -> str:
    """La ligne du curseur, rapprochée du fond jusqu'à ce que le texte atténué y garde les trois quarts de son contraste
    (21/12, Divin : « toujours trop claire par rapport au texte »). Mesuré avant : 3,0 au lieu de 5,2 avec Tokyo Night,
    moins de 2 avec Catppuccin, Gruvbox, Dracula et Rosé Pine. Vaut pour tous les thèmes, présents et à venir."""
    vise = 0.75 * _contraste(muted, bg)
    couleur = selection
    for pas in range(1, 20):
        if _contraste(muted, couleur) >= vise:
            break
        couleur = _mix(selection, bg, pas * 0.05)
    return couleur


# Les quatre premiers : valeurs exactes de Myx (theme.rs). Les autres sont les
# thèmes d'aether, rangés dans les mêmes rôles.
PALETTES: tuple[Palette, ...] = (
    Palette(
        "catppuccin", "Catppuccin",
        primary="#cba6f7", secondary="#89b4fa", accent="#f5c2e7",
        error="#f38ba8", warning="#fab387", success="#a6e3a1", info="#89dceb",
        text="#cdd6f4", muted="#6c7086",
        bg="#1e1e2e", panel="#181825", element="#313244",
        border="#45475a", border_active="#585b70",
        border_subtle="#313244", border_dimmest="#313244",
    ),
    Palette(
        "tokyonight", "Tokyo Night",
        primary="#82aaff", secondary="#c099ff", accent="#ff966c",
        error="#ff757f", warning="#ff966c", success="#c3e88d", info="#82aaff",
        text="#c8d3f5", muted="#828bb8",
        bg="#1a1b26", panel="#1e2030", element="#222436",
        border="#737aa2", border_active="#9099b2",
        border_subtle="#545c7e", border_dimmest="#2a2c41",
        # bg_visual de Tokyo Night (moon) : la sélection de NeoVim dans ce thème
        selection="#2d3f76",
    ),
    Palette(
        "rosepine", "Rosé Pine",
        primary="#9ccfd8", secondary="#c4a7e7", accent="#ebbcba",
        error="#eb6f92", warning="#f6c177", success="#31748f", info="#9ccfd8",
        text="#e0def4", muted="#6e6a86",
        bg="#191724", panel="#1f1d2e", element="#26233a",
        border="#403d52", border_active="#9ccfd8",
        border_subtle="#21202e", border_dimmest="#252338",
    ),
    Palette(
        "gruvbox", "Gruvbox",
        primary="#83a598", secondary="#d3869b", accent="#8ec07c",
        error="#fb4934", warning="#fe8019", success="#b8bb26", info="#fabd2f",
        text="#ebdbb2", muted="#928374",
        bg="#282828", panel="#3c3836", element="#504945",
        border="#665c54", border_active="#ebdbb2",
        border_subtle="#504945", border_dimmest="#504945",
    ),
    # aether, themes/dracula.toml : violet principal, rose secondaire.
    Palette(
        "dracula", "Dracula",
        primary="#bd93f9", secondary="#ff79c6", accent="#8be9fd",
        error="#ff5555", warning="#ffb86c", success="#50fa7b", info="#8be9fd",
        text="#f8f8f2", muted="#6272a4",
        bg="#282a36", panel="#21222c", element="#343746",
        border="#44475a", border_active="#6272a4",
        border_subtle="#343746", border_dimmest="#2b2d3a",
    ),
    # aether, themes/kanagawa.toml pour fonds et textes, accents de Kanagawa.
    Palette(
        "kanagawa", "Kanagawa",
        primary="#7e9cd8", secondary="#957fb8", accent="#d27e99",
        error="#c34043", warning="#ffa066", success="#98bb6c", info="#7fb4ca",
        text="#dcd7ba", muted="#727169",
        bg="#1f1f28", panel="#16161d", element="#2a2a37",
        border="#363646", border_active="#54546d",
        border_subtle="#2a2a37", border_dimmest="#252530",
    ),
    # aether, themes/ekphos-dawn.toml : malgré « dawn », sombre bleu nuit.
    Palette(
        "ekphos-dawn", "Ekphos Dawn",
        primary="#7aa2f7", secondary="#bb9af7", accent="#7dcfff",
        error="#f7768e", warning="#e0af68", success="#9ece6a", info="#7dcfff",
        text="#c0caf5", muted="#565f89",
        bg="#1a1a24", panel="#16161e", element="#24243a",
        border="#2f3350", border_active="#565f89",
        border_subtle="#24243a", border_dimmest="#20202e",
    ),
    # aether, themes/aether.toml : noir, ambre, turquoise.
    Palette(
        "aether", "Aether",
        primary="#e1993c", secondary="#4ec9b0", accent="#4ec9b0",
        error="#ca626a", warning="#d7ba7d", success="#5e9e6a", info="#4ec9b0",
        text="#e2e2e2", muted="#6f6969",
        bg="#0a0a0a", panel="#121212", element="#1e1e1e",
        border="#2e2e2e", border_active="#4a4545",
        border_subtle="#1e1e1e", border_dimmest="#161616",
    ),
    # aether, themes/papier.toml, seul thème clair : ici « élevé » veut dire
    # plus clair que le papier (element), et les traits sont plus foncés.
    Palette(
        "papier", "Papier",
        primary="#a82820", secondary="#35617a", accent="#2f6d4f",
        error="#a82820", warning="#b35c12", success="#2f6d4f", info="#35617a",
        text="#15120e", muted="#6b6355",
        bg="#ede2c4", panel="#e4d8b8", element="#f6ecd2",
        border="#c9bc98", border_active="#8f856f",
        border_subtle="#ddd0ad", border_dimmest="#e4d8b8",
        dark=False,
    ),
)
PALETTE_BY_KEY = {palette.key: palette for palette in PALETTES}

# Thème en cours : lu par `couleur()` à chaque dessin, changé par `activate()`.
_current = PALETTES[0]
_ROLE = re.compile(r"\$([a-z][a-z-]*)")


def current() -> Palette:
    return _current


def activate(key: str) -> Palette:
    global _current
    _current = PALETTE_BY_KEY.get(key, PALETTES[0])
    return _current


def couleur(style: str) -> str:
    """Style Rich où chaque `$rôle` est remplacé par sa couleur du thème en cours."""
    roles = _current.roles()
    return _ROLE.sub(lambda m: roles[m.group(1)], style)


def textual_theme(palette: Palette) -> Theme:
    """Thème Textual construit sur les mêmes rôles : ses propres widgets (touches
    du bas, boutons, listes déroulantes) suivent donc le thème eux aussi."""
    roles = palette.roles()
    return Theme(
        name=f"logbook-{palette.key}",
        primary=palette.primary,
        secondary=palette.secondary,
        # L'accent de Textual colore les touches du bas : avec Catppuccin, il
        # était orange, d'où des touches orange partout. Il suit le principal.
        accent=palette.primary,
        foreground=palette.text,
        background=palette.bg,
        surface=palette.panel,
        panel=palette.element,
        boost=palette.element,
        success=palette.success,
        warning=palette.warning,
        error=palette.error,
        dark=palette.dark,
        variables={
            **{f"lb-{role}": value for role, value in roles.items()},
            "footer-key-foreground": palette.primary,
            "footer-description-foreground": roles["text-soft"],
        },
    )


def _config_path() -> Path:
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "logbook" / "theme"


# UN THEME PAR APPLICATION (26/12/2026, Divin : « si je change le theme de Notebook, lgb ne doit pas changer »). Notebook
# pose LOGBOOK_APP=notebook (notebook.main) : son theme vit dans ~/.config/logbook/theme-notebook ; lgb garde « theme ».
# Le reste (panneaux, dernier) reste commun : seul le theme est separe.
def _theme_path() -> Path:
    app = os.environ.get("LOGBOOK_APP", "").strip().lower()
    base = _config_path()
    return base.with_name(f"theme-{app}") if app else base


def saved_key() -> str:
    """Thème au démarrage : LOGBOOK_THEME d'abord, puis le dernier choisi
    par CETTE application (Notebook repart de celui de lgb la première fois)."""
    key = os.environ.get("LOGBOOK_THEME", "").strip().lower()
    if not key:
        for path in (_theme_path(), _config_path()):
            try:
                key = path.read_text(encoding="utf-8").strip()
                break
            except OSError:
                key = ""
    return key if key in PALETTE_BY_KEY else PALETTES[0].key


def _panels_path() -> Path:
    return _config_path().with_name("panneaux")


def saved_panels() -> dict[str, bool]:
    """Cadres masqués (Espace u), retenus d'un lancement à l'autre : une
    ligne par cadre masqué, dans ~/.config/logbook/panneaux."""
    panels = {"tasks": True, "criterion": True, "chapter_resource": True, "chapter_tasks": True, "stripes": True,
              # Cases des modules séparées (True) ou collées (False).
              "separate_boxes": True,
              # Contours des cases marqués (True) ou discrets, dans la couleur
              # des cadres (False). Seuls les « False » sont écrits : la valeur
              # par défaut doit donc être True.
              "strong_boxes": True,
              # Colonne « 62 j » (jours restants du time-box) dans la liste.
              "timebox_column": True,
              # Mini-carte des titres du lecteur de cours à gauche (True, comme Aether) ou à droite (False), touche c.
              "reader_map_left": True,
              # Noms des autres cours ouverts à droite de celui du cours (True) ou masqués (False), Espace u o. Nom neuf
              # exprès : l'ancien reader_tabs, masqué chez Divin, visait la barre d'onglets retirée le 25/12.
              "reader_autres": True,
              # Tableaux du lecteur sur toute la largeur (True) ou à la largeur de leur contenu (False), touche t.
              "reader_full_tables": True,
              # Tableaux du lecteur dessinés comme Aether (True) ou comme Tsuzuri (False, quadrillés), Espace u s.
              "reader_tables_aether": True,
              # Propositions de complétion pendant la saisie d'une entrée.
              "completion": True}
    try:
        hidden = _panels_path().read_text(encoding="utf-8").split()
    except OSError:
        hidden = []
    for name in hidden:
        if name in panels:
            panels[name] = False
    return panels


def save_panels(panels: dict[str, bool]) -> None:
    path = _panels_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{name}\n" for name, shown in panels.items() if not shown), encoding="utf-8")
    except OSError:
        pass


def _place_path() -> Path:
    return _config_path().with_name("dernier")


def saved_place() -> tuple[int, str] | None:
    """Dernier module et dernier chapitre visités (13/12, Divin : savoir où
    on en était sans chercher), dans ~/.config/logbook/dernier : le numéro
    du module, puis le nom du chapitre."""
    try:
        number, _, chapter = _place_path().read_text(encoding="utf-8").partition("\n")
        return int(number), chapter.strip()
    except (OSError, ValueError):
        return None


def save_place(number: int, chapter: str) -> None:
    path = _place_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{number}\n{chapter}\n", encoding="utf-8")
    except OSError:
        pass


def save_key(key: str) -> None:
    path = _theme_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key + "\n", encoding="utf-8")
    except OSError:
        pass
