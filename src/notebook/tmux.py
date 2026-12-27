"""(C) Alt+J K L M passe des fenêtres de l'éditeur aux panneaux de tmux, comme vim-tmux-navigator entre NeoVim et tmux
(27/12/2026, Divin).

Deux moitiés, comme le plugin : tmux laisse la touche au programme quand son nom est « notebook » (is_vim, dans
~/.config/tmux/tmux.conf) ; et arrivé au bord, c'est ici qu'on demande à tmux d'aller au panneau voisin."""

from __future__ import annotations

import os
import subprocess

_VERS = {"j": ("-L", "left"), "k": ("-U", "top"), "l": ("-D", "bottom"), "m": ("-R", "right")}


def annonce() -> None:
    """Le nom que tmux voit. Pas « nb » : une version d'avant, qui ne sait pas rendre la main, y serait restée coincée."""
    if os.environ.get("TMUX"):
        try:
            with open("/proc/self/comm", "w") as nom:
                nom.write("notebook")
        except OSError:
            pass


def _tmux(*args: str) -> str | None:
    panneau = os.environ.get("TMUX_PANE")
    if not os.environ.get("TMUX") or not panneau:
        return None
    try:
        fait = subprocess.run(["tmux", args[0], "-t", panneau, *args[1:]], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    return fait.stdout.strip() if fait.returncode == 0 else None


def au_bord(cote: str) -> bool:
    """Pas de panneau tmux de ce côté (ou pas de tmux)."""
    return _tmux("display-message", "-p", f"#{{pane_at_{_VERS[cote][1]}}}") != "0"


def passe(cote: str) -> bool:
    return _tmux("select-pane", _VERS[cote][0]) is not None
