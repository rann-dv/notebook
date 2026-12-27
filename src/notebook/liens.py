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

from .recherche import IGNORES, fichiers_md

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


MAX_INDEX = 50_000              # « nb ~ » : au-delà, on ne tient plus la liste de tout le disque


def index(racine: Path) -> list[tuple[str, Path]]:
    """(« /dossier/fichier » mis à plat, chemin) de tout ce que contient le coffre."""
    trouves = []
    for dossier, sous, noms in os.walk(racine):
        sous[:] = sorted(d for d in sous if not d.startswith(".") and d not in IGNORES)
        relatif = os.path.relpath(dossier, racine)
        prefixe = "/" if relatif == "." else f"/{relatif}/"
        trouves += [(_plat(prefixe + nom), Path(dossier) / nom) for nom in noms if not nom.startswith(".")]
        if len(trouves) >= MAX_INDEX:
            break
    return trouves


def trouve(lien: Lien, note: Path, racine: Path, fichiers: list[tuple[str, Path]] | None = None) -> Path | None:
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
    candidats = [c for plat, c in (index(racine) if fichiers is None else fichiers) if plat.endswith(tuple(fins))]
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


# ── compléter [[ ──────────────────────────────────────────────────────────────────────────────
OUVERT = re.compile(r"\[\[([^\[\]|]*)$")


def _sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte.casefold()) if not unicodedata.combining(c))


def noms(racine: Path) -> list[str]:
    """Ce qu'on écrit entre [[ ]] pour chaque note : son nom, ou son chemin si deux notes portent le même."""
    notes = [c for _, c in index(racine) if c.suffix.lower() in NOTES]
    compte: dict[str, int] = {}
    for c in notes:
        compte[_plat(c.stem)] = compte.get(_plat(c.stem), 0) + 1
    return [c.stem if compte[_plat(c.stem)] == 1 else str(c.relative_to(racine).with_suffix("")) for c in notes]


def propose(tape: str, choix: list[str], limite: int = 6) -> list[str]:
    """Ceux qui contiennent tous les mots tapés, sans tenir compte des accents ; d'abord ceux qui commencent pareil."""
    mots, debut = _sans_accents(tape).split(), _sans_accents(tape).strip()
    retenus = [(c, plat) for c, plat in ((c, _sans_accents(c)) for c in choix) if all(m in plat for m in mots)]
    retenus.sort(key=lambda x: (not x[1].startswith(debut), debut not in x[1], x[1]))
    return [c for c, _ in retenus[:limite]]


def titres(lignes: list[str]) -> list[str]:
    trouves, code = [], False
    for ligne in lignes:
        if ligne.lstrip().startswith(("```", "~~~")):
            code = not code
        elif not code and (m := re.match(r"#{1,6}\s+(.+?)\s*#*$", ligne)):
            # Obsidian écrit le titre sans ce qui casserait le lien
            trouves.append(" ".join(re.sub(r"[\[\]|#^]+", " ", m.group(1)).split()))
    return list(dict.fromkeys(trouves))


# ── qui pointe où ─────────────────────────────────────────────────────────────────────────────
def liens_du_texte(texte: str):
    """(numéro de ligne, lien) hors des blocs de code, frontmatter compris : Obsidian y met aussi des liens."""
    code = False
    for n, ligne in enumerate(texte.splitlines()):
        if ligne.lstrip().startswith(("```", "~~~")):
            code = not code
        elif not code and ("](" in ligne or "[[" in ligne):
            for lien in liens(ligne):
                yield n, lien


def _dernier(lien: Lien) -> str:
    nom = lien.cible.partition("#")[0].strip()
    return _plat((nom if lien.wiki else unquote(nom)).rstrip("/").rpartition("/")[2])


def vers(cible: Path, racine: Path) -> list[tuple[Path, int, Lien, Path]]:
    """(note, ligne, lien, fichier visé) de chaque lien du coffre qui mène à `cible`, ou dans ce dossier."""
    fichiers, cible = index(racine), Path(cible).resolve()
    vises = [c for _, c in fichiers if c.resolve() == cible or cible in c.resolve().parents]
    # seuls les liens qui portent un de ces noms sont suivis pour de vrai : chercher chaque lien du coffre serait long
    portes = {_plat(nom) for c in vises for nom in (c.name, c.stem)}
    reels = {c.resolve() for c in vises}
    trouves = []
    for note in fichiers_md(racine)[0]:
        try:
            texte = note.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for n, lien in liens_du_texte(texte):
            if est_adresse(lien.cible) or _dernier(lien) not in portes:
                continue
            ou = trouve(lien, note, racine, fichiers)
            if ou is not None and ou.resolve() in reels:
                trouves.append((note, n, lien, ou))
    return trouves
