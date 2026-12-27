"""(C) Les liens d'une note et où ils mènent (27/12/2026, Divin) : [[note]], [[note#titre|alias]], [[dossier/note]],
[texte](fichier.md#titre), [texte](https://…), <https://…> et les adresses nues. Règles d'Obsidian : un nom seul se cherche
dans tout le coffre, sans tenir compte de la casse."""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote

from .recherche import IGNORES

NOTES = (".md", ".markdown", ".txt")
_CODE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")
_LIENS = re.compile(
    r"!?\[\[(?P<wiki>[^\[\]]+)\]\]"
    r"|!?\[(?P<texte>[^\[\]]*)\]\((?:<(?P<cible1>[^<>]+)>|(?P<cible2>(?:[^()\s]|\([^()\s]*\))+))(?:\s+[\"'][^)]*)?\)"
    r"|<?(?P<nue>https?://[^\s<>\"|\]]+)"
)
_ADRESSE = re.compile(r"(?i)[a-z][a-z0-9+.-]*:")


class Lien(NamedTuple):
    debut: int
    fin: int
    texte: str           # ce que la note montre
    cible: str           # fichier, « #titre » seul, ou adresse
    wiki: bool


def liens(ligne: str) -> list[Lien]:
    trouves = []
    # un lien écrit dans du `code` est un exemple, pas un lien ; mais un lien peut viser un titre qui contient du `code`
    codes = [c.span() for c in _CODE.finditer(ligne)]
    for m in _LIENS.finditer(ligne):
        if any(debut <= m.start() < fin for debut, fin in codes):
            continue
        if m["wiki"]:
            cible, _, alias = m["wiki"].replace("\\|", "|").partition("|")        # \| : dans un tableau
            trouves.append(Lien(m.start(), m.end(), alias or cible, cible.strip(), True))
        elif m["nue"]:
            adresse = m["nue"].rstrip(".,;:!?'*_")
            while adresse.endswith(")") and adresse.count(")") > adresse.count("("):
                adresse = adresse[:-1]
            trouves.append(Lien(m.start(), m.start("nue") + len(adresse), adresse, adresse, False))
        else:
            cible = m["cible1"] or m["cible2"]
            trouves.append(Lien(m.start(), m.end(), m["texte"] or cible, cible, False))
    return trouves


def est_adresse(cible: str) -> bool:
    return bool(_ADRESSE.match(cible))


def coffre(note: Path, defaut: Path) -> Path:
    """Le coffre Obsidian où vit la note ; sinon le dossier de travail s'il la contient, sinon le sien."""
    note = Path(note).resolve()
    for dossier in note.parents:
        if (dossier / ".obsidian").is_dir():
            return dossier
    defaut = Path(defaut).resolve()
    return defaut if defaut in note.parents else note.parent


def _plat(texte: str) -> str:
    return unicodedata.normalize("NFC", texte).casefold().strip()


def _dans(chemin: Path) -> list[Path]:
    """`chemin` tel quel, ou avec l'extension que le lien n'écrit pas."""
    essais = [chemin, *(chemin.with_name(chemin.name + suffixe) for suffixe in NOTES)] if chemin.name else []
    return [e for e in essais if e.is_file()]


def trouve(lien: Lien, note: Path, racine: Path) -> Path | None:
    """Le fichier que vise le lien (la note elle-même pour « #titre »), ou None."""
    note = Path(note)
    nom = lien.cible.partition("#")[0].strip()
    if not lien.wiki:
        nom = unquote(nom)
    if not nom:
        return note
    try:
        for base in (note.parent, racine):
            if directs := _dans(base / nom.lstrip("/") if lien.wiki or base == racine else base / nom):
                return directs[0]
    except (OSError, ValueError):
        return None
    if not lien.wiki:
        return None
    # [[nom]] ou [[dossier/nom]] : partout dans le coffre ; le plus proche de la racine d'abord, comme Obsidian
    fins = {_plat("/" + nom + suffixe) for suffixe in ("", *NOTES)}
    candidats = []
    for dossier, sous, noms in os.walk(racine):
        sous[:] = [d for d in sous if not d.startswith(".") and d not in IGNORES]
        relatif = "/" + os.path.relpath(dossier, racine).removeprefix(".").strip("/")
        for fichier in noms:
            if any(_plat(f"{relatif}/{fichier}").endswith(fin) for fin in fins):
                candidats.append(Path(dossier) / fichier)
    return min(candidats, key=lambda c: (c.parent != note.parent, len(c.parts), str(c)), default=None)


def _titre(texte: str) -> str:
    """Un titre et son ancre comparés sur leurs lettres seules : « ## 1. Le `sudo` » = « #1.%20Le%20sudo » = « #1-le-sudo »."""
    return re.sub(r"[\W_]+", "", _plat(texte))


def ligne_titre(lien: Lien, lignes: list[str]) -> int | None:
    """La ligne du titre (« #Titre », « #Partie#Titre ») ou du bloc (« #^id ») que vise le lien."""
    ancre = unquote(lien.cible.partition("#")[2]).split("#")[-1].strip()
    if not ancre:
        return None
    if ancre.startswith("^"):
        return next((n for n, ligne in enumerate(lignes) if ligne.rstrip().endswith(" " + ancre)
                     or ligne.strip() == ancre), None)
    code = False
    for n, ligne in enumerate(lignes):
        if ligne.lstrip().startswith(("```", "~~~")):
            code = not code
        elif not code and (m := re.match(r"#{1,6}\s+(.+)", ligne)) and _titre(m.group(1)) == _titre(ancre):
            return n
    return None
