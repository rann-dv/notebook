"""Palettes de couleurs de logbook, et le thème choisi.

Tout logbook a été dessiné en Catppuccin Mocha : chaque couleur y porte le nom
de son rôle chez Catppuccin (base, surface1, blue…). Un autre thème n'est donc
qu'une autre valeur pour ces mêmes 19 rôles. Le CSS les lit par des variables
(`$lb-blue`), le texte coloré écrit en Python par `couleur()` ; changer de thème
ne demande ainsi aucun style en double.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

from textual.theme import BUILTIN_THEMES, Theme

# Rôle → couleur Catppuccin Mocha, celle qui est écrite dans le code.
CATPPUCCIN = {
    "base": "#1e1e2e",
    "mantle": "#181825",
    "crust": "#11111b",
    "surface0": "#313244",
    "surface1": "#45475a",
    "surface2": "#585b70",
    "overlay0": "#6c7086",
    "overlay1": "#7f849c",
    "overlay2": "#9399b2",
    "subtext0": "#a6adc8",
    "subtext1": "#bac2de",
    "text": "#cdd6f4",
    "blue": "#89b4fa",
    "mauve": "#cba6f7",
    "green": "#a6e3a1",
    "peach": "#fab387",
    "red": "#f38ba8",
    "yellow": "#f9e2af",
    "teal": "#94e2d5",
}
ROLE_OF_HEX = {value: role for role, value in CATPPUCCIN.items()}
_HEX = re.compile(r"#[0-9a-f]{6}\b")


def _mix(first: str, second: str, amount: float) -> str:
    """Couleur à `amount` du chemin entre `first` et `second`."""
    a = [int(first[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(second[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


def _derive(
    *, base: str, selection: str, text: str, muted: str, **accents: str
) -> dict[str, str]:
    """Palette complète à partir des quelques couleurs qu'un thème donne.

    Les thèmes comme Dracula n'ont qu'un texte et un « commentaire » : les gris
    intermédiaires de Catppuccin sont pris entre les deux, dans le même ordre,
    pour que la hiérarchie (titres clairs, aides plus éteintes) reste la même.
    """
    return {
        "base": base,
        "mantle": _mix(base, "#000000", 0.18),
        "crust": _mix(base, "#000000", 0.35),
        "surface0": _mix(base, selection, 0.55),
        "surface1": selection,
        "surface2": _mix(selection, muted, 0.5),
        "overlay0": muted,
        "overlay1": _mix(muted, text, 0.15),
        "overlay2": _mix(muted, text, 0.3),
        "subtext0": _mix(muted, text, 0.5),
        "subtext1": _mix(muted, text, 0.72),
        "text": text,
        **accents,
    }


@dataclass(frozen=True)
class Palette:
    key: str
    label: str
    colors: dict[str, str]
    # Thème Textual de départ (Markdown, Footer…) ; None : construit ici.
    textual_base: str | None = None
    dark: bool = True


PALETTES: tuple[Palette, ...] = (
    Palette("catppuccin", "Catppuccin Mocha", CATPPUCCIN, "catppuccin-mocha"),
    # Couleurs d'aether (themes/dracula.toml) : violet en accent, rose ensuite.
    Palette(
        "dracula",
        "Dracula",
        _derive(
            base="#282a36",
            selection="#44475a",
            text="#f8f8f2",
            muted="#6272a4",
            blue="#bd93f9",
            mauve="#ff79c6",
            green="#50fa7b",
            peach="#ffb86c",
            red="#ff5555",
            yellow="#f1fa8c",
            teal="#8be9fd",
        ),
        "dracula",
    ),
    # Thème maison d'aether (themes/aether.toml) : noir, ambre, turquoise.
    Palette(
        "aether",
        "Aether",
        _derive(
            base="#0a0a0a",
            selection="#1e1e1e",
            text="#e2e2e2",
            muted="#6f6969",
            blue="#e1993c",
            mauve="#4ec9b0",
            green="#5e9e6a",
            peach="#e1993c",
            red="#ca626a",
            yellow="#e1993c",
            teal="#4ec9b0",
        ),
    ),
    # Fond et textes d'aether (themes/kanagawa.toml), accents de Kanagawa.
    Palette(
        "kanagawa",
        "Kanagawa",
        _derive(
            base="#1f1f28",
            selection="#2a2a37",
            text="#dcd7ba",
            muted="#727169",
            blue="#7e9cd8",
            mauve="#957fb8",
            green="#98bb6c",
            peach="#ffa066",
            red="#c34043",
            yellow="#c0a36e",
            teal="#6a9589",
        ),
    ),
)
PALETTES += (
    # aether (themes/ekphos-dawn.toml) : malgré « dawn », un thème sombre bleu nuit.
    Palette(
        "ekphos-dawn",
        "Ekphos Dawn",
        _derive(
            base="#1a1a24",
            selection="#283457",
            text="#c0caf5",
            muted="#565f89",
            blue="#7aa2f7",
            mauve="#bb9af7",
            green="#9ece6a",
            peach="#e0af68",
            red="#f7768e",
            yellow="#e0af68",
            teal="#7dcfff",
        ),
    ),
    # aether (themes/papier.toml), seul thème clair. Sa « sélection » jaune vif
    # aurait rempli chaque rangée et chaque trait : la sélection est ici un
    # beige plus foncé que le papier, le jaune reste réservé au surlignage.
    Palette(
        "papier",
        "Papier",
        _derive(
            base="#ede2c4",
            selection="#d6c9a4",
            text="#15120e",
            muted="#6b6355",
            blue="#a82820",
            mauve="#35617a",
            green="#2f6d4f",
            peach="#8a6d1f",
            red="#a82820",
            yellow="#8a6d1f",
            teal="#35617a",
        ),
        dark=False,
    ),
)
PALETTE_BY_KEY = {palette.key: palette for palette in PALETTES}

# Thème en cours : lu par `couleur()` à chaque dessin, changé par `activate()`.
_current = PALETTES[0]


def current() -> Palette:
    return _current


def activate(key: str) -> Palette:
    global _current
    _current = PALETTE_BY_KEY.get(key, PALETTES[0])
    return _current


def couleur(text: str) -> str:
    """Le style `text` (écrit en Catppuccin) dans les couleurs du thème en cours."""
    if _current.key == "catppuccin":
        return text
    # Un seul passage : une couleur déjà traduite ne doit pas l'être deux fois.
    colors = _current.colors
    return _HEX.sub(
        lambda m: colors[ROLE_OF_HEX[m.group(0)]] if m.group(0) in ROLE_OF_HEX else m.group(0),
        text,
    )


def textual_theme(palette: Palette) -> Theme:
    """Thème Textual du palette : ses couleurs + les variables `$lb-<rôle>`."""
    variables = {f"lb-{role}": value for role, value in palette.colors.items()}
    name = f"logbook-{palette.key}"
    if palette.textual_base:
        base = BUILTIN_THEMES[palette.textual_base]
        return replace(base, name=name, variables={**base.variables, **variables})
    colors = palette.colors
    return Theme(
        name=name,
        primary=colors["blue"],
        secondary=colors["mauve"],
        accent=colors["peach"],
        foreground=colors["text"],
        background=colors["base"],
        surface=colors["mantle"],
        panel=colors["surface0"],
        success=colors["green"],
        warning=colors["yellow"],
        error=colors["red"],
        dark=palette.dark,
        variables=variables,
    )


def _config_path() -> Path:
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "logbook" / "theme"


def saved_key() -> str:
    """Thème au démarrage : LOGBOOK_THEME d'abord, puis le dernier choisi."""
    key = os.environ.get("LOGBOOK_THEME", "").strip().lower()
    if not key:
        try:
            key = _config_path().read_text(encoding="utf-8").strip()
        except OSError:
            key = ""
    return key if key in PALETTE_BY_KEY else PALETTES[0].key


def save_key(key: str) -> None:
    path = _config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key + "\n", encoding="utf-8")
    except OSError:
        pass
