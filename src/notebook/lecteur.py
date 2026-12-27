"""Le lecteur de cours, au design d'Aether (20/12/2026, Divin).

« Logbook devient aussi un lecteur de texte MD, au même design qu'Aether, contrôle total. » Relevé sur Aether lui-même
(profil d'essai, 20/12) : titres précédés d'un ▼ de couleur, code en ligne sur un aplat, citations à barre ┃, tableaux
en │, trait ─ pleine largeur, mini-carte des titres dans la marge gauche, ligne du curseur marquée ▶, barre d'état en
bas (nom, mots, pourcentage, aide). Le widget Markdown de Textual n'a pas été pris : ni ligne curseur, ni pliage, ni
marge — d'où un rendu maison, ligne par ligne (Line API : seules les lignes visibles sont dessinées).

En quittant (q / Échap) : le questionnaire de fin de cours s'il y a des questions (voir cours.py). Édition : plus tard.
"""

from __future__ import annotations

import difflib
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from rich.cells import cell_len
from textual.geometry import Size
from textual.screen import ModalScreen, Screen
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widgets import Static
from textual.widget import Widget

from . import recuperation, tmux
from .edition import Edition
from .fenetres import Fenetres
from .themes import couleur as _t

MARGE = 7            # la mini-carte des titres tient dans les 7 premières colonnes, comme dans Aether
RETRAIT = 9          # le texte commence colonne 9, le ▶ du curseur en 7-8 (Aether)

_TITRE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_TRAIT = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
_PUCE = re.compile(r"^(\s*)([-*+]|\d+[.)])(\s+)(\[[ xX]\]\s+)?(.*)$")
_CASE = re.compile(r"^(\s*(?:>\s?)*(?:[-*+]|\d+[.)])\s+)(\[[ xX]\](?=\s|$))?")
_CLOTURE = re.compile(r"^\s*(```|~~~)")
# en ligne : `code`, **gras**, *italique*, ==surligné==, [[lien|alias]], [texte](url)
_EN_LIGNE = re.compile(
    r"(`[^`]+`|\*\*[^*]+\*\*|__[^_]+__|==[^=]+==|\[\[[^\]]+\]\]|\[[^\]]+\]\([^)]+\)|(?<![\w*])\*[^*\s][^*]*\*(?!\w)|(?<!\w)_[^_\s][^_]*_(?!\w))"
)

# LES COULEURS SONT DES RÔLES DU THÈME (20/12, Divin : « les thèmes sont selon le rôle de chaque élément, c'est comme ça
# que le moteur de thème a été créé »). Relevé au pixel sur Aether en thème Dracula, puis chaque couleur rapportée au
# rôle qui la porte dans la palette Dracula de logbook (themes.py, reprise d'Aether) :
#   titre 1 violet = primary · titre 2 vert = success · titre 3 orange = warning · titre 4+ rose = secondary
#   citations, traits, bordures, cadre du code = muted (le « comment » de Dracula)
#   en-têtes de tableau cyan = accent · code = success sur l'aplat border (#44475a) · ligne du curseur = aplat border
_ROLE_TITRE = {1: "$primary", 2: "$success", 3: "$warning"}
CODE = "$success on $border"


_CALLOUT = re.compile(r"^\[!(\w+)\][+-]?\s*(.*)$")
# type de callout → (icône Nerd Font, rôle du thème)
_CALLOUTS = {
    "note": ("󰋽", "$info"), "info": ("󰋽", "$info"), "abstract": ("󰨸", "$info"), "summary": ("󰨸", "$info"),
    "tip": ("󰌶", "$success"), "hint": ("󰌶", "$success"), "success": ("󰄬", "$success"), "check": ("󰄬", "$success"),
    "question": ("󰘥", "$warning"), "warning": ("󰀪", "$warning"), "caution": ("󰀪", "$warning"),
    "danger": ("󰅚", "$error"), "error": ("󰅚", "$error"), "bug": ("󰃤", "$error"),
    "example": ("󰉹", "$secondary"), "quote": ("󰉾", "$muted"),
}


_COLORES: dict[tuple, list[Text]] = {}


def _colore(code: list[str], langage: str) -> list[Text]:
    """Mémorisé par bloc (texte, langage, thème) : en édition le lecteur se reconstruit à chaque touche, et Pygments
    prenait 80 % des 95 ms d'une reconstruction du plus gros cours (812 lignes). Copies rendues : l'appelant les
    rogne et les colore."""
    from .themes import current

    cle = (tuple(code), langage, current().key)
    if cle not in _COLORES:
        if len(_COLORES) > 500:
            _COLORES.clear()
        _COLORES[cle] = _colore_brut(code, langage)
    return [texte.copy() for texte in _COLORES[cle]]


def _colore_brut(code: list[str], langage: str) -> list[Text]:
    """Coloration syntaxique par RÔLES du thème (pas les couleurs de Pygments) : mots-clés primary, chaînes success,
    nombres warning, fonctions et noms intégrés info, commentaires muted, le reste en texte."""
    try:
        from pygments.lexers import get_lexer_by_name
        from pygments.token import Comment, Keyword, Name, Number, String
        from pygments.util import ClassNotFound
    except ImportError:
        return [Text(ligne, style=_t("$text")) for ligne in code]
    try:
        lexer = get_lexer_by_name(langage) if langage else None
    except ClassNotFound:
        lexer = None
    if lexer is None:
        return [Text(ligne, style=_t("$text")) for ligne in code]
    roles = ((Comment, "$muted"), (String, "$success"), (Number, "$warning"), (Keyword, "$primary"),
             (Name.Function, "$info"), (Name.Builtin, "$info"))
    lignes, courante = [], Text(style=_t("$text"))
    for jeton, valeur in lexer.get_tokens("\n".join(code)):
        style = next((role for famille, role in roles if jeton in famille), "$text")
        for n, bout in enumerate(valeur.split("\n")):
            if n:
                lignes.append(courante)
                courante = Text(style=_t("$text"))
            if bout:
                courante.append(bout, style=_t(style))
    if courante.plain or len(lignes) < len(code):
        lignes.append(courante)
    return lignes[:len(code)] + [Text("") for _ in range(len(code) - len(lignes))]


def _couleur_titre(niveau: int) -> str:
    return _ROLE_TITRE.get(niveau, "$secondary")


def en_ligne(source: str, style: str = "$text") -> Text:
    """Le markdown en ligne d'une phrase en Text Rich. Le gras et l'italique gardent la couleur de base (gras d'une
    citation : gris italique gras, comme dans Aether) ; le code garde son aplat partout."""
    texte = Text(style=_t(style))
    position = 0
    for m in _EN_LIGNE.finditer(source):
        texte.append(source[position:m.start()])
        bout = m.group(0)
        if bout.startswith("`"):
            texte.append(bout[1:-1], style=_t(CODE))
        elif bout.startswith(("**", "__")):
            texte.append(bout[2:-2], style="bold")
        elif bout.startswith("=="):
            texte.append(bout[2:-2], style=_t("$bg on $warning"))
        elif bout.startswith("[["):
            texte.append(bout[2:-2].split("|", 1)[-1], style=_t("underline $info"))
        elif bout.startswith("["):
            texte.append(bout[1:bout.index("]")], style=_t("underline $info"))
        else:
            texte.append(bout[1:-1], style="italic")
        position = m.end()
    texte.append(source[position:])
    return texte


def _decoupe(source: str) -> tuple[str, list[str]]:
    """(frontmatter tel quel, lignes du corps). Le frontmatter ne se lit pas (frontmatter_hidden d'Aether) mais
    l'édition doit le réécrire à l'identique en enregistrant."""
    corps = source
    if source.startswith("---\n"):
        fin = source.find("\n---", 4)
        if fin != -1:
            corps = source[fin + 4:].lstrip("\n")
    return source[:len(source) - len(corps)], corps.splitlines()


def _sans_entete(source: str) -> list[str]:
    """Le frontmatter ne se lit pas (frontmatter_hidden d'Aether). Les commentaires HTML, eux, s'affichent tels quels :
    Aether les montre (le « Lu par logbook » du bloc Progression compris)."""
    return _decoupe(source)[1]


def en_ligne_brut(source: str, style: str = "$text") -> Text:
    """La ligne en cours d'édition : les MÊMES caractères que le fichier (le curseur tombe donc pile sur sa colonne),
    mais mis en forme comme en lecture ; seules les marques (** ` [ ]( ) apparaissent en plus, estompées en muted.
    Ainsi la ligne éditée reste lisible au lieu de devenir une bouillie de symboles (20/12, Divin)."""
    texte = Text(style=_t(style))
    marque = _t("$muted")
    position = 0
    for m in _EN_LIGNE.finditer(source):
        texte.append(source[position:m.start()])
        bout = m.group(0)
        if bout.startswith("`"):
            texte.append("`", style=marque)
            texte.append(bout[1:-1], style=_t(CODE))
            texte.append("`", style=marque)
        elif bout.startswith(("**", "__", "==")):
            texte.append(bout[:2], style=marque)
            texte.append(bout[2:-2], style=_t("$bg on $warning") if bout.startswith("==") else "bold")
            texte.append(bout[-2:], style=marque)
        elif bout.startswith("[["):
            texte.append("[[", style=marque)
            texte.append(bout[2:-2], style=_t("underline $info"))
            texte.append("]]", style=marque)
        elif bout.startswith("["):
            fin = bout.index("]")
            texte.append("[", style=marque)
            texte.append(bout[1:fin], style=_t("underline $info"))
            texte.append(bout[fin:], style=marque)
        else:
            texte.append(bout[0], style=marque)
            texte.append(bout[1:-1], style="italic")
            texte.append(bout[-1], style=marque)
        position = m.end()
    texte.append(source[position:])
    return texte


def _brut_stylise(ligne: str) -> Text:
    """La ligne brute sous le curseur d'édition, avec les couleurs de l'élément qu'elle forme en lecture (titre,
    puce, citation…). Une tabulation compte pour une espace : un caractère du fichier = une colonne à l'écran."""
    s = ligne.replace("\t", " ")
    m = _TITRE.match(s)
    if m:
        k = len(m.group(1))
        return Text.assemble((s[:k], _t("$muted")), en_ligne_brut(s[k:], f"bold {_couleur_titre(k)}"))
    if _TRAIT.match(s) or _CLOTURE.match(s):
        return Text(s, style=_t("$muted"))
    if s.lstrip().startswith(">"):
        k = s.index(">") + 1
        return Text.assemble((s[:k], _t("$border")), en_ligne_brut(s[k:], "italic $muted"))
    p = _PUCE.match(s)
    if p:
        return Text.assemble(
            p.group(1), (p.group(2), _t("$secondary")), p.group(3), (p.group(4) or "", _t("$secondary")),
            en_ligne_brut(p.group(5)),
        )
    return en_ligne_brut(s)


def _suite_liste(avant: str) -> str:
    """Entrée en insertion au bout d'une puce, d'un numéro ou d'une citation : la ligne suivante repart avec la même
    marque (numéro + 1, case vide), comme dans Notion."""
    p = _PUCE.match(avant)
    if p:
        marque = p.group(2)
        if marque[0].isdigit():
            marque = f"{int(marque[:-1]) + 1}{marque[-1]}"
        return p.group(1) + marque + p.group(3) + ("[ ] " if p.group(4) else "")
    q = re.match(r"^\s*>\s?", avant)
    return q.group(0) if q else ""


@dataclass
class Ligne:
    texte: Text
    titre: int = -1       # index du titre si la ligne EST un titre
    section: int = -1     # index du titre sous lequel elle se trouve
    source: int = -1      # ligne du texte (sans frontmatter) d'où elle vient : l'éditeur s'ouvre dessus
    brute: int = -1      # la ligne exacte du fichier, même au milieu d'un bloc ou d'un tableau (pour la souris)


def _aplat_visuel() -> str:
    """Le fond de la sélection : un tiers de primary dans le fond. Le rôle selection sert à la ligne du curseur, trop
    discret ici ; et il faut qu'il se voie aussi sur l'aplat des blocs de code."""
    from textual.color import Color

    from .themes import current

    roles = current().roles()
    return "on " + Color.parse(roles["bg"]).blend(Color.parse(roles["primary"]), 0.38).hex6


class Document:
    """Un fichier ouvert. Deux fenêtres sur le même fichier partagent le même Document, comme les buffers de NeoVim : ce
    qu'on écrit dans l'une est dans l'autre, avec une seule annulation et un seul « modifié »."""

    def __init__(self, chemin: Path) -> None:
        self.chemin = Path(chemin)
        self.module = self.chapitre = None
        self.illisible = False
        try:
            self.source = self.chemin.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as erreur:
            self.source = f"# Fichier illisible\n\n{erreur}"
            self.illisible = True        # ce message ne doit jamais être enregistré à la place du fichier
        self.annule: list[tuple[list[str], int, int]] = []
        self.refait: list[tuple[list[str], int, int]] = []
        self.fin_ligne = self.source.endswith("\n")
        self.jette()

    def jette(self) -> None:
        """Le texte tel qu'il est enregistré."""
        self.entete, self.brut = _decoupe(self.source)
        self.modifie = False
        self.copie_prevue = False        # une copie de secours va s'écrire (recuperation.py)

    def texte(self) -> str:
        """Le fichier tel qu'il sera écrit : frontmatter intact, puis le corps."""
        return self.entete + "\n".join(self.brut) + ("\n" if self.fin_ligne else "")

    def frontmatter(self) -> int:
        """Lignes du fichier cachées avant la première ligne de `brut`."""
        return self.entete.count("\n")


def _du_document(nom: str) -> property:
    return property(lambda self: getattr(self.doc, nom), lambda self, valeur: setattr(self.doc, nom, valeur))


def _colonne_brute(brute: str, affichee: str, x: int) -> int:
    """La colonne du fichier que montre la colonne `x` de l'affichage, où les marques (**, [[ ]], #…) sont cachées et des
    décors (•, ▼, │) ajoutés : on aligne les deux textes au lieu de refaire le rendu à l'envers."""
    if brute == affichee:
        return min(x, len(brute))
    # lettre à lettre : « ß ».upper() ou une autre casse qui change la longueur décalerait tout
    plat = lambda s: "".join(c.lower() if len(c.lower()) == 1 else c for c in s)
    fin = 0
    for a, b, n in difflib.SequenceMatcher(None, plat(brute), plat(affichee), False).get_matching_blocks():
        if n and x < b + n:
            return a + max(x - b, 0) if x >= b or not fin else fin
        fin = a + n if n else fin
    return fin if fin else len(brute)


class Lecture(Edition, ScrollView, can_focus=True):
    """Le texte du cours. K haut, L bas (touches de NeoVim de Divin), Entrée plie le titre sous le curseur."""

    BINDINGS = [
        Binding("k,up", "bouge(-1)", "Haut", show=False),
        Binding("l,down", "bouge(1)", "Bas", show=False),
        Binding("ctrl+u,pageup", "demi(-1)", "Demi-page haut", show=False),
        # pas Espace : c'est le menu which-key de l'app (Espace u : réglages d'affichage du lecteur)
        Binding("ctrl+d,pagedown", "demi(1)", "Demi-page bas", show=False),
        Binding("g,home", "extremite(0)", "Début", show=False),
        Binding("G,shift+g,end", "extremite(1)", "Fin", show=False),
        Binding("enter,tab", "plie", "Plier le titre"),
        Binding("K,shift+k", "titre(-1)", "Titre précédent", show=False),
        Binding("L,shift+l", "titre(1)", "Titre suivant", show=False),
    ]

    DEFAULT_CSS = """
    Lecture { height: 1fr; background: $lb-bg; }
    """

    # le texte et son annulation sont au document, partagés entre les fenêtres qui le montrent
    entete, brut, fin_ligne = _du_document("entete"), _du_document("brut"), _du_document("fin_ligne")
    modifie, _annule, _refait = _du_document("modifie"), _du_document("annule"), _du_document("refait")
    def __init__(self, doc: Document, depart: int | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self._regle_affichage()
        self._neuf(doc, depart)

    def _neuf(self, doc: Document, depart: int | None) -> None:
        self.doc = doc
        self._premier_affichage = True
        self.depart = depart             # ouvert depuis la recherche : le curseur va sur la ligne trouvée
        self._premier = True
        # LECTURE / ÉDITION / INSERTION (20/12, Divin) : l'édition se fait SUR le rendu du lecteur ; seule la ligne
        # sous le curseur montre ses marques markdown, tout le reste (tableaux, blocs de code…) reste rendu
        self.mode = "lecture"
        self.ligne_ed, self.col_ed = 0, 0
        self._pos: tuple[int, int] | None = None      # (ligne affichée, colonne) du curseur d'édition
        self._clic: tuple = (0.0, -1, -1, None)       # le dernier clic : quand, où, ce qu'il visait
        self._appui: tuple | None = None              # bouton de la souris enfoncé : où
        self._de_lecture = False                      # sélection à la souris commencée en LECTURE
        self._neuf_edition()
        self._dernier_j = 0.0
        # Recherche dans le cours, comme Aether (/ ? Ctrl+F) : None, ou {texte, sens, fixee, resultats, rang}
        self.recherche: dict | None = None
        self.plies: set[int] = set()
        self.lignes: list[Ligne] = []
        self.titres: list[tuple[int, str]] = []      # (niveau, texte) de chaque titre, dans l'ordre
        self.curseur = 0
        self._largeur = 0
        self._vu: list[str] = []         # le texte de la dernière construction : dit si une autre fenêtre l'a changé

    def charge(self, doc: Document, depart: int | None = None) -> None:
        """Montre un autre fichier dans cette fenêtre."""
        self._neuf(doc, depart)
        self.scroll_to(y=0, animate=False)
        self._construit()

    def _copie(self) -> Lecture:
        """La fenêtre qu'ouvre une découpe : même fichier, même endroit (NeoVim)."""
        nouvelle = Lecture(self.doc, self.ligne_fichier())
        nouvelle.plies = set(self.plies)
        if self.mode != "lecture":
            nouvelle.mode, nouvelle.ligne_ed, nouvelle.col_ed = "edition", self.ligne_ed, self.col_ed
        return nouvelle

    def ligne_fichier(self) -> int | None:
        """La ligne du curseur, dans le fichier."""
        source = self._ici()[0]
        return source + self.doc.frontmatter() if self.lignes and source >= 0 else None

    def _regle_affichage(self) -> None:
        # posé en ligne : le CSS d'un widget perd contre celui de l'app. Sans ça, la barre verticale mangeait deux
        # colonnes et une barre horizontale parasite apparaissait au-dessus de la barre d'état
        self.styles.overflow_x = "hidden"
        # pas de barre à droite (20/12, Divin : « retire la barre de progression à droite ») : le pourcentage de la
        # barre d'état et la mini-carte des titres disent déjà où on en est
        self.styles.scrollbar_size_vertical = 0

    # ── construction ───────────────────────────────────────────────────────────────────────────
    def on_resize(self) -> None:
        if self._utile() == self._largeur and self.lignes:
            self._place(self.curseur)        # la hauteur seule a changé (découpe) : le curseur reste visible
            return
        source = self._ici()[0]
        self._construit()
        if self.mode == "lecture" and source >= 0 and not self._premier_affichage:
            # une autre largeur change le nombre de lignes : on reste sur le même passage, pas sur le même numéro
            self.curseur = self._rang_de(source)
        self._premier_affichage = False
        self._place(self.curseur)

    def _rang_de(self, source: int) -> int:
        return max((n for n, l in enumerate(self.lignes) if 0 <= l.source <= source), default=0)

    def liens_ici(self) -> list:
        """Les liens de la ligne du curseur ; en écriture, celui où est le curseur s'il y en a un."""
        from .liens import liens

        if not self.lignes:
            return []
        if self.mode != "lecture":
            trouves = liens(self.brut[self.ligne_ed]) if self.ligne_ed < len(self.brut) else []
            return [l for l in trouves if l.debut <= self.col_ed < l.fin] or trouves
        ligne = self.lignes[min(self.curseur, len(self.lignes) - 1)]
        if not 0 <= ligne.source < len(self.brut) or not ligne.texte.plain.strip():
            return []
        if _CLOTURE.match(self.brut[ligne.source]):
            return []                    # un bloc de code
        # un paragraphe coupé en plusieurs lignes, ou un tableau dont toutes les rangées renvoient à la première : les
        # liens qu'on VOIT sur cette ligne d'abord, sinon ceux de tout le morceau
        fin = next((l.source for l in self.lignes[self.curseur:] if l.source > ligne.source), len(self.brut))
        trouves = [l for brute in self.brut[ligne.source:fin] for l in liens(brute)]
        plat = ligne.texte.plain.casefold()
        return [l for l in trouves if l.texte.casefold() in plat] or trouves

    def suis(self) -> None:
        """Une autre fenêtre a changé le texte de ce document : le redessiner sans que le passage lu ne bouge."""
        avant, apres = self._vu, self.brut
        if avant == apres:
            return
        debut = next((n for n, (a, b) in enumerate(zip(avant, apres)) if a != b), min(len(avant), len(apres)))
        ecart = len(apres) - len(avant)

        def glisse(n: int) -> int:
            if n > debut or (n == debut and ecart > 0 and n < len(avant) and apres[n + ecart] == avant[n]):
                return max(debut, n + ecart)
            return n

        air = self.curseur - self.scroll_offset.y
        if self.mode == "lecture":
            source = glisse(self._ici()[0])
            self._construit()
            self.curseur = self._rang_de(source)
        else:
            self.ligne_ed = glisse(self.ligne_ed)
            if self.mode == "visuel":
                self._sors_visuel()          # la sélection ne veut plus rien dire dans un texte changé d'ailleurs
            self._borne()
            self._construit()
        self.scroll_to(y=max(0, self.curseur - air), animate=False)
        self.refresh()

    def _utile(self) -> int:
        """Largeur réellement dessinable : sans la barre de défilement verticale."""
        return self.scrollable_content_region.width or self.size.width

    def _reglage(self, nom: str) -> bool:
        """Un réglage d'affichage du lecteur (~/.config/logbook/panneaux), vrai par défaut."""
        return self.app.module_panels.get(nom, True) if hasattr(self.app, "module_panels") else True

    def _carte_a_gauche(self) -> bool:
        return self._reglage("reader_map_left")

    def action_tableaux_style(self) -> None:
        """Espace u s : tableaux façon Aether (│ ┼, en-têtes accent) ou façon Tsuzuri (quadrillés ┌┬┐ ├┼┤ └┴┘, en-têtes
        primary), 20/12, Divin ; retenu."""
        from .themes import save_panels

        panneaux = self.app.module_panels
        panneaux["reader_tables_aether"] = not panneaux.get("reader_tables_aether", True)
        save_panels(panneaux)
        self._construit()
        self.app.notify("Tableaux façon " + ("Aether." if panneaux["reader_tables_aether"] else "Tsuzuri."), timeout=2)

    def action_tableaux_largeur(self) -> None:
        """t : tableaux sur toute la largeur ou à la largeur de leur contenu (20/12, Divin), retenu."""
        from .themes import save_panels

        panneaux = self.app.module_panels
        panneaux["reader_full_tables"] = not panneaux.get("reader_full_tables", True)
        save_panels(panneaux)
        self._construit()
        self.app.notify("Tableaux : " + ("toute la largeur." if panneaux["reader_full_tables"] else "largeur du contenu."), timeout=2)

    def _colonne(self) -> tuple[int, int]:
        """(retrait, largeur) de la colonne de texte : 9 colonnes de marge de chaque côté."""
        # même marge à droite qu'à gauche (20/12, Divin) : le texte s'arrête à RETRAIT colonnes du bord ; une
        # mini-carte à droite se loge dans cette marge
        return RETRAIT, max(20, self._utile() - 2 * RETRAIT)

    def action_carte_cote(self) -> None:
        """c : la mini-carte des titres passe de gauche à droite et inversement (20/12, Divin), retenu d'un
        lancement à l'autre avec les autres réglages d'affichage (~/.config/logbook/panneaux)."""
        from .themes import save_panels

        panneaux = self.app.module_panels
        panneaux["reader_map_left"] = not panneaux.get("reader_map_left", True)
        save_panels(panneaux)
        self._construit()

    def _construit(self) -> None:
        self._largeur = self._utile()
        retrait, largeur = self._colonne()
        console = self.app.console
        lignes: list[Ligne] = []
        titres: list[tuple[int, str]] = []
        section = -1
        cache_niveau = None          # niveau d'un titre plié : on saute jusqu'au titre de niveau égal ou supérieur
        edite = self.mode != "lecture"
        plies = set() if edite else self.plies       # en édition tout est déplié : le curseur passe partout
        actif: list[tuple[int, int] | None] = [None]

        rangee: list[int | None] = [None]      # dans un bloc, la ligne exacte
        origine = [0]           # ligne brute en cours : un bloc (code, tableau, citation) renvoie à sa première ligne

        def ajoute(texte: Text, **champs) -> None:
            champs.setdefault("source", origine[0])
            champs.setdefault("brute", origine[0] if rangee[0] is None else rangee[0])
            lignes.append(Ligne(texte, section=section, **champs))

        selection = self._selection()
        aplat = _aplat_visuel() if selection else ""

        def a_nu(n: int) -> bool:
            """La ligne du curseur et les lignes sélectionnées montrent leurs marques : on voit ce qu'on prend."""
            return edite and (n == self.ligne_ed or n in selection)

        def nue(n: int) -> Text:
            texte = _brut_stylise(brut[n])
            if n in selection:
                if not texte.plain:
                    return Text(" ", style=aplat)          # une ligne vide sélectionnée se voit quand même
                texte.stylize(aplat, *selection[n])
            return texte

        def emet_actif(texte: Text, **champs) -> None:
            """La ligne éditée, coupée net à la largeur (pas aux mots) : la colonne du curseur se calcule alors
            sans ambiguïté, une ligne de fichier = des tranches de largeur fixe."""
            n = len(texte.plain)
            morceaux = list(texte.divide(range(largeur, n, largeur))) if n > largeur else [texte]
            ici = origine[0] == self.ligne_ed
            sous, x = divmod(self.col_ed, largeur) if ici else (-1, 0)
            while len(morceaux) <= sous:
                morceaux.append(Text(""))
            for k, morceau in enumerate(morceaux):
                ajoute(morceau, **(champs if k == 0 else {}))
                if k == sous:
                    actif[0] = (len(lignes) - 1, x)

        def repere(x: int) -> None:
            actif[0] = (len(lignes) - 1, x)

        def enveloppe(texte: Text, largeur_ligne: int, tete: Text | None = None, suite: Text | None = None) -> None:
            for n, morceau in enumerate(texte.wrap(console, max(10, largeur_ligne))):
                ajoute(Text.assemble((tete if n == 0 else suite) or Text(""), morceau))

        # Aether rend le fichier ligne à ligne : pas de paragraphes fusionnés, les lignes vides gardées telles quelles
        i, brut = 0, self.brut
        while i < len(brut):
            ligne = brut[i]
            origine[0], rangee[0] = i, None
            if a_nu(i) and not _CLOTURE.match(ligne) and not ligne.lstrip().startswith("|"):
                # la ligne éditée (hors tableau et bloc de code, qui la dessinent chez eux) : brute mais colorée
                m = _TITRE.match(ligne)
                if m:
                    titres.append((len(m.group(1)), m.group(2)))
                    section = len(titres) - 1
                emet_actif(nue(i), **({"titre": section} if m else {}))
                i += 1
                continue
            m = _TITRE.match(ligne)
            if m:
                niveau = len(m.group(1))
                if cache_niveau is not None and niveau <= cache_niveau:
                    cache_niveau = None
                index = len(titres)
                titres.append((niveau, m.group(2)))
                i += 1
                if cache_niveau is not None:
                    continue
                section = index
                plie = index in plies
                role = _couleur_titre(niveau)
                # ▼ jusqu'au titre 3, › au-delà ; le titre 1 en capitales (Aether)
                marque = "▶ " if plie else ("▼ " if niveau <= 3 else "› ")
                titre = m.group(2).upper() if niveau == 1 else m.group(2)
                texte = Text.assemble((marque, _t(role)), en_ligne(titre, f"bold {role}"), (" …" if plie else "", _t("$muted")))
                for n, morceau in enumerate(texte.wrap(console, largeur)):
                    lignes.append(Ligne(morceau if n == 0 else Text.assemble("  ", morceau), titre=index if n == 0 else -1,
                                        section=index, source=i - 1, brute=i - 1))
                if plie:
                    cache_niveau = niveau
                continue
            if cache_niveau is not None:
                i += 1
                continue
            if not ligne.strip():
                ajoute(Text(""))
                i += 1
                continue
            if _CLOTURE.match(ligne):
                # bloc de code façon Tsuzuri (20/12, Divin) : « ▾ langage · n lignes » en muted italique, puis un cadre
                # arrondi ╭─╮ en border, le code coloré par rôle ; une ligne trop longue finit par …
                langage = _CLOTURE.match(ligne).group(0).strip()
                langage = ligne.strip()[len(langage):].strip() or ""
                debut = i
                i += 1
                code = []
                while i < len(brut) and not _CLOTURE.match(brut[i]):
                    code.append(brut[i].replace("\t", "    "))
                    i += 1
                cloture = i
                i += 1
                # cadre PLEIN (20/12, Divin) : l'aplat element, un cran plus clair que le fond, sous tout le bloc, bords
                # compris ; le code garde ses couleurs de rôles, posées sur cet aplat
                bord = _t("$border on $element")
                fond = _t("on $element")
                nombre = len(code)
                if a_nu(debut):
                    emet_actif(nue(debut))       # ```langage, à la place de l'en-tête
                else:
                    ajoute(Text(f"▾ {langage or 'code'} · {nombre} ligne{'s' if nombre > 1 else ''}", style=_t("italic $muted")))
                interieur = largeur - 4
                ajoute(Text("╭" + "─" * (largeur - 2) + "╮", style=bord))
                for k, texte_code in enumerate(_colore(code, langage)):
                    if len(texte_code.plain) > interieur:
                        texte_code.truncate(interieur - 1)
                        texte_code.append("…", style=_t("$muted"))
                    texte_code.truncate(interieur, pad=True)
                    texte_code.stylize(fond)
                    if debut + 1 + k in selection:
                        a, z = (len(brut[debut + 1 + k][:c].replace("\t", "    ")) for c in selection[debut + 1 + k])
                        texte_code.stylize(aplat, a, max(z, a + 1))
                    rangee[0] = debut + 1 + k
                    ajoute(Text.assemble(("│ ", bord), texte_code, (" │", bord)))
                    if edite and self.ligne_ed == debut + 1 + k:
                        # le code se lit déjà brut : le curseur se pose dans le cadre, sans rien changer à l'affichage
                        x = len(brut[debut + 1 + k][:self.col_ed].replace("\t", "    "))
                        repere(2 + min(x, interieur - 1))
                if a_nu(cloture) and cloture < len(brut):
                    origine[0], rangee[0] = cloture, None
                    emet_actif(nue(cloture))     # ``` de fin, à la place du bas du cadre
                else:
                    rangee[0] = min(cloture, len(brut) - 1)
                    ajoute(Text("╰" + "─" * (largeur - 2) + "╯", style=bord))
                continue
            if _TRAIT.match(ligne):
                ajoute(Text("─" * largeur, style=_t("$muted")))
                i += 1
                continue
            if ligne.lstrip().startswith("|"):
                debut = i
                table = []
                while i < len(brut) and brut[i].lstrip().startswith("|"):
                    table.append(brut[i].strip().strip("|"))
                    i += 1
                rang_actif = self.ligne_ed - debut if edite and debut <= self.ligne_ed < i else None

                def marque(rang: int, x) -> None:
                    """Une rangée sélectionnée : les colonnes prises si elle est seule, sinon la rangée entière."""
                    lignes[-1].brute = debut + rang
                    if debut + rang in selection:
                        a, z = selection[debut + rang]
                        bornes = (x(a), x(max(z - 1, a)) + 1) if len(selection) == 1 else (0, None)
                        lignes[-1].texte.stylize(aplat, *bornes)

                self._table(table, largeur, ajoute, brut[debut:i], rang_actif, repere, marque)
                continue
            if ligne.lstrip().startswith(">"):
                # citation façon Tsuzuri : ▎ sur CHAQUE ligne, coupures comprises, texte muted italique. Un callout
                # (> [!note] Titre) : ▎ et « icône Type » en gras dans la couleur de son type, puis le titre, puis le texte
                bloc, debut = [], i
                while i < len(brut) and brut[i].lstrip().startswith(">") and not (a_nu(i) and bloc):
                    bloc.append(re.sub(r"^\s*>\s?", "", brut[i]))
                    i += 1
                appel = _CALLOUT.match(bloc[0])
                if appel:
                    sorte = appel.group(1).lower()
                    icone, role = _CALLOUTS.get(sorte, ("󰋽", "$info"))
                    barre = Text("▎ ", style=_t(role))
                    ajoute(Text.assemble(barre, (f"{icone} {sorte.capitalize()}", _t(f"bold {role}"))))
                    if appel.group(2).strip():
                        enveloppe(en_ligne(" " + appel.group(2).strip(), "bold $text"), largeur - 2, barre, barre)
                    corps, style = bloc[1:], "$text"
                else:
                    barre = Text("▎ ", style=_t("$border"))
                    corps, style = bloc, "italic $muted"
                for rangee[0], morceau in enumerate(corps, debut + len(bloc) - len(corps)):
                    if morceau.strip():
                        enveloppe(en_ligne(morceau, style), largeur - 2, barre, barre)
                    else:
                        ajoute(barre.copy())
                continue
            p = _PUCE.match(ligne)
            if p:
                decalage = Text(" " * len(p.group(1).replace("\t", "    ")))
                # l'espacement du fichier entre la marque et le texte est gardé tel quel, comme Aether
                # (« *   texte » donne « •   texte », pas « • texte ») ; la suite d'une ligne coupée s'aligne sur le texte
                espace = p.group(3).replace("\t", "    ")
                if p.group(4):
                    # case à cocher : [ ] / [x] en rose (secondary), sans la puce, le libellé en texte
                    marque = Text(p.group(4).strip()[:3] + " ", style=_t("$secondary"))
                elif p.group(2)[0].isdigit():
                    # numéro de liste : même couleur que les puces (20/12, Divin : « pas blanc »)
                    marque = Text.assemble((p.group(2), _t("$secondary")), espace)
                else:
                    marque = Text.assemble(("•", _t("$secondary")), espace)
                tete = Text.assemble(decalage, marque)
                enveloppe(en_ligne(p.group(5)), largeur - len(tete.plain), tete, Text(" " * len(tete.plain)))
                i += 1
                continue
            enveloppe(en_ligne(ligne.strip()), largeur)
            i += 1
        while lignes and not lignes[-1].texte.plain.strip() and not (actif[0] and actif[0][0] >= len(lignes) - 1):
            lignes.pop()
        self.lignes, self.titres = lignes, titres
        self._retrait = retrait
        self._largeur_col = largeur
        self.curseur = min(self.curseur, max(0, len(lignes) - 1))
        if edite:
            if actif[0] is None and lignes:
                # filet : ligne non dessinée (tableau sans rangée…) → la première qui vient d'elle ou d'après
                rang = next((n for n, l in enumerate(lignes) if l.source >= self.ligne_ed), len(lignes) - 1)
                actif[0] = (rang, 0)
            self._pos = actif[0]
            if self._pos:
                self.curseur = self._pos[0]
        if self._premier:
            # à l'ouverture, le curseur sur le premier titre (Aether), pas sur le nom du fichier ; ouvert depuis la
            # recherche, sur la ligne trouvée
            self._premier = False
            cible = self.depart
            if cible is not None:
                if not edite:
                    self.curseur = self._rang_de(cible - self.doc.frontmatter())
                self.call_after_refresh(self._place, self.curseur)
            else:
                self.curseur = next((n for n, l in enumerate(lignes) if l.titre >= 0), 0)
        self._vu = list(self.brut)
        self.virtual_size = Size(self._largeur, len(lignes))
        self.refresh()
        self.screen.etat()

    def _table(self, table: list[str], largeur: int, ajoute, bruts=None, actif=None, repere=None,
               marque=None) -> None:
        """Tableau d'Aether : │ sur les deux bords, une espace de chaque côté des cellules, │──┼──│ sous l'en-tête,
        en-têtes en gras couleur accent, bordures en muted."""
        rangs = [[c.strip() for c in rang.split("|")] for rang in table]
        separateur = [n for n, r in enumerate(rangs) if r and all(re.fullmatch(r":?-{2,}:?", c) for c in r if c)]
        index_texte = [n for n in range(len(rangs)) if n not in separateur]
        rangs_texte = [rangs[n] for n in index_texte]
        if not rangs_texte:
            return
        # rangée éditée : ses cellules en brut (marques visibles), le tableau garde sa forme autour (20/12, Divin)
        actif_texte = index_texte.index(actif) if actif in index_texte else None
        separateur_actif = actif is not None and actif in separateur
        entete = bool(separateur) and separateur[0] == 1
        colonnes = max(len(r) for r in rangs_texte)
        aether = self._reglage("reader_tables_aether")
        cellules = []
        for n, r in enumerate(rangs_texte):
            style = ("bold $accent" if aether else "bold $primary") if entete and n == 0 else "$text"
            rendu = en_ligne_brut if n == actif_texte else en_ligne
            cellules.append([rendu(r[c], style) if c < len(r) else Text("") for c in range(colonnes)])
        largeurs = [max(len(rang[c].plain) for rang in cellules) for c in range(colonnes)]
        # trop large : on rogne les colonnes les plus larges jusqu'à ce que ça tienne
        while sum(largeurs) + 3 * colonnes + 1 > largeur and max(largeurs) > 6:
            largeurs[largeurs.index(max(largeurs))] -= 1
        # trop étroit : toute la largeur, d'une marge à l'autre (20/12, Divin) ; la place en plus est répartie en
        # proportion de chaque colonne, le reste de la division aux premières
        reste = largeur - (sum(largeurs) + 3 * colonnes + 1)
        if reste > 0 and self._reglage("reader_full_tables"):
            total = sum(largeurs) or 1
            ajouts = [reste * w // total for w in largeurs]
            for c in range(reste - sum(ajouts)):
                ajouts[c % colonnes] += 1
            largeurs = [w + a for w, a in zip(largeurs, ajouts)]
        def x_curseur(col: int | None = None) -> int:
            """Colonne à l'écran du curseur posé dans la rangée brute « | a | b | » : la cellule où il tombe, puis
            son décalage dans le texte de la cellule."""
            ligne, col = bruts[actif], self.col_ed if col is None else col
            tuyaux = [k for k, car in enumerate(ligne) if car == "|"]
            c = min(sum(1 for t in tuyaux[1:] if t < col), colonnes - 1)
            debut = tuyaux[c] + 1 if c < len(tuyaux) else len(ligne)
            reste = ligne[debut:]
            debut += len(reste) - len(reste.lstrip())
            cellule = rangs[actif][c] if c < len(rangs[actif]) else ""
            decalage = max(0, min(col - debut, len(cellule), largeurs[c]))
            return 1 + sum(w + 3 for w in largeurs[:c]) + 1 + decalage

        def separateur_brut() -> None:
            ajoute(Text(bruts[actif].replace("\t", " "), style=_t("$muted")))
            repere(min(self.col_ed, len(bruts[actif])))

        if not aether:
            # Tsuzuri : quadrillé, un trait entre chaque rangée, bordures en border
            bord = _t("$border")
            trait = lambda g, m, d: Text(g + m.join("─" * (w + 2) for w in largeurs) + d, style=bord)
            ajoute(trait("┌", "┬", "┐"))
            for n, rang in enumerate(cellules):
                ligne = Text("│", style=bord)
                for c, cellule in enumerate(rang):
                    cellule = cellule.copy()
                    cellule.truncate(largeurs[c], overflow="ellipsis", pad=True)
                    ligne.append(" ")
                    ligne.append_text(cellule)
                    ligne.append(" ")
                    ligne.append("│", style=bord)
                ajoute(ligne)
                if marque:
                    marque(index_texte[n], x_curseur)
                if n == actif_texte:
                    repere(x_curseur())
                if n == 0 and separateur_actif:
                    separateur_brut()
                elif n < len(cellules) - 1:
                    ajoute(trait("├", "┼", "┤"))
            ajoute(trait("└", "┴", "┘"))
            return
        bord = _t("$muted")
        for n, rang in enumerate(cellules):
            ligne = Text("│", style=bord)
            for c, cellule in enumerate(rang):
                cellule = cellule.copy()
                cellule.truncate(largeurs[c], overflow="ellipsis", pad=True)
                ligne.append(" ")
                ligne.append_text(cellule)
                ligne.append(" ")
                ligne.append("│", style=bord)
            ajoute(ligne)
            if marque:
                marque(index_texte[n], x_curseur)
            if n == actif_texte:
                repere(x_curseur())
            if n == 0 and entete:
                if separateur_actif:
                    separateur_brut()
                else:
                    ajoute(Text("│" + "┼".join("─" * (w + 2) for w in largeurs) + "│", style=bord))

    # ── dessin ─────────────────────────────────────────────────────────────────────────────────
    def _carte(self, hauteur: int) -> dict[int, Text]:
        """La mini-carte des titres dans la marge, centrée verticalement ; le titre de la section du curseur en
        trait épais et en couleur (Aether : ━━━ pour la section en cours, ── pour les autres)."""
        if not self.titres:
            return {}

        titres = list(enumerate(self.titres))
        if len(titres) > hauteur - 2:
            pas = len(titres) / (hauteur - 2)
            titres = [titres[int(n * pas)] for n in range(hauteur - 2)]
        haut = max(0, (hauteur - len(titres)) // 2)
        actuel = self.lignes[self.curseur].section if self.lignes else -1
        carte = {}
        for rang, (index, _) in enumerate(titres):
            # traits uniformes, comme Aether : ━━━ pour la section du curseur, ── pour toutes les autres (essai de
            # longueurs selon le niveau refusé par Divin le 20/12)
            if index == actuel:
                carte[haut + rang] = Text(" ━━━", style=_t("$primary"))
            else:
                carte[haut + rang] = Text(" ──", style=_t("$muted"))
        return carte

    def render_line(self, y: int) -> Strip:
        largeur = self._utile()
        fond = Style.parse(_t("on $bg"))
        if not self.lignes:
            return Strip([Segment(" " * largeur, fond)], largeur)
        if y == 0 or not hasattr(self, "_carte_cache") or self._carte_cache[0] != (self.curseur, self.size.height):
            self._carte_cache = ((self.curseur, self.size.height), self._carte(self.size.height))
        index = self.scroll_offset.y + y
        ligne = Text(style=_t("$text on $bg"), end="")
        marge = self._carte_cache[1].get(y, Text(""))
        marge = marge.copy()
        marge.truncate(MARGE, pad=True)
        a_gauche = self._carte_a_gauche()
        ligne.append_text(marge if a_gauche else Text(" " * MARGE))
        if index < len(self.lignes):
            contenu = self.lignes[index].texte.copy()
            if index == self.curseur and getattr(self.screen, "lecture", self) is not self:
                # une fenêtre où l'on n'est pas : juste un repère discret, sinon on ne sait plus où l'on écrit
                contenu = Text.assemble(("▶ ", _t("$muted")), contenu)
            elif index == self.curseur and self.mode != "lecture":
                # en ÉDITION / INSERTION, pas de ligne du curseur : seul le curseur, comme dans Aether (20/12, Divin)
                contenu = Text.assemble("  ", contenu)
                if self._pos and self._pos[0] == index:
                    contenu.truncate(max(len(contenu.plain), 2 + self._pos[1] + 1), pad=True)
                    x = 2 + self._pos[1]
                    contenu.stylize(_t("$bg on $success" if self.mode == "insertion" else "$bg on $text"), x, x + 1)
            elif index == self.curseur:
                # ligne du curseur d'Aether : ▶ orange (warning), aplat border du ▶ jusqu'au bord
                contenu = Text.assemble(("▶ ", _t("$warning")), contenu)
                # l'aplat s'arrête à la marge droite, comme le texte (20/12, Divin), pas au bord de la fenêtre
                contenu.truncate(largeur - MARGE - RETRAIT, pad=True)
                # rôle selection, pas border : border sert aux traits et peut être clair (Tokyo Night)
                contenu.stylize(_t("on $selection"))
                if self.mode != "lecture" and self._pos and self._pos[0] == index:
                    # le curseur d'édition : bloc en ÉDITION, vert en INSERTION (le curseur du terminal reste caché)
                    x = 2 + self._pos[1]
                    contenu.stylize(_t("$bg on $success" if self.mode == "insertion" else "$bg on $text"), x, x + 1)
            else:
                contenu = Text.assemble("  ", contenu)
            if not a_gauche:
                contenu.truncate(largeur - MARGE - RETRAIT, pad=True)    # le contenu s'arrête à la marge droite
            ligne.append_text(contenu)
        if not a_gauche:
            ligne.truncate(largeur - MARGE, pad=True)
            ligne.append_text(marge)
        ligne.truncate(largeur, pad=True)
        segments = list(ligne.render(self.app.console))
        return Strip(segments, largeur).apply_style(fond)

    # ── déplacements ───────────────────────────────────────────────────────────────────────────
    def _place(self, cible: int) -> None:
        if not self.lignes:
            return
        self.curseur = min(max(cible, 0), len(self.lignes) - 1)
        hauteur = self.size.height
        haut = self.scroll_offset.y
        # le curseur garde trois lignes d'air au-dessus et au-dessous, comme scrolloff dans NeoVim
        if self.curseur < haut + 3:
            self.scroll_to(y=max(0, self.curseur - 3), animate=False)
        elif self.curseur > haut + hauteur - 4:
            self.scroll_to(y=self.curseur - hauteur + 4, animate=False)
        self.refresh()
        self.screen.etat()

    def action_bouge(self, pas: int) -> None:
        self._place(self.curseur + pas)

    def action_demi(self, sens: int) -> None:
        self._place(self.curseur + sens * max(1, self.size.height // 2))

    def action_extremite(self, fin: int) -> None:
        self._place(len(self.lignes) - 1 if fin else 0)

    def action_titre(self, sens: int) -> None:
        rangs = [n for n, l in enumerate(self.lignes) if l.titre >= 0]
        suivants = [n for n in rangs if (n > self.curseur if sens > 0 else n < self.curseur)]
        if suivants:
            self._place(suivants[0] if sens > 0 else suivants[-1])

    def action_plie(self) -> None:
        if not self.lignes:
            return
        titre = self.lignes[self.curseur].titre
        if titre < 0:
            titre = self.lignes[self.curseur].section
        if titre < 0:
            return
        self.plies ^= {titre}
        self._construit()
        self._place(next((n for n, l in enumerate(self.lignes) if l.titre == titre), self.curseur))

    # ── édition ────────────────────────────────────────────────────────────────────────────────
    # Touches de Divin (sa config NeoVim) : J gauche, K haut, L bas, M droite. ÉDITION = le NORMAL de vim (déplacer,
    # supprimer, coller), INSERTION = écrire ; Échap remonte d'un cran : insertion → édition → lecture.

    def texte(self) -> str:
        return self.doc.texte()

    def entre_edition(self) -> None:
        if not self.brut:
            self.brut = [""]
        source = self.lignes[self.curseur].source if self.lignes else 0
        self.ligne_ed = min(max(source, 0), len(self.brut) - 1)
        ligne = self.brut[self.ligne_ed]
        self.col_ed = len(ligne) - len(ligne.lstrip())
        self.mode = "edition"
        self._reconstruit()

    def sors_edition(self) -> None:
        self.mode = "lecture"
        self._neuf_edition()
        self._pos = None
        self._construit()
        rang = max((n for n, l in enumerate(self.lignes) if 0 <= l.source <= self.ligne_ed), default=0)
        self._place(rang)

    def _reconstruit(self) -> None:
        self._construit()
        self._place(self.curseur)

    def coche(self, n: int) -> bool:
        """Coche ou décoche la tâche de la ligne `n` ; en écriture, une simple puce devient une tâche."""
        m = _CASE.match(self.brut[n]) if 0 <= n < len(self.brut) else None
        if not m or not (m.group(2) or self.mode != "lecture"):
            return False
        self._instantane()
        reste = self.brut[n][m.end():]
        if m.group(2):
            nouvelle = "[ ]" if m.group(2) != "[ ]" else "[x]"
        else:
            nouvelle = "[ ] "
            if n == self.ligne_ed and self.col_ed >= m.end():
                self.col_ed += len(nouvelle)
        self.brut[n] = m.group(1) + nouvelle + reste
        self._touche_change()
        self._reconstruit()
        self.screen.propage(self)
        return True

    def _instantane(self) -> None:
        """Point d'annulation (u) : avant chaque commande qui modifie, et une fois par passage en insertion."""
        self._annule.append((list(self.brut), self.ligne_ed, self.col_ed))
        del self._annule[:-200]
        self._refait.clear()

    def _touche_change(self) -> None:
        self.modifie = True

    def _borne(self) -> None:
        self.ligne_ed = min(max(self.ligne_ed, 0), len(self.brut) - 1)
        fin = len(self.brut[self.ligne_ed])
        self.col_ed = min(max(self.col_ed, 0), fin if self.mode == "insertion" else max(fin - 1, 0))

    def _annuler(self, depuis: list, vers: list) -> None:
        if not depuis:
            self.app.notify("Rien à " + ("annuler." if depuis is self._annule else "refaire."), timeout=2)
            return
        vers.append((list(self.brut), self.ligne_ed, self.col_ed))
        self.brut, self.ligne_ed, self.col_ed = depuis.pop()
        self.modifie = True

    def _touche_insertion(self, touche: str, car: str | None) -> bool:
        from .ui import JK_DELAY

        b = self.brut
        ligne = b[self.ligne_ed]
        if touche == "escape" or (car == "k" and self._dernier_j and time.monotonic() - self._dernier_j < JK_DELAY):
            if car == "k":
                # jk comme dans la saisie de logbook : le j qui vient d'être écrit s'efface
                b[self.ligne_ed] = ligne[:self.col_ed - 1] + ligne[self.col_ed:]
                self.col_ed -= 1
            self._dernier_j = 0.0
            self.mode = "edition"
            self.col_ed -= 1
            return True
        self._dernier_j = time.monotonic() if car == "j" else 0.0
        if touche == "enter":
            avant, apres = ligne[:self.col_ed], ligne[self.col_ed:]
            puce = _PUCE.match(avant)
            if puce and not puce.group(5).strip() and not apres.strip():
                # Entrée sur une puce vide : la liste s'arrête (Notion), la marque disparaît
                b[self.ligne_ed] = ""
                self.col_ed = 0
            else:
                suite = _suite_liste(avant)
                b[self.ligne_ed] = avant
                b.insert(self.ligne_ed + 1, suite + apres)
                self.ligne_ed += 1
                self.col_ed = len(suite)
        elif touche == "backspace":
            if self.col_ed > 0:
                b[self.ligne_ed] = ligne[:self.col_ed - 1] + ligne[self.col_ed:]
                self.col_ed -= 1
            elif self.ligne_ed > 0:
                self.col_ed = len(b[self.ligne_ed - 1])
                b[self.ligne_ed - 1] += b.pop(self.ligne_ed)
                self.ligne_ed -= 1
        elif touche == "delete":
            if self.col_ed < len(ligne):
                b[self.ligne_ed] = ligne[:self.col_ed] + ligne[self.col_ed + 1:]
            elif self.ligne_ed < len(b) - 1:
                b[self.ligne_ed] += b.pop(self.ligne_ed + 1)
        elif touche == "tab":
            b[self.ligne_ed] = ligne[:self.col_ed] + "    " + ligne[self.col_ed:]
            self.col_ed += 4
        elif touche in ("left", "right", "up", "down", "home", "end"):
            self.col_ed += {"left": -1, "right": 1}.get(touche, 0)
            self.ligne_ed += {"up": -1, "down": 1}.get(touche, 0)
            if touche == "home":
                self.col_ed = 0
            elif touche == "end":
                self.col_ed = len(ligne)
            return True
        elif car is not None:
            b[self.ligne_ed] = ligne[:self.col_ed] + car + ligne[self.col_ed:]
            self.col_ed += len(car)
        else:
            return False
        self._touche_change()
        return True

    # ── recherche dans le cours (Aether : /, ?, Ctrl+F) ──────────────────────────────────────────────
    # La recherche s'écrit dans la barre d'état (badge RECHERCHE, « /texte » en gras primary) et le curseur saute au
    # résultat à chaque lettre ; Entrée la fixe (« /texte [2/8] »), n / N passent au suivant / précédent, Échap
    # l'efface. Casse intelligente comme vim : sans majuscule, la casse ne compte pas.

    def _ici(self) -> tuple[int, int]:
        if self.mode != "lecture":
            return self.ligne_ed, self.col_ed
        return (self.lignes[self.curseur].source if self.lignes else 0), 0

    def ouvre_recherche(self, sens: int = 1) -> None:
        self.recherche = {"texte": "", "sens": sens, "fixee": False, "resultats": [], "rang": -1,
                          "depart": self._ici()}
        self.screen.etat()

    def _trouve(self) -> None:
        r = self.recherche
        texte = r["texte"]
        r["resultats"], r["rang"] = [], -1
        if texte:
            casse = 0 if texte != texte.lower() else re.IGNORECASE
            motif = re.compile(re.escape(texte), casse)
            r["resultats"] = [(n, m.start()) for n, ligne in enumerate(self.brut) for m in motif.finditer(ligne)]
        if r["resultats"]:
            depart = r["depart"]
            if r["sens"] > 0:
                r["rang"] = next((k for k, pos in enumerate(r["resultats"]) if pos >= depart), 0)
            else:
                r["rang"] = max((k for k, pos in enumerate(r["resultats"]) if pos < depart),
                                default=len(r["resultats"]) - 1)
            self._va_resultat()
        self.screen.etat()

    def _va_resultat(self) -> None:
        r = self.recherche
        ligne, col = r["resultats"][r["rang"]]
        if self.mode != "lecture":
            self.ligne_ed, self.col_ed = ligne, col
            self._reconstruit()
            return
        rang = max((n for n, l in enumerate(self.lignes) if 0 <= l.source <= ligne), default=0)
        self._place(rang)

    def suivant(self, pas: int) -> None:
        r = self.recherche
        if not r or not r["resultats"]:
            return
        r["rang"] = (r["rang"] + pas * r["sens"]) % len(r["resultats"])
        self._va_resultat()
        self.screen.etat()

    # Remplacer (27/12, Divin) : dans la même barre que la recherche. Le texte cherché, Entrée, son remplaçant, Entrée ;
    # puis un par un comme le « c » de :%s///gc : o celui-ci, n pas celui-ci, t tous ceux qui restent, Échap fini. Un seul
    # u annule le tout.
    def ouvre_remplacement(self) -> None:
        texte = self.recherche["texte"] if self.recherche else ""
        if self.mode == "lecture":
            self.entre_edition()
            self._de_lecture = True
        self.recherche = {"texte": texte, "sens": 1, "fixee": False, "resultats": [], "rang": -1,
                          "depart": self._ici(), "etape": "cherche", "par": "", "faits": 0}
        self._trouve()

    def _touche_remplacement(self, touche: str, car: str | None) -> None:
        r = self.recherche
        if touche == "escape":
            self._fin_remplacement()
        elif r["etape"] == "par":
            if touche == "enter":
                r["etape"] = "choix"
                r["file"] = r["resultats"][r["rang"]:] + r["resultats"][:r["rang"]]
                r["total"] = len(r["file"])
                self._montre_remplacement()
            elif touche == "backspace":
                if r["par"]:
                    r["par"] = r["par"][:-1]
                else:
                    r["etape"] = "cherche"
            elif car is not None:
                r["par"] += car
        elif car in ("o", "y", "t", "a"):
            for _ in range(1 if car in "oy" else len(r["file"])):
                self._remplace_un()
            self._montre_remplacement()
        elif car == "n":
            r["file"].pop(0)
            self._montre_remplacement()
        if self.recherche:
            self.screen.etat()

    def _remplace_un(self) -> None:
        r = self.recherche
        if not r["faits"]:
            self._instantane()
        n, col = r["file"].pop(0)
        ligne, long = self.brut[n], len(r["texte"])
        self.brut[n] = ligne[:col] + r["par"] + ligne[col + long:]
        # les suivants de la même ligne ont bougé d'autant
        r["file"] = [(m, c + len(r["par"]) - long if m == n and c > col else c) for m, c in r["file"]]
        r["faits"] += 1
        self._touche_change()

    def _montre_remplacement(self) -> None:
        r = self.recherche
        if r["file"]:
            self.ligne_ed, self.col_ed = r["file"][0]
            self._reconstruit()
        else:
            self._fin_remplacement()
        if r["faits"]:
            self.screen.propage(self)

    def _fin_remplacement(self) -> None:
        r, self.recherche = self.recherche, None
        if r["etape"] == "choix":
            s = "s" if r["faits"] > 1 else ""
            self.app.notify(f"{r['faits']} remplacement{s}." + (" u pour annuler." if r["faits"] else ""), timeout=3)
        self._borne()
        self._reconstruit()
        self._rend_lecture()

    def _touche_recherche(self, touche: str, car: str | None) -> bool:
        """Frappe pendant qu'on écrit la recherche : tout va dans la barre, rien dans le cours."""
        r = self.recherche
        if r.get("etape") in ("par", "choix") or (r.get("etape") and touche == "escape"):
            self._touche_remplacement(touche, car)
        elif r.get("etape") and touche == "enter":
            if r["resultats"]:
                r["etape"] = "par"
                self.screen.etat()
        elif touche == "escape":
            self.recherche = None
            self.screen.etat()
        elif touche == "enter":
            if r["texte"]:
                r["fixee"] = True
            else:
                self.recherche = None
            self.screen.etat()
        elif touche == "backspace":
            if not r["texte"]:
                if r.get("etape"):
                    self._fin_remplacement()
                self.recherche = None
                self.screen.etat()
            else:
                r["texte"] = r["texte"][:-1]
                self._trouve()
        elif car is not None:
            r["texte"] += car
            self._trouve()
        return True

    async def _on_key(self, event) -> None:
        touche = event.key
        car = event.character if event.is_printable and event.character and "+" not in event.key else None
        r = self.recherche
        traite = False
        if r and not r["fixee"]:
            traite = self._touche_recherche(touche, car)
        elif touche == "ctrl+f" or (car in ("/", "?") and self.mode != "insertion"):
            self.ouvre_recherche(-1 if car == "?" else 1)
            traite = True
        elif r and r["fixee"] and self.mode != "insertion" and car in ("n", "N"):
            self.suivant(1 if car == "n" else -1)
            traite = True
        elif r and r["fixee"] and touche == "escape":
            self.recherche = None
            self.screen.etat()
            traite = True
        if traite:
            event.stop()
            event.prevent_default()
            return
        if self.mode == "lecture":
            await super()._on_key(event)
            return
        if touche == "ctrl+s":
            event.stop()
            event.prevent_default()
            self.screen.action_enregistre()
            return
        menu = self._menu() if self.mode == "insertion" else None
        if menu is not None and menu.choices and touche in ("down", "up", "ctrl+n", "ctrl+p", "enter", "tab", "ctrl+y"):
            event.stop()
            event.prevent_default()
            if touche in ("enter", "tab", "ctrl+y"):
                self._accepte_lien(menu.current)
                menu.close()
            else:
                menu.move(1 if touche in ("down", "ctrl+n") else -1)
            return
        if menu is not None:
            # après l'image : la place du curseur à l'écran n'est connue qu'une fois la ligne redessinée
            self.call_after_refresh(self._propose_liens)
        if self.mode == "insertion" and self._frappe is not None:
            self._frappe.append((touche, car))
        traite = {"insertion": self._touche_insertion, "visuel": self._touche_visuel}.get(
            self.mode, self._touche_edition)(touche, car)
        if self.mode != "insertion":
            self._frappe = None
        if not traite:
            # Ctrl+…, Alt+… sans commande ici : comportement habituel (Ctrl+Q, etc.)
            await super()._on_key(event)
            return
        event.stop()
        event.prevent_default()
        if self.mode != "lecture":
            self._borne()
            self._reconstruit()
        self.screen.propage(self)

    # ── compléter [[ (27/12, Divin) : le menu de la saisie de lgb, mêmes touches ; après un #, les titres de la note visée ──
    def _menu(self):
        from .ui import CompletionMenu

        return next(iter(self.screen.query(CompletionMenu)), None)

    def _tape_lien(self) -> str | None:
        """Ce qui est écrit depuis le [[ encore ouvert, ou None."""
        from .liens import OUVERT

        m = OUVERT.search(self.brut[self.ligne_ed][:self.col_ed]) if self.mode == "insertion" else None
        return m.group(1) if m else None

    def _propose_liens(self) -> None:
        from . import liens

        menu, tape = self._menu(), self._tape_lien()
        if menu is None:
            return
        if tape is None or not self.has_focus or not getattr(self.app, "module_panels", {}).get("completion", True):
            menu.close()
            return
        note, diese, titre = tape.partition("#")
        ecran = self.screen
        coffre = liens.coffre(self.doc.chemin, ecran.racine())
        if diese:
            visee = liens.trouve(liens.Lien(0, 0, "", note, True), self.doc.chemin, coffre)
            try:
                lignes = self.brut if visee == self.doc.chemin else \
                    visee.read_text(encoding="utf-8", errors="replace").splitlines() if visee else []
            except OSError:
                lignes = []
            choix = [f"{note}#{t}" for t in liens.propose(titre, liens.titres(lignes))]
        else:
            # la liste se relit à l'ouverture du menu, pas à chaque lettre
            if not menu.choices or getattr(self, "_noms_liens", (None,))[0] != coffre:
                self._noms_liens = (coffre, liens.noms(coffre))
            choix = liens.propose(tape, self._noms_liens[1])
        if not choix or self._pos is None:
            menu.close()
            return
        x = self.region.x + self._retrait + self._pos[1] - len(tape)
        menu.show(choix, max(x, self.region.x), self.region.y + self._pos[0] - self.scroll_offset.y)

    def _accepte_lien(self, choix: str) -> None:
        tape, ligne = self._tape_lien(), self.brut[self.ligne_ed]
        if tape is None:
            return
        fin = "" if ligne.startswith("]]", self.col_ed) else "]]"
        debut = self.col_ed - len(tape)
        self.brut[self.ligne_ed] = ligne[:debut] + choix + fin + ligne[self.col_ed:]
        self.col_ed = debut + len(choix) + 2                  # après les ]]
        if self._frappe is not None:                          # « . » récrit le lien entier
            self._frappe += [("backspace", None)] * len(tape) + [("coller", choix + fin)]
        self._touche_change()
        self._borne()
        self._reconstruit()
        self.screen.propage(self)

    def on_blur(self) -> None:
        if self.is_mounted and (menu := self._menu()) is not None:
            menu.close()

    # ── la souris (27/12, Divin) : cliquer pose le curseur, glisser sélectionne (VISUEL), double-clic : le mot,
    # triple : la ligne. Le même mode que v, donc y, d, Espace… s'appliquent ensuite.
    ALLOW_SELECT = False                 # la sélection de Textual prendrait les marges et la mini-carte avec

    def _sous_souris(self, event) -> tuple[int, tuple[int, int]] | None:
        """(ligne affichée, (ligne, colonne) dans le fichier) sous la souris."""
        if not self.lignes:
            return None
        index = min(max(self.scroll_offset.y + event.y, 0), len(self.lignes) - 1)
        n = self.lignes[index].brute
        if not 0 <= n < len(self.brut):
            return None
        # les rangs d'une même ligne coupée, mis bout à bout
        premier = index
        while premier and self.lignes[premier - 1].brute == n:
            premier -= 1
        avant = " ".join(ligne.texte.plain for ligne in self.lignes[premier:index])
        avant += " " if premier < index else ""
        # des cases du terminal aux caractères : une icône ou un idéogramme en prend deux
        x, k, ici = event.x - self._retrait, 0, self.lignes[index].texte.plain
        while k < len(ici) and cell_len(ici[:k + 1]) <= x:
            k += 1
        return index, (n, _colonne_brute(self.brut[n], avant + ici, len(avant) + k))

    def on_mouse_down(self, event) -> None:
        if event.button != 1 or (self.recherche and not self.recherche["fixee"]):
            return
        # au premier clic la ligne montre ses marques et le texte bouge : le deuxième vise encore le mot du premier
        quand, x, y, ou = self._clic
        if time.monotonic() - quand > 0.5 or (x, y) != (event.x, event.y):
            ou = self._sous_souris(event)
        self._clic = (time.monotonic(), event.x, event.y, ou)
        if ou is None:
            return
        self._attente, self._frappe, self._voulue = [], None, None
        self.call_after_refresh(self._propose_liens)          # le curseur a quitté le [[ : le menu se ferme
        if self.mode == "visuel":
            self._sors_visuel()
            self._rend_lecture()
        self._appui = (event.x, event.y, ou[1])
        self.capture_mouse()
        if self.mode == "lecture":
            self._place(ou[0])
        else:
            self.ligne_ed, self.col_ed = ou[1]
            self._borne()
            self._reconstruit()

    def on_mouse_move(self, event) -> None:
        if self._appui is None or (event.x, event.y) == self._appui[:2]:
            return
        ou = self._sous_souris(event)
        if ou is None:
            return
        if self.mode != "visuel":
            self._selectionne(self._appui[2], ou[1])
        else:
            self.ligne_ed, self.col_ed = ou[1]
            self._borne()
            self._reconstruit()

    def on_mouse_up(self, event) -> None:
        self._appui = None
        self.release_mouse()

    def _selectionne(self, debut: tuple[int, int], fin: tuple[int, int], lignes: bool = False) -> None:
        self._de_lecture = self.mode == "lecture"
        self.mode, self._ancre, self._par_lignes = "visuel", debut, lignes
        self.ligne_ed, self.col_ed = fin
        self._borne()
        self._reconstruit()

    def on_click(self, event) -> None:
        from .ui import _word_bounds

        if event.button == 1 and event.chain == 1 and self.mode == "lecture" and (ou := self._clic[3]):
            case = _CASE.match(self.brut[ou[1][0]])
            if case and case.group(2) and case.start(2) <= ou[1][1] < case.end(2):
                self.screen.action_coche(ou[1][0])
            return
        if event.button != 1 or event.chain < 2 or self.mode == "visuel" and event.chain == 2:
            return
        ou = self._clic[3]
        if ou is None:
            return
        n, col = ou[1]
        if self.mode == "visuel":              # le double-clic d'avant
            self._sors_visuel()
            self._rend_lecture()
        if event.chain > 2:
            self._selectionne((n, 0), (n, col), True)
        elif (bornes := _word_bounds(self.brut[n], min(col, max(len(self.brut[n]) - 1, 0)), False)):
            self._selectionne((n, bornes[0]), (n, bornes[1] - 1))

    def on_focus(self) -> None:
        self.screen.devient_courante(self)       # clic, retour d'un panneau

    def pourcentage(self) -> int:
        if len(self.lignes) <= 1:
            return 100
        return round(100 * self.curseur / (len(self.lignes) - 1))


class PanneauQuestion(ModalScreen[str | None]):
    """Le panneau « Unsaved Changes » d'Aether, relevé au caractère près (20/12, Divin : « le même panneau ») : 50
    colonnes sur 11 lignes, centré, sans cadre, sur le fond de la page ; derrière, la page voilée. Titre en haut à
    gauche en gras primary, puis centrés : l'alerte en gras warning, la question en texte, les touches en italique
    muted. Rend "enregistre", "abandonne", ou None (Échap : on reste)."""

    BINDINGS = [
        Binding("o,y", "choix('enregistre')", "Enregistrer", show=False),
        Binding("n", "choix('abandonne')", "Abandonner", show=False),
        Binding("escape", "choix('')", "Annuler", show=False),
    ]

    TITRE = "Modifications non enregistrées"
    ALERTE = "Tu as des modifications non enregistrées !"
    QUESTION = "Les enregistrer avant de sortir ?"
    TOUCHES = "o: Enregistrer  |  n: Jeter  |  Échap: Annuler"

    DEFAULT_CSS = """
    PanneauQuestion { align: center middle; background: $lb-veil 60%; }
    #confirme-modifs { width: 50; height: 11; background: $lb-bg; }
    """

    def compose(self) -> ComposeResult:
        def centre(texte: str, style: str) -> Text:
            return Text(texte.center(50).rstrip(), style=_t(style))

        lignes = [
            Text(""),
            Text("  " + self.TITRE, style=_t("bold $primary")),
            Text(""),
            Text(""),
            centre(self.ALERTE, "bold $warning"),
            Text(""),
            centre(self.QUESTION, "$text"),
            Text(""),
            centre(self.TOUCHES, "italic $muted"),
        ]
        yield Static(Text("\n").join(lignes), id="confirme-modifs")

    def on_mount(self) -> None:
        # posé en ligne : le CSS de l'app (fond d'écran opaque) gagnait sur celui de l'écran et cachait la page ;
        # Aether la laisse voir, assombrie, autour du panneau
        from textual.color import Color

        from .themes import current

        self.styles.background = Color.parse(current().roles()["veil"]).with_alpha(0.6)
        self.styles.align = ("center", "middle")

    def action_choix(self, choix: str) -> None:
        self.dismiss(choix or None)


class ConfirmeModifs(PanneauQuestion):
    """Sortir avec des modifications."""


class Recuperation(PanneauQuestion):
    """Une copie est restée d'un arrêt brutal (recuperation.py)."""

    TITRE = "Modifications retrouvées"
    ALERTE = "Cette note n'avait pas été enregistrée."
    TOUCHES = "o: Reprendre  |  n: Jeter  |  Échap: Plus tard"

    def __init__(self, quand: float) -> None:
        super().__init__()
        self.QUESTION = time.strftime("Reprendre le texte du %d/%m à %H:%M ?", time.localtime(quand))


class Onglets(Widget):
    """L'en-tête du lecteur : une ligne vide, les cours ouverts côte à côte, une ligne vide, comme l'en-tête d'Aether.

    25/12, Divin : pas de barre façon NeoVim (« ça met 2 fois le nom du fichier »), et pas de noms qui tournent non plus
    (« simplement il devrait s'illuminer à leur position au lieu de tourner ») : chacun garde sa place, dans l'ordre
    d'ouverture ; celui qu'on lit s'allume (▣, gras), les autres restent en retrait. Le ▣ a sa place réservée devant
    chaque nom, sinon les suivants glisseraient de deux colonnes à chaque changement. Clic sur un nom : l'ouvre.
    Pas la place pour tous : on montre la fenêtre qui contient le cours ouvert, « ‹2 » et « 3› » comptent le reste."""

    ECART = 2
    autres_visibles = True          # Espace u o

    def _ligne(self) -> Text:
        ecran = self.screen
        tampons, rang = ecran.tampons(), ecran._rang()
        if not self.autres_visibles or not tampons:
            tampons, rang = [ecran.chemin], 0
        modifies = {d.chemin.resolve() for d in ecran.documents() if d.modifie}
        montres = {d.chemin.resolve() for d in ecran.documents()}
        larges = [2 + cell_len(t.stem) + (2 if t.resolve() in modifies else 0) for t in tampons]
        place = self.size.width - 2 * MARGE - 8          # 8 : les deux compteurs

        def tient(a: int, b: int) -> bool:
            return sum(larges[a:b]) + self.ECART * (b - a - 1) <= place

        # la fenêtre part du premier cours et n'avance que si celui qu'on lit n'y tient pas : rien ne bouge sans raison
        debut = 0
        while debut < rang and not tient(debut, rang + 1):
            debut += 1
        fin = rang + 1
        while fin < len(tampons) and tient(debut, fin + 1):
            fin += 1
        ligne = Text(" " * MARGE)
        if debut:
            ligne = Text.assemble((f"‹{debut}".rjust(MARGE - 1) + " ", _t("$muted")))
        self._zones = []
        for n in range(debut, fin):
            if n > debut:
                ligne.append(" " * self.ECART)
            x = ligne.cell_len
            if n == rang:
                ligne.append("▣ ", style=_t("$primary"))
                ligne.append(tampons[n].stem, style=_t("bold $text"))
            else:
                # visible dans une autre fenêtre : en texte normal, entre l'allumé et les autres (bufferline)
                ligne.append("  " + tampons[n].stem, style=_t("$text" if tampons[n].resolve() in montres else "$muted"))
                self._zones.append((x, ligne.cell_len, tampons[n]))
            if tampons[n].resolve() in modifies:
                ligne.append(" ●", style=_t("$warning"))
        if fin < len(tampons):
            ligne.append(" " * self.ECART + f"{len(tampons) - fin}›", style=_t("$muted"))
        return ligne

    def render(self) -> Text:
        ligne = self._ligne()
        ligne.truncate(max(1, self.size.width), overflow="ellipsis")
        return Text.assemble("\n", ligne, "\n")

    def on_click(self, event) -> None:
        if event.y != 1:
            return
        for debut, fin, chemin in getattr(self, "_zones", []):
            if debut <= event.x < fin:
                ecran = self.screen
                ecran.avant_de_changer(lambda: ecran._bascule(chemin))
                return


class LecteurScreen(Screen):
    """Le cours en plein écran. q / Échap : on le quitte, et le questionnaire de fin de cours suit s'il y en a un."""

    BINDINGS = [
        # depuis la lecture : e → ÉDITION, i → INSERTION directement (20/12, Divin)
        Binding("e", "editer", "Mode édition"),
        Binding("i", "inserer", "Mode insertion"),
        Binding("ctrl+s", "enregistre", "Enregistrer", show=False),
        Binding("o", "ouvre_lien", "Ouvrir le lien", show=False),
        Binding("x", "coche", "Cocher / décocher la case", show=False),      # comme les tâches des modules
        Binding("ctrl+o", "revient", "Revenir avant le lien", show=False),
        Binding("ctrl+k", "recherche", "Chercher dans tous les cours"),
        # Alt+J : l'explorateur flottant (Alt+M ou Échap le referme), comme le passage aux panneaux de gauche ailleurs
        # avec des fenêtres côte à côte, Alt+J K L M passe de l'une à l'autre (sa config NeoVim) ; tout à gauche, Alt+J
        # continue vers l'explorateur
        Binding("alt+j", "fenetre('j')", "Fenêtre de gauche, puis explorateur", show=False),
        Binding("alt+k", "fenetre('k')", "Fenêtre du haut", show=False),
        Binding("alt+l", "fenetre('l')", "Fenêtre du bas", show=False),
        Binding("alt+m", "fenetre('m')", "Fenêtre de droite", show=False),
        Binding("ctrl+w", "menu_fenetres", "Fenêtres", show=False),
        # Ctrl + flèches : la taille, comme LazyVim
        Binding("ctrl+right", "taille('v', 2)", "Fenêtre plus large", show=False),
        Binding("ctrl+left", "taille('v', -2)", "Fenêtre plus étroite", show=False),
        Binding("ctrl+up", "taille('s', 2)", "Fenêtre plus haute", show=False),
        Binding("ctrl+down", "taille('s', -2)", "Fenêtre plus basse", show=False),
        # Maj+J / Maj+M : onglet précédent / suivant, le Maj+H / Maj+L de LazyVim sur les touches de Divin (K et L
        # majuscules sont déjà le titre précédent / suivant)
        Binding("J,shift+j", "onglet(-1)", "Cours ouvert précédent", show=False),
        Binding("M,shift+m", "onglet(1)", "Cours ouvert suivant", show=False),
        Binding("q,escape", "quitter", "Quitter → questionnaire"),
        Binding("Q,shift+q", "quitter_sans_quiz", "Quitter sans questionnaire", show=False),
    ]

    DEFAULT_CSS = """
    LecteurScreen { background: $lb-bg; }
    #lecteur-etat { height: 1; background: $lb-bg; }
    #lecteur-nom { height: 3; background: $lb-bg; }
    """

    NOM = "logbook"                      # la marque de la barre d'état ; Notebook (notebook.py) met la sienne
    AIDE = "Entrée plier  q questionnaire"

    def __init__(self, store, chemin: Path, module=None, chapitre=None, ligne: int | None = None) -> None:
        super().__init__()
        self.store = store
        doc = Document(chemin)
        doc.module, doc.chapitre = module, chapitre
        self._courante = Lecture(doc, ligne)

    # ce que la fenêtre où l'on est montre : tout l'écran (état, enregistrement, questionnaire) parle d'elle
    @property
    def lecture(self) -> Lecture:
        return self._courante

    chemin = property(lambda self: self._courante.doc.chemin)
    source = property(lambda self: self._courante.doc.source,
                      lambda self, v: setattr(self._courante.doc, "source", v))
    illisible = property(lambda self: self._courante.doc.illisible)
    module = property(lambda self: self._courante.doc.module, lambda self, v: setattr(self._courante.doc, "module", v))
    chapitre = property(lambda self: self._courante.doc.chapitre,
                        lambda self, v: setattr(self._courante.doc, "chapitre", v))

    def compose(self) -> ComposeResult:
        # le nom du fichier, toujours visible en haut quel que soit le défilement (20/12, Divin) : ligne vide, « ▣ nom »
        # colonne 7, ligne vide, comme l'en-tête d'Aether
        from textual.containers import Horizontal, Vertical

        from .ui import CompletionMenu

        with Horizontal(id="lecteur-corps"):
            with Vertical(id="lecteur-page"):
                yield Onglets(id="lecteur-nom")
                yield Fenetres(self._courante, id="lecteur-fenetres")
        yield Static("", id="lecteur-etat")
        yield CompletionMenu()

    def on_mount(self) -> None:
        self.query_one("#lecteur-corps").styles.height = "1fr"
        # Espace u o : les autres cours masqués, le nom du cours ouvert reste seul (retenu)
        self.query_one(Onglets).autres_visibles = getattr(self.app, "module_panels", {}).get("reader_autres", True)
        self._arrive()
        self.lecture.focus()
        self.call_after_refresh(self._propose_copie, self.lecture)

    # ── copie de secours (recuperation.py) ─────────────────────────────────────────────────────
    def _prevoit_copie(self, doc: Document) -> None:
        """Dans deux secondes, une seule fois même si la frappe continue : attendre une pause ne garderait rien d'une
        longue phrase écrite d'un trait."""
        if not doc.copie_prevue:
            doc.copie_prevue = True
            self.set_timer(2, lambda: self._ecrit_copie(doc))

    def _ecrit_copie(self, doc: Document) -> None:
        if not doc.copie_prevue:
            return                       # enregistré ou jeté entre-temps
        doc.copie_prevue = False
        if doc.modifie and not doc.illisible:
            try:
                recuperation.garde(doc.chemin, doc.source, doc.texte())
            except OSError as erreur:
                self.app.notify(f"Pas de copie de secours : {erreur}", severity="warning", timeout=4)

    def _oublie_copie(self, doc: Document) -> None:
        doc.copie_prevue = False
        recuperation.efface(doc.chemin)

    def _propose_copie(self, lecture: Lecture) -> None:
        doc = lecture.doc
        if doc.illisible or doc.modifie:
            return
        copie, ailleurs = recuperation.pour(doc.chemin)
        if ailleurs:
            self.app.notify("Cette note a des modifications non enregistrées dans une autre fenêtre (nb ou lgb).",
                            severity="warning", timeout=6)
        if copie is None:
            return
        if copie["texte"] == doc.source:
            recuperation.oublie(copie)
            return

        def choisi(choix: str | None) -> None:
            if choix == "abandonne":
                recuperation.oublie(copie)
            elif choix == "enregistre":
                lecture._instantane()                # u revient au fichier enregistré
                doc.entete, doc.brut = _decoupe(copie["texte"])
                # si la note a changé depuis (Syncthing), Ctrl+S le verra et demandera avant d'écraser
                doc.source = copie["source"]
                doc.fin_ligne = copie["texte"].endswith("\n")
                doc.modifie = True
                try:
                    recuperation.garde(doc.chemin, doc.source, doc.texte())
                except OSError:
                    pass                             # l'ancienne copie reste
                else:
                    recuperation.oublie(copie)
                lecture._borne()
                lecture._reconstruit()
                self.propage(lecture)

        self.app.push_screen(Recuperation(copie["quand"]), choisi)

    def _arrive(self) -> None:
        """Un cours vient de s'ouvrir dans la fenêtre courante."""
        tampons = self.tampons()
        if not any(t.resolve() == self.chemin.resolve() for t in tampons):
            # au bout, pas à côté de celui qu'on quitte : les noms déjà là ne bougent pas (25/12)
            tampons.append(self.chemin)

    # ── les fenêtres (27/12, Divin : « la fonctionnalité de split view comme dans NeoVim ») ─────────────────
    # Une seule barre d'état et un seul en-tête pour toutes, comme laststatus=3 et la bufferline de sa config.
    @property
    def fenetres(self) -> Fenetres:
        return self.query_one(Fenetres)

    def lectures(self) -> list[Lecture]:
        return self.fenetres.toutes()

    def documents(self) -> list[Document]:
        return list(dict.fromkeys(l.doc for l in self.lectures()))

    def devient_courante(self, lecture: Lecture) -> None:
        if lecture is self._courante or lecture not in self.lectures():
            return
        ancienne, self._courante = self._courante, lecture
        ancienne.refresh()
        lecture.refresh()
        self.etat()

    def _va(self, lecture: Lecture) -> None:
        self.devient_courante(lecture)
        lecture.focus()

    def propage(self, lecture: Lecture) -> None:
        if lecture.modifie:
            self._prevoit_copie(lecture.doc)
        for autre in self.lectures():
            if autre is not lecture and autre.doc is lecture.doc:
                autre.suis()

    def action_decoupe(self, sens: str) -> bool:
        nouvelle = self.lecture._copie()
        if not self.fenetres.coupe(self.lecture, nouvelle, sens):
            self.app.notify("Pas assez de place pour une fenêtre de plus.", severity="warning", timeout=2)
            return False
        self._va(nouvelle)
        return True

    def action_fenetre(self, cote: str) -> None:
        lecture = self.lecture
        voisine = self.fenetres.voisine(lecture, cote, max(0, lecture.curseur - lecture.scroll_offset.y))
        if voisine is not None:
            self._va(voisine)
        elif cote == "j" and tmux.au_bord("j"):
            self.action_explorateur()            # rien à gauche, ni ici ni dans tmux
        else:
            tmux.passe(cote)

    def action_fenetre_suivante(self) -> None:
        toutes = self.lectures()
        self._va(toutes[(toutes.index(self.lecture) + 1) % len(toutes)])

    def action_taille(self, sens: str, pas: int) -> None:
        self.fenetres.agrandit(self.lecture, sens, pas)

    def action_egalise(self) -> None:
        self.fenetres.egalise()

    def action_menu_fenetres(self) -> None:
        """Ctrl+W : le menu Espace ouvert directement sur le groupe Fenêtres."""
        from .ui import WhichKeyScreen, _which_key_entries

        entrees = _which_key_entries(self.app)
        menu = WhichKeyScreen(next(e[4] for e in entrees if e[0] == "w"))
        menu.stack.append((entrees, "w"))
        self.app.push_screen(menu)

    def _montre_ailleurs(self, lecture: Lecture) -> bool:
        return any(l is not lecture and l.doc is lecture.doc for l in self.lectures())

    def avant_de_changer(self, suite, lecture: Lecture | None = None) -> None:
        """Comme apres_confirmation, mais ne demande rien si une autre fenêtre garde le document ouvert : rien ne se perd."""
        lecture = lecture or self.lecture
        if self._montre_ailleurs(lecture):
            suite()
            return
        if lecture.modifie:
            self._va(lecture)            # on montre de quoi parle la question
        self.apres_confirmation(suite)

    def ferme_fenetre(self, lecture: Lecture, suite=None) -> None:
        def ferme() -> None:
            self._memorise(lecture)
            toutes = self.lectures()
            rang = toutes.index(lecture)
            if lecture is self.lecture:
                self._va(toutes[rang - 1] if rang else toutes[1])
            self.fenetres.retire(lecture)
            self.etat()
            if suite is not None:
                suite()

        self.avant_de_changer(ferme, lecture)

    def action_ferme_fenetre(self) -> None:
        if len(self.lectures()) > 1:
            self.ferme_fenetre(self.lecture)
        else:
            self.action_quitter()

    def action_fenetre_seule(self) -> None:
        garde = self.lecture

        def suite() -> None:
            autres = [l for l in self.lectures() if l is not garde]
            if autres:
                self.ferme_fenetre(autres[0], suite)
            else:
                self._va(garde)

        suite()

    def suit_renommage(self, ancien: Path, nouveau: Path) -> None:
        """L'explorateur a renommé un fichier ou un dossier : les documents ouverts suivent, sinon enregistrer recréerait
        l'ancien fichier à côté du nouveau."""
        for doc in self.documents():
            if doc.chemin == ancien or ancien in doc.chemin.parents:
                self._oublie_copie(doc)
                doc.chemin = nouveau / doc.chemin.relative_to(ancien) if doc.chemin != ancien else nouveau
                if doc.modifie:
                    self._prevoit_copie(doc)

    def liens_corriges(self, note: Path, table: dict, avant: str, apres: str) -> None:
        """Les liens d'une note ouverte viennent d'être corrigés dans son fichier : son texte à l'écran aussi, sans toucher
        à ce qui n'est pas enregistré."""
        from . import liens

        for doc in self.documents():
            if doc.chemin.resolve() != note.resolve():
                continue
            doc.brut = liens.corrige("\n".join(doc.brut), table)[0].split("\n")
            if doc.source == avant.replace("\r\n", "\n"):
                doc.source = apres.replace("\r\n", "\n")
                doc.entete = _decoupe(doc.source)[0]
            for lecture in self.lectures():
                if lecture.doc is doc:
                    lecture._construit()
        self.etat()

    # Espace e / f / s / « / » : comme <leader>e, <leader>ff, <leader>sg de LazyVim (20/12, Divin : « des trucs comme
    # dans Neovim, pour ouvrir un explorateur à gauche, pour faire une recherche »)
    LEADER_SIMPLES = (
        ("e", "explorateur", "Explorateur des cours"),
        ("f", "recherche('fichiers')", "Chercher un cours"),
        ("s", "recherche('contenu')", "Chercher dans tous les cours"),
        ("slash", "cherche_ici", "Chercher dans ce cours"),
        ("r", "remplace_ici", "Chercher et remplacer"),
        ("o", "ouvre_lien", "Ouvrir le lien"),
        ("x", "coche", "Cocher / décocher la case"),
        ("l", "liens_entrants", "Liens vers ce cours"),
        # <leader>- et <leader>| de LazyVim
        ("minus", "decoupe('s')", "Couper en dessous"),
        ("vertical_line", "decoupe('v')", "Couper à droite"),
    )

    def focus_lecture(self) -> None:
        self.lecture.focus()

    def racine(self) -> Path:
        """Le dossier que montrent l'explorateur et la recherche."""
        return Path(getattr(self.store, "notes_root", None) or self.chemin.parent)

    def _explorateur(self):
        from .explorateur import Explorateur

        return Explorateur(self.racine(), self.chemin)

    def _recherche(self, onglet: str):
        from .recherche import RechercheScreen

        return RechercheScreen(self.racine(), onglet)

    def action_explorateur(self) -> None:
        """Espace e / Alt+J : l'explorateur flottant, posé sur le cours ouvert."""
        panneau = self._explorateur()
        self.app.push_screen(panneau, lambda chemin: self._ouvre_resultat((chemin, None), panneau.decoupe) if chemin
                             else self.etat())

    def action_coche(self, n: int | None = None) -> None:
        lecture = self.lecture
        if self.illisible:
            return
        if n is None:
            n = lecture.ligne_ed if lecture.mode != "lecture" else lecture.lignes[lecture.curseur].brute if lecture.lignes else -1
        a_jour = not lecture.modifie
        if not lecture.coche(n):
            self.app.notify("Pas de case à cocher sur cette ligne.", timeout=2)
        elif lecture.mode == "lecture" and a_jour:
            self.action_enregistre()         # en LECTURE on n'écrit pas : cocher s'enregistre tout seul (Obsidian)

    # ── suivre les liens (27/12, Divin) : o en LECTURE, Espace o partout ; Ctrl+O revient, comme dans NeoVim ──
    def action_ouvre_lien(self) -> None:
        liens = list({l.cible: l for l in self.lecture.liens_ici()}.values())
        if not liens:
            self.app.notify("Pas de lien sur cette ligne.", timeout=2)
        elif len(liens) == 1:
            self._suit_lien(liens[0])
        else:
            from .ui import WhichKeyScreen

            self._liens = liens[:9]
            self.app.push_screen(WhichKeyScreen(
                [(str(n), str(n), l.texte if len(l.texte) <= 60 else l.texte[:59] + "…", self, f"choisit_lien({n - 1})")
                 for n, l in enumerate(self._liens, 1)]))

    def action_choisit_lien(self, rang: int) -> None:
        self._suit_lien(self._liens[rang])

    def _suit_lien(self, lien) -> None:
        from . import liens

        if liens.est_adresse(lien.cible):
            # une note vient parfois d'ailleurs : seulement le web, le courrier et Obsidian, pas file: ni autre chose
            if lien.cible.split(":")[0].lower() in ("http", "https", "mailto", "obsidian"):
                self._ouvre_dehors(lien.cible)
            else:
                self.app.notify(f"Lien non ouvert : {lien.cible[:60]}", severity="warning", timeout=4)
            return
        coffre = liens.coffre(self.chemin, self.racine())
        cible = liens.trouve(lien, self.chemin, coffre)
        if cible is None:
            self._lien_absent(lien)
            return
        if cible.suffix.lower() not in liens.NOTES:
            # image, PDF… : l'appli habituelle. Un programme ou un lanceur, jamais.
            if os.access(cible, os.X_OK) or cible.suffix.lower() in (".desktop", ".sh", ".appimage"):
                self.app.notify(f"« {cible.name} » est un programme : pas lancé d'ici.", severity="warning", timeout=4)
            else:
                self._ouvre_dehors(str(cible))
            return
        ici = cible.resolve() == self.chemin.resolve()
        try:
            texte = self.lecture.texte() if ici else cible.read_text(encoding="utf-8", errors="replace")
        except OSError as erreur:
            self.app.notify(f"Illisible : {erreur}", severity="error", timeout=4)
            return
        ligne = liens.ligne_titre(lien, texte.splitlines())
        if "#" in lien.cible and ligne is None:
            self.app.notify("Le titre visé n'est plus dans la note.", severity="warning", timeout=3)
        depart = (self.chemin, self.lecture.ligne_fichier())

        def va() -> None:
            self._chemin_retour().append(depart)
            if ici:
                self._ouvre_resultat((cible, ligne))
            else:
                self._bascule(cible, ligne)

        va() if ici else self.avant_de_changer(va)

    def action_liens_entrants(self) -> None:
        from . import liens
        from .recherche import LiensEntrants

        coffre = liens.coffre(self.chemin, self.racine())
        panneau = LiensEntrants(coffre, [l for l in liens.vers(self.chemin, coffre) if l[0].resolve() != self.chemin.resolve()])
        depart = (self.chemin, self.lecture.ligne_fichier())

        def choisi(resultat) -> None:
            if resultat:
                self._chemin_retour().append(depart)         # Ctrl+O en revient, comme d'un lien suivi
                self._ouvre_resultat(resultat, panneau.decoupe)

        self.app.push_screen(panneau, choisi)

    def _chemin_retour(self) -> list:
        if not hasattr(self.app, "_retours"):
            self.app._retours = []
        return self.app._retours

    def action_revient(self) -> None:
        retours = self._chemin_retour()
        while retours and not retours[-1][0].is_file():
            retours.pop()                # renommée ou supprimée depuis
        if not retours:
            self.app.notify("Rien avant : tu n'as pas suivi de lien.", timeout=2)
            return
        chemin, ligne = retours[-1]

        def va() -> None:
            retours.pop()
            if chemin.resolve() == self.chemin.resolve():
                self._ouvre_resultat((chemin, ligne))
            else:
                self._bascule(chemin, ligne)

        va() if chemin.resolve() == self.chemin.resolve() else self.avant_de_changer(va)

    def _lien_absent(self, lien) -> None:
        from .explorateur import Saisie

        nom = lien.cible.partition("#")[0].strip()
        if not lien.wiki or "/" in nom or nom.startswith(".") or (Path(nom).suffix and Path(nom).suffix[1:].isalpha()):
            self.app.notify(f"Introuvable : {nom[:60]}", severity="warning", timeout=4)
            return
        nouvelle = self.chemin.parent / f"{nom}.md"

        def cree(oui: str | None) -> None:
            if oui is None:
                return
            try:
                with nouvelle.open("x", encoding="utf-8") as sortie:
                    sortie.write(f"# {nom}\n")
            except OSError as erreur:
                self.app.notify(f"Création impossible : {erreur}", severity="error", timeout=5)
                return
            self._suit_lien(lien)

        self.app.push_screen(Saisie("Note introuvable", "La créer ici ?", nom, confirmation=True), cree)

    def _ouvre_dehors(self, cible: str) -> None:
        try:
            subprocess.Popen(["xdg-open", cible], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as erreur:
            self.app.notify(f"Ouverture impossible : {erreur}", severity="error", timeout=5)
            return
        self.app.notify(f"Ouvert : {cible if len(cible) <= 60 else cible[:59] + '…'}", timeout=2)

    def action_cherche_ici(self) -> None:
        lecture = self.lecture
        lecture.focus()
        lecture.ouvre_recherche(1)

    def action_remplace_ici(self) -> None:
        self.lecture.focus()
        self.lecture.ouvre_remplacement()

    def etat(self) -> None:
        """Barre d'état façon Aether : marque, mode, nom du cours… à droite mots, pourcentage, touches."""
        lecture = self.lecture
        try:
            barre = self.query_one("#lecteur-etat", Static)
            self.query_one(Onglets).refresh()        # le ● d'un cours modifié
        except Exception:
            return
        # barre d'état d'Aether : tout en muted sur le fond, sauf le badge du mode (gras, fond sur aplat muted)
        badge, role = {
            "edition": (" ÉDITION ", "$primary"), "insertion": (" INSERTION ", "$success"),
            "visuel": (" VISUEL LIGNES " if lecture._par_lignes else " VISUEL ", "$warning"),
        }.get(lecture.mode, (" LECTURE ", "$muted"))
        r = lecture.recherche
        attente = "".join(lecture._attente)
        if r:
            # Aether : badge SEARCH (puis SEARCH LOCKED) en gras sur primary, la recherche en gras primary à côté
            badge, role = (" RECHERCHE FIXÉE " if r["fixee"] else " RECHERCHE "), "$primary"
            if r.get("etape"):
                badge = " REMPLACER "
        gauche = Text.assemble((f" {self.NOM}  ", _t("$muted on $bg")), (badge, _t(f"bold $bg on {role}")))
        if r:
            compte = f" [{r['rang'] + 1}/{len(r['resultats'])}]" if r["fixee"] and r["resultats"] else ""
            gauche.append(f" {'/' if r['sens'] > 0 else '?'}{r['texte']}{compte}", style=_t("bold $primary on $bg"))
            if r.get("etape") in ("par", "choix"):
                gauche.append(f" → {r['par']}", style=_t("bold $success on $bg"))
            if r.get("etape") == "choix":
                gauche.append(f"  [{r['total'] - len(r['file']) + 1}/{r['total']}]", style=_t("$muted on $bg"))
            if r["texte"] and not r["resultats"]:
                gauche.append("  aucun résultat", style=_t("$warning on $bg"))
        if attente:
            gauche.append(f" {attente}", style=_t("bold $text on $bg"))      # la commande commencée (« 2d »)
        aide = {
            "lecture": ("o lien  " if lecture.mode == "lecture" and lecture.liens_ici() else "") + self.AIDE,
            "edition": "i insérer  dd  u annuler  Échap lecture  Ctrl+S",
            "insertion": "Échap édition  Ctrl+S enregistrer",
            "visuel": "Espace mise en forme  y copier  d couper  Échap",
        }[lecture.mode]
        if r and r.get("etape"):
            aide = {"cherche": "Entrée ensuite  Échap annuler", "par": "Entrée ensuite  Échap annuler",
                    "choix": "o celui-ci  n passer  t tous  Échap fini"}[r["etape"]]
        mots = len(re.findall(r"\w+", "\n".join(lecture.brut)))
        droite = Text.assemble(
            ("● modifié  " if lecture.modifie else "", _t("$warning on $bg")),
            (f"{mots} mots  {lecture.pourcentage()}%  {aide} ", _t("$muted on $bg")),
        )
        place = max(1, barre.size.width - len(gauche.plain) - len(droite.plain))
        barre.update(Text.assemble(gauche, (" " * place, _t("on $bg")), droite))

    # Espace u : réglages d'affichage du lecteur, dans le menu which-key comme partout dans logbook (20/12, Divin :
    # « dans tous les cas il y aura Espace »)
    LEADER_GROUPS = {
        # Espace b : les onglets, comme <leader>bd / <leader>bo de LazyVim
        "b": (
            "Cours ouverts",
            (
                ("d", "ferme_onglet", "Fermer ce cours"),
                ("o", "ferme_autres", "Fermer les autres cours"),
            ),
        ),
        # Espace w (et Ctrl+W) : les commandes de fenêtre de NeoVim
        "w": (
            "Fenêtres",
            (
                ("v", "decoupe('v')", "Couper à droite"),
                ("s", "decoupe('s')", "Couper en dessous"),
                ("w", "fenetre_suivante", "Fenêtre suivante"),
                ("q", "ferme_fenetre", "Fermer cette fenêtre"),
                ("o", "fenetre_seule", "Garder seulement celle-ci"),
                ("equals_sign", "egalise", "Toutes à la même taille"),
            ),
        ),
        "u": (
            "Interface",
            (
                ("c", "carte_cote", "Mini-carte des titres à gauche / à droite"),
                ("t", "tableaux_largeur", "Tableaux pleine largeur / à la largeur du contenu"),
                ("s", "tableaux_style", "Tableaux façon Aether / façon Tsuzuri"),
                ("o", "onglets_visibles", "Autres cours ouverts à droite du nom / masqués"),
            ),
        ),
    }

    def action_onglets_visibles(self) -> None:
        from .themes import save_panels

        onglets = self.query_one(Onglets)
        onglets.autres_visibles = not onglets.autres_visibles
        onglets.refresh()
        panneaux = getattr(self.app, "module_panels", None)
        if panneaux is not None:
            panneaux["reader_autres"] = onglets.autres_visibles
            save_panels(panneaux)

    def recolor(self) -> None:
        """Appelé par l'app à chaque changement de thème (p) : le texte du cours est construit avec les couleurs du
        thème d'alors, il faut le reconstruire ; l'en-tête suit."""
        for lecture in self.lectures():
            lecture._reconstruit()
        self.fenetres.refresh()          # les traits
        self.etat()

    def action_carte_cote(self) -> None:
        self.lecture.action_carte_cote()
        self._refait_les_autres()

    def action_tableaux_largeur(self) -> None:
        self.lecture.action_tableaux_largeur()
        self._refait_les_autres()

    def action_tableaux_style(self) -> None:
        self.lecture.action_tableaux_style()
        self._refait_les_autres()

    def _refait_les_autres(self) -> None:
        for lecture in self.lectures():
            if lecture is not self.lecture:
                lecture._construit()

    def action_editer(self) -> None:
        """e : ÉDITION sur place, la mise en page du lecteur gardée (20/12, Divin)."""
        self.lecture.entre_edition()

    def action_inserer(self) -> None:
        """i : INSERTION tout de suite, au début du texte de la ligne du curseur (comme i en ÉDITION)."""
        lecture = self.lecture
        lecture.entre_edition()
        lecture._instantane()
        lecture.mode = "insertion"
        lecture._note_change(["i"])
        lecture._reconstruit()
        self.etat()

    def _change_ailleurs(self) -> bool:
        """Le fichier n'est plus celui qu'on a ouvert (Syncthing, Obsidian, une autre fenêtre)."""
        try:
            return self.chemin.read_text(encoding="utf-8") != self.source
        except FileNotFoundError:
            return False                 # effacé : l'enregistrer le recrée
        except (OSError, UnicodeDecodeError):
            return True

    def action_enregistre(self, ecrase: bool = False) -> None:
        lecture = self.lecture
        if self.illisible:
            self.app.notify("Ce fichier n'a pas pu être lu : rien n'est enregistré, pour ne pas l'écraser.",
                            severity="error", timeout=5)
            return
        if not ecrase and self._change_ailleurs():
            # 25/12 : l'éditeur sert à tout, et SEC_BRAIN n'a pas d'historique ; on n'écrase jamais sans demander
            from .explorateur import Saisie

            self.app.push_screen(Saisie("Modifié ailleurs", "Le fichier a changé ailleurs.", "L'écraser ?", confirmation=True),
                                 lambda oui: self.action_enregistre(True) if oui is not None else None)
            return
        texte = lecture.texte()
        cible = self.chemin.resolve()        # à travers un lien : c'est le fichier visé qu'on écrit, le lien reste
        try:
            # remplacement atomique dans le même dossier : jamais de cours à moitié écrit, un seul changement pour
            # Syncthing
            descripteur, temporaire = tempfile.mkstemp(dir=cible.parent, prefix=".", suffix=".logbook-tmp")
            with os.fdopen(descripteur, "w", encoding="utf-8") as sortie:
                sortie.write(texte)
            # mkstemp crée en 0600 : le fichier garde ses droits (0644 pour un nouveau)
            os.chmod(temporaire, cible.stat().st_mode & 0o7777 if cible.exists() else 0o644)
            os.replace(temporaire, cible)
        except OSError as erreur:
            self.app.notify(f"Enregistrement impossible : {erreur}", severity="error", timeout=5)
            return
        self.source = texte
        lecture.modifie = False
        self._oublie_copie(lecture.doc)
        self.etat()
        self.app.notify("Enregistré.", timeout=2)

    def apres_confirmation(self, suite) -> None:
        """Lance `suite` tout de suite s'il n'y a rien à enregistrer ; sinon le panneau d'Aether d'abord : o
        enregistre puis continue, n jette les modifications (retour au fichier enregistré) puis continue, Échap ne
        fait rien."""
        lecture = self.lecture
        if not lecture.modifie:
            suite()
            return

        def choisi(choix: str | None) -> None:
            if choix == "enregistre":
                self.action_enregistre()
                if lecture.modifie:          # l'écriture a échoué : on ne sort pas
                    return
            elif choix == "abandonne":
                lecture.doc.jette()
                self._oublie_copie(lecture.doc)
                self.propage(lecture)
            else:
                return
            suite()

        self.app.push_screen(ConfirmeModifs(), choisi)

    def apres_tout(self, suite) -> None:
        """apres_confirmation pour chaque document modifié, l'un après l'autre (tout quitter)."""
        lecture = next((l for l in self.lectures() if l.modifie), None)
        if lecture is None:
            suite()
            return
        self._va(lecture)
        self.apres_confirmation(lambda: self.apres_tout(suite))

    def action_recherche(self, onglet: str = "contenu") -> None:
        """Ctrl+K : le panneau Recherche d'Aether sur tous les cours ; le résultat choisi s'ouvre à sa ligne."""
        panneau = self._recherche(onglet)
        self.app.push_screen(panneau, lambda resultat: self._ouvre_resultat(resultat, panneau.decoupe))

    def _ouvre_resultat(self, resultat, decoupe: str | None = None) -> None:
        """`decoupe` : choisi avec Ctrl+V / Ctrl+S, il s'ouvre dans une nouvelle fenêtre à droite / en dessous."""
        if not resultat or (decoupe and not self.action_decoupe(decoupe)):
            return
        chemin, ligne = resultat
        lecture = self.lecture
        if Path(chemin).resolve() == self.chemin.resolve():
            if ligne is None:
                self.focus_lecture()
                return
            cible = ligne - lecture.doc.frontmatter()
            if lecture.mode != "lecture":
                lecture.ligne_ed, lecture.col_ed = max(cible, 0), 0
                lecture._reconstruit()
            else:
                lecture._place(lecture._rang_de(cible))
            return

        self.avant_de_changer(lambda: self._bascule(Path(chemin), ligne))

    # ── les cours ouverts (en-tête) ──────────────────────────────────────────────────────────────
    def tampons(self) -> list[Path]:
        """Les cours ouverts dans la session, dans l'ordre des onglets ; partagés par tous les lecteurs (l'app)."""
        if not hasattr(self.app, "_tampons"):
            self.app._tampons, self.app._tampons_pos = [], {}
        return self.app._tampons

    def _memorise(self, lecture: Lecture | None = None) -> None:
        """Retient la ligne du curseur (dans le fichier) : on retrouve le cours là où on l'a laissé."""
        lecture = lecture or self.lecture
        ligne = lecture.ligne_fichier()
        if ligne is not None:
            self.tampons()
            self.app._tampons_pos[lecture.doc.chemin.resolve()] = ligne

    def _bascule(self, chemin: Path, ligne: int | None = None, lecture: Lecture | None = None) -> None:
        """Ouvre `chemin` dans la fenêtre ; déjà ouvert dans une autre, c'est le même document."""
        from . import cours

        lecture = lecture or self.lecture
        self._memorise(lecture)
        if ligne is None:
            ligne = getattr(self.app, "_tampons_pos", {}).get(chemin.resolve())
        doc = next((d for d in self.documents() if d.chemin.resolve() == chemin.resolve()), None)
        neuf = doc is None
        if neuf:
            doc = Document(chemin)
            doc.module, doc.chapitre = cours.rattache(self.store, chemin)
        lecture.charge(doc, ligne)
        if lecture is self.lecture:
            self._arrive()
        self.etat()
        if neuf:
            self._propose_copie(lecture)

    def _rang(self) -> int:
        return next((n for n, t in enumerate(self.tampons()) if t.resolve() == self.chemin.resolve()), 0)

    def action_onglet(self, pas: int) -> None:
        tampons = self.tampons()
        if len(tampons) > 1:
            cible = tampons[(self._rang() + pas) % len(tampons)]
            self.avant_de_changer(lambda: self._bascule(cible))

    def ferme_onglet(self, chemin: Path) -> None:
        tampons = self.tampons()
        rang = next((n for n, t in enumerate(tampons) if t.resolve() == chemin.resolve()), None)
        if rang is None:
            return
        montrent = [l for l in self.lectures() if l.doc.chemin.resolve() == chemin.resolve()]
        if not montrent:
            del tampons[rang]
            self.query_one(Onglets).refresh()
            return

        def ferme() -> None:
            del tampons[rang]
            if tampons:
                # comme NeoVim : on passe à l'onglet voisin (celui de gauche s'il n'y en a plus à droite) ; les fenêtres
                # restent en place
                for lecture in montrent:
                    self._bascule(tampons[min(rang, len(tampons) - 1)], lecture=lecture)
            else:
                self.app.pop_screen()

        self._va(montrent[0] if self.lecture not in montrent else self.lecture)
        self.apres_confirmation(ferme)

    def action_ferme_onglet(self) -> None:
        self.ferme_onglet(self.chemin)

    def action_ferme_autres(self) -> None:
        montres = {d.chemin.resolve() for d in self.documents()}
        self.tampons()[:] = [t for t in self.tampons() if t.resolve() in montres]
        self.query_one(Onglets).refresh()

    def action_quitter(self) -> None:
        # plusieurs fenêtres : q ferme celle où l'on est (:q) ; la dernière quitte le cours
        if len(self.lectures()) > 1:
            self.ferme_fenetre(self.lecture)
        else:
            self.apres_confirmation(self._quitte)

    def _quitte(self) -> None:
        from . import cours
        from .quiz import QuizScreen

        if cours.questions(self.chemin):
            self.app.switch_screen(QuizScreen(self.store, self.chemin, self.module, self.chapitre))
        else:
            self.app.pop_screen()
            self.app.notify("Pas de « Question de vérification » dans ce cours : pas de questionnaire.", timeout=3)

    def action_quitter_sans_quiz(self) -> None:
        self.apres_tout(self.app.pop_screen)
