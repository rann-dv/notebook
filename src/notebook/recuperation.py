"""(C) Ce qui n'est pas encore enregistré, gardé de côté au cas où kitty se ferme ou plante (27/12/2026, Divin).

Comme les fichiers « swap » de NeoVim : la note elle-même n'est JAMAIS touchée, son texte modifié est copié dans
~/.local/state/logbook/recuperation, deux secondes après la première frappe au plus. Enregistrer ou jeter efface la copie ;
celle qui reste vient donc d'un arrêt brutal, et la note propose de la reprendre quand on la rouvre.

Un fichier par note ET par programme : la même note modifiée dans nb et dans lgb à la fois ferait sinon écraser la copie de
l'un par celle de l'autre."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path


def _dossier() -> Path:
    racine = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return racine / "logbook" / "recuperation"


def _naissance(pid: int) -> str:
    """Quand ce programme a démarré ("" s'il ne tourne plus) : un numéro de processus est réutilisé, pas ce couple."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return ""


def _cle(chemin: Path) -> str:
    return hashlib.sha256(str(Path(chemin).resolve()).encode()).hexdigest()[:24]


def _fichier(chemin: Path) -> Path:
    return _dossier() / f"{_cle(chemin)}-{os.getpid()}.json"


def garde(chemin: Path, source: str, texte: str) -> None:
    """`source` : le fichier tel qu'on l'avait ouvert ; il dira, à la reprise, si la note a changé depuis."""
    dossier = _dossier()
    dossier.mkdir(parents=True, exist_ok=True, mode=0o700)
    contenu = {"chemin": str(Path(chemin).resolve()), "source": source, "texte": texte, "quand": time.time(),
               "pid": os.getpid(), "naissance": _naissance(os.getpid())}
    descripteur, temporaire = tempfile.mkstemp(dir=dossier, prefix=".")      # 0600 : la note peut être privée
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as sortie:
            json.dump(contenu, sortie, ensure_ascii=False)
        os.replace(temporaire, _fichier(chemin))
    except BaseException:
        Path(temporaire).unlink(missing_ok=True)
        raise


def efface(chemin: Path) -> None:
    _fichier(chemin).unlink(missing_ok=True)


def _lit(motif: str) -> list[dict]:
    copies = []
    for fichier in _dossier().glob(motif):
        try:
            copie = json.loads(fichier.read_text(encoding="utf-8"))
            copie["vivante"] = _naissance(int(copie["pid"])) == copie["naissance"] != ""
            copie["mienne"] = int(copie["pid"]) == os.getpid()
            copie["texte"], copie["source"], copie["quand"] = str(copie["texte"]), str(copie["source"]), float(copie["quand"])
            copie["chemin"], copie["fichier"] = Path(copie["chemin"]), fichier
        except (OSError, ValueError, KeyError, TypeError):
            continue
        copies.append(copie)
    return sorted(copies, key=lambda c: -c["quand"])


def pour(chemin: Path) -> tuple[dict | None, bool]:
    """(la copie à proposer, la plus récente ; True si un autre programme modifie cette note en ce moment)."""
    copies = [c for c in _lit(f"{_cle(chemin)}-*.json") if not (c["mienne"] and c["vivante"])]
    return next((c for c in copies if not c["vivante"]), None), any(c["vivante"] for c in copies)


def orphelines() -> list[Path]:
    """Les notes dont des modifications attendent d'être reprises."""
    return list(dict.fromkeys(c["chemin"] for c in _lit("*.json") if not c["vivante"]))


def oublie(copie: dict) -> None:
    copie["fichier"].unlink(missing_ok=True)
