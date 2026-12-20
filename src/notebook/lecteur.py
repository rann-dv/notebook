"""Le lecteur de cours, au design d'Aether (20/12/2026, Divin).

« Logbook devient aussi un lecteur de texte MD, au même design qu'Aether, contrôle total. » Relevé sur Aether lui-même
(profil d'essai, 20/12) : titres précédés d'un ▼ de couleur, code en ligne sur un aplat, citations à barre ┃, tableaux
en │, trait ─ pleine largeur, mini-carte des titres dans la marge gauche, ligne du curseur marquée ▶, barre d'état en
bas (nom, mots, pourcentage, aide). Le widget Markdown de Textual n'a pas été pris : ni ligne curseur, ni pliage, ni
marge — d'où un rendu maison, ligne par ligne (Line API : seules les lignes visibles sont dessinées).

En quittant (q / Échap) : le questionnaire de fin de cours s'il y a des questions (voir cours.py). Édition : plus tard.
"""

from __future__ import annotations

import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.geometry import Size
from textual.screen import ModalScreen, Screen
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widgets import Static
from textual.widget import Widget

from .themes import couleur as _t

MARGE = 7            # la mini-carte des titres tient dans les 7 premières colonnes, comme dans Aether
RETRAIT = 9          # le texte commence colonne 9, le ▶ du curseur en 7-8 (Aether)

_TITRE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_TRAIT = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
_PUCE = re.compile(r"^(\s*)([-*+]|\d+[.)])(\s+)(\[[ xX]\]\s+)?(.*)$")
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


class Lecture(ScrollView, can_focus=True):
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

    def __init__(self, source: str, nom: str = "", **kwargs) -> None:
        super().__init__(**kwargs)
        self.nom = nom
        self._premier = True
        self.entete, self.brut = _decoupe(source)
        self.fin_ligne = source.endswith("\n")
        # LECTURE / ÉDITION / INSERTION (20/12, Divin) : l'édition se fait SUR le rendu du lecteur ; seule la ligne
        # sous le curseur montre ses marques markdown, tout le reste (tableaux, blocs de code…) reste rendu
        self.mode = "lecture"
        self.ligne_ed, self.col_ed = 0, 0
        self.modifie = False
        self._pos: tuple[int, int] | None = None      # (ligne affichée, colonne) du curseur d'édition
        self._annule: list[tuple[list[str], int, int]] = []
        self._refait: list[tuple[list[str], int, int]] = []
        self._attente = ""         # d en attente de dd
        self._registre: list[str] = []
        self._dernier_j = 0.0
        # Recherche dans le cours, comme Aether (/ ? Ctrl+F) : None, ou {texte, sens, fixee, resultats, rang}
        self.recherche: dict | None = None
        self.plies: set[int] = set()
        self.lignes: list[Ligne] = []
        self.titres: list[tuple[int, str]] = []      # (niveau, texte) de chaque titre, dans l'ordre
        self.curseur = 0
        self._largeur = 0
        # posé en ligne : le CSS d'un widget perd contre celui de l'app. Sans ça, la barre verticale mangeait deux
        # colonnes et une barre horizontale parasite apparaissait au-dessus de la barre d'état
        self.styles.overflow_x = "hidden"
        # pas de barre à droite (20/12, Divin : « retire la barre de progression à droite ») : le pourcentage de la
        # barre d'état et la mini-carte des titres disent déjà où on en est
        self.styles.scrollbar_size_vertical = 0

    # ── construction ───────────────────────────────────────────────────────────────────────────
    def on_resize(self) -> None:
        if self._utile() != self._largeur:
            self._construit()

    def _utile(self) -> int:
        """Largeur réellement dessinable : sans la barre de défilement verticale."""
        return self.scrollable_content_region.width or self.size.width

    def _reglage(self, nom: str) -> bool:
        """Un réglage d'affichage du lecteur (~/.config/logbook/panneaux), vrai par défaut."""
        return self.app.module_panels.get(nom, True) if hasattr(self.app, "module_panels") else True

    def _carte_a_gauche(self) -> bool:
        # explorateur ouvert : la mini-carte passe à droite, la barre latérale occupe la gauche (20/12, Divin) ; le
        # réglage enregistré (Espace u c) reste tel quel
        try:
            if self.screen.query_one("#explorateur").display:
                return False
        except Exception:
            pass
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

        origine = [0]           # ligne brute en cours : un bloc (code, tableau, citation) renvoie à sa première ligne

        def ajoute(texte: Text, **champs) -> None:
            champs.setdefault("source", origine[0])
            lignes.append(Ligne(texte, section=section, **champs))

        def emet_actif(texte: Text, **champs) -> None:
            """La ligne éditée, coupée net à la largeur (pas aux mots) : la colonne du curseur se calcule alors
            sans ambiguïté, une ligne de fichier = des tranches de largeur fixe."""
            n = len(texte.plain)
            morceaux = list(texte.divide(range(largeur, n, largeur))) if n > largeur else [texte]
            sous, x = divmod(self.col_ed, largeur)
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
            origine[0] = i
            if edite and i == self.ligne_ed and not _CLOTURE.match(ligne) and not ligne.lstrip().startswith("|"):
                # la ligne éditée (hors tableau et bloc de code, qui la dessinent chez eux) : brute mais colorée
                m = _TITRE.match(ligne)
                if m:
                    titres.append((len(m.group(1)), m.group(2)))
                    section = len(titres) - 1
                emet_actif(_brut_stylise(ligne), **({"titre": section} if m else {}))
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
                                        section=index, source=i - 1))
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
                if edite and self.ligne_ed == debut:
                    emet_actif(_brut_stylise(brut[debut]))       # ```langage, à la place de l'en-tête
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
                    ajoute(Text.assemble(("│ ", bord), texte_code, (" │", bord)))
                    if edite and self.ligne_ed == debut + 1 + k:
                        # le code se lit déjà brut : le curseur se pose dans le cadre, sans rien changer à l'affichage
                        x = len(brut[debut + 1 + k][:self.col_ed].replace("\t", "    "))
                        repere(2 + min(x, interieur - 1))
                if edite and self.ligne_ed == cloture and cloture < len(brut):
                    emet_actif(_brut_stylise(brut[cloture]))     # ``` de fin, à la place du bas du cadre
                else:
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
                self._table(table, largeur, ajoute, brut[debut:i], rang_actif, repere)
                continue
            if ligne.lstrip().startswith(">"):
                # citation façon Tsuzuri : ▎ sur CHAQUE ligne, coupures comprises, texte muted italique. Un callout
                # (> [!note] Titre) : ▎ et « icône Type » en gras dans la couleur de son type, puis le titre, puis le texte
                bloc = []
                while i < len(brut) and brut[i].lstrip().startswith(">") and not (edite and i == self.ligne_ed and bloc):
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
                for morceau in corps:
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
            cible = getattr(self.screen, "ligne_depart", None)
            if cible is not None:
                cible -= len(self.screen.source.splitlines()) - len(self.brut)     # frontmatter caché
                self.curseur = max((n for n, l in enumerate(lignes) if 0 <= l.source <= cible), default=0)
                self.call_after_refresh(self._place, self.curseur)
            else:
                self.curseur = next((n for n, l in enumerate(lignes) if l.titre >= 0), 0)
        self.virtual_size = Size(self._largeur, len(lignes))
        self.refresh()
        self.screen.etat()

    def _table(self, table: list[str], largeur: int, ajoute, bruts=None, actif=None, repere=None) -> None:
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
        def x_curseur() -> int:
            """Colonne à l'écran du curseur posé dans la rangée brute « | a | b | » : la cellule où il tombe, puis
            son décalage dans le texte de la cellule."""
            ligne, col = bruts[actif], self.col_ed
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
            if index == self.curseur and self.mode != "lecture":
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
        """Le fichier tel qu'il sera écrit : frontmatter intact, puis le corps."""
        return self.entete + "\n".join(self.brut) + ("\n" if self.fin_ligne else "")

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
        self._pos = None
        self._construit()
        rang = max((n for n, l in enumerate(self.lignes) if 0 <= l.source <= self.ligne_ed), default=0)
        self._place(rang)

    def _reconstruit(self) -> None:
        self._construit()
        self._place(self.curseur)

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

    def _mot(self, sens: int) -> None:
        """w / b : début du mot suivant / précédent, en passant à la ligne voisine au bout."""
        ligne, col = self.brut[self.ligne_ed], self.col_ed
        if sens > 0:
            m = re.compile(r"(?<!\S)\S|(?<=\W)\w|(?<=\w)[^\w\s]").search(ligne, col + 1)
            if m:
                self.col_ed = m.start()
            elif self.ligne_ed < len(self.brut) - 1:
                self.ligne_ed += 1
                suivante = self.brut[self.ligne_ed]
                self.col_ed = len(suivante) - len(suivante.lstrip())
        else:
            debuts = [m.start() for m in re.finditer(r"\w+|[^\w\s]+", ligne) if m.start() < col]
            if debuts:
                self.col_ed = debuts[-1]
            elif self.ligne_ed > 0:
                self.ligne_ed -= 1
                self.col_ed = len(self.brut[self.ligne_ed])

    def _annuler(self, depuis: list, vers: list) -> None:
        if not depuis:
            self.app.notify("Rien à " + ("annuler." if depuis is self._annule else "refaire."), timeout=2)
            return
        vers.append((list(self.brut), self.ligne_ed, self.col_ed))
        self.brut, self.ligne_ed, self.col_ed = depuis.pop()
        self.modifie = True

    def _touche_edition(self, touche: str, car: str | None) -> bool:
        attente, self._attente = self._attente, ""
        b = self.brut
        if attente == "d":
            if car == "d":
                self._instantane()
                self._registre = [b.pop(self.ligne_ed)]
                if not b:
                    b.append("")
                self._touche_change()
            return True
        if touche == "escape":
            # comme Aether : sortir de l'écriture avec des modifications demande d'abord quoi en faire
            self.screen.apres_confirmation(self.sors_edition)
            return True
        if touche == "space":
            self.app.call_later(self.app.action_which_key)
            return True
        if touche in ("j", "left"):
            self.col_ed -= 1
        elif touche in ("m", "right"):
            self.col_ed += 1
        elif touche in ("k", "up"):
            self.ligne_ed -= 1
        elif touche in ("l", "down"):
            self.ligne_ed += 1
        elif car == "0" or touche == "home":
            self.col_ed = 0
        elif car == "^":
            self.col_ed = len(b[self.ligne_ed]) - len(b[self.ligne_ed].lstrip())
        elif car == "$" or touche == "end":
            self.col_ed = len(b[self.ligne_ed])
        elif car == "g":
            self.ligne_ed, self.col_ed = 0, 0
        elif car == "G":
            self.ligne_ed = len(b) - 1
        elif car == "w":
            self._mot(1)
        elif car == "b":
            self._mot(-1)
        elif car in ("i", "a", "I", "A"):
            self._instantane()
            self.mode = "insertion"
            ligne = b[self.ligne_ed]
            if car == "a":
                self.col_ed = min(self.col_ed + 1, len(ligne))
            elif car == "I":
                self.col_ed = len(ligne) - len(ligne.lstrip())
            elif car == "A":
                self.col_ed = len(ligne)
        elif car in ("o", "O"):
            self._instantane()
            suite = _suite_liste(b[self.ligne_ed]) if car == "o" else ""
            if car == "o":
                self.ligne_ed += 1
            b.insert(self.ligne_ed, suite)
            self.col_ed = len(suite)
            self.mode = "insertion"
            self._touche_change()
        elif car == "x":
            ligne = b[self.ligne_ed]
            if ligne:
                self._instantane()
                b[self.ligne_ed] = ligne[:self.col_ed] + ligne[self.col_ed + 1:]
                self._touche_change()
        elif car == "D":
            self._instantane()
            b[self.ligne_ed] = b[self.ligne_ed][:self.col_ed]
            self._touche_change()
        elif car == "d":
            self._attente = "d"
            return True
        elif car in ("p", "P") and self._registre:
            self._instantane()
            if car == "p":
                self.ligne_ed += 1
            b[self.ligne_ed:self.ligne_ed] = list(self._registre)
            self.col_ed = 0
            self._touche_change()
        elif car == "u":
            self._annuler(self._annule, self._refait)
        elif touche == "ctrl+r":
            self._annuler(self._refait, self._annule)
        else:
            return car is not None      # une lettre sans commande ne s'écrit pas : on est en ÉDITION
        return True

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

    def _touche_recherche(self, touche: str, car: str | None) -> bool:
        """Frappe pendant qu'on écrit la recherche : tout va dans la barre, rien dans le cours."""
        r = self.recherche
        if touche == "escape":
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
        traite = (self._touche_insertion if self.mode == "insertion" else self._touche_edition)(touche, car)
        if not traite:
            # Ctrl+…, Alt+… sans commande ici : comportement habituel (Ctrl+Q, etc.)
            await super()._on_key(event)
            return
        event.stop()
        event.prevent_default()
        if self.mode != "lecture":
            self._borne()
            self._reconstruit()

    def pourcentage(self) -> int:
        if len(self.lignes) <= 1:
            return 100
        return round(100 * self.curseur / (len(self.lignes) - 1))


class ConfirmeModifs(ModalScreen[str | None]):
    """Le panneau « Unsaved Changes » d'Aether, relevé au caractère près (20/12, Divin : « le même panneau ») : 50
    colonnes sur 11 lignes, centré, sans cadre, sur le fond de la page ; derrière, la page voilée. Titre en haut à
    gauche en gras primary, puis centrés : l'alerte en gras warning, la question en texte, les touches en italique
    muted. Rend "enregistre", "abandonne", ou None (Échap : on reste)."""

    BINDINGS = [
        Binding("o,y", "choix('enregistre')", "Enregistrer", show=False),
        Binding("n", "choix('abandonne')", "Abandonner", show=False),
        Binding("escape", "choix('')", "Annuler", show=False),
    ]

    DEFAULT_CSS = """
    ConfirmeModifs { align: center middle; background: $lb-veil 60%; }
    #confirme-modifs { width: 50; height: 11; background: $lb-bg; }
    """

    def compose(self) -> ComposeResult:
        def centre(texte: str, style: str) -> Text:
            return Text(texte.center(50).rstrip(), style=_t(style))

        lignes = [
            Text(""),
            Text("  Modifications non enregistrées", style=_t("bold $primary")),
            Text(""),
            Text(""),
            centre("Tu as des modifications non enregistrées !", "bold $warning"),
            Text(""),
            centre("Les enregistrer avant de sortir ?", "$text"),
            Text(""),
            centre("o: Enregistrer  |  n: Jeter  |  Échap: Annuler", "italic $muted"),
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


class Onglets(Widget):
    """La barre d'onglets façon bufferline de NeoVim (20/12, Divin : « une bufferline visible comme dans nvim »),
    relevée sur la sienne (Tokyo Night) et rapportée au thème : le fond de la barre et des onglets en retrait un ton
    plus sombre que la page, l'onglet du cours ouvert sur le fond de la page, nom en gras italique ; les autres en
    muted ; icône du cours en texte, croix  pour fermer (● s'il y a des modifications non enregistrées). Clic :
    ouvre ; clic sur la croix : ferme. Si les onglets débordent, la barre défile pour garder l'onglet ouvert visible."""

    ICONE, CROIX, MODIFIE = "\U000f0354", "\uea76", "●"

    def _fonds(self) -> tuple[str, str]:
        from textual.color import Color

        from .themes import current

        page = Color.parse(current().bg)
        return page.hex, page.blend(Color(0, 0, 0), 0.27).hex

    def _segments(self) -> list[tuple[Path, Text, int]]:
        """(cours, texte de l'onglet, colonne de la croix dans l'onglet)."""
        ecran = self.screen
        page, retrait = self._fonds()
        actif = ecran.chemin.resolve()
        modifie = ecran.query_one(Lecture).modifie
        segments = []
        for chemin in ecran.tampons():
            ouvert = chemin.resolve() == actif
            fond = f"on {page}" if ouvert else f"on {retrait}"
            onglet = Text(" ", style=fond)
            onglet.append(self.ICONE + " ", style=_t("$text") + " " + fond)
            onglet.append(chemin.stem, style=(_t("bold italic $text") if ouvert else _t("$muted")) + " " + fond)
            onglet.append(" ", style=fond)
            croix = len(onglet.plain)
            onglet.append(self.MODIFIE if ouvert and modifie else self.CROIX,
                          style=(_t("$warning") if ouvert and modifie else _t("$text" if ouvert else "$muted")) + " " + fond)
            onglet.append("  ", style=fond)
            segments.append((chemin, onglet, croix))
        return segments

    def _premier(self, segments) -> int:
        """Premier onglet affiché : on décale tant que l'onglet ouvert dépasse à droite."""
        rang = next((n for n, s in enumerate(segments) if s[0].resolve() == self.screen.chemin.resolve()), 0)
        debut = 0
        while debut < rang and 2 + sum(len(s[1].plain) for s in segments[debut:rang + 1]) > self.size.width:
            debut += 1
        return debut

    def render_line(self, y: int) -> Strip:
        from rich.style import Style
        from textual.strip import Strip

        _, retrait = self._fonds()
        segments = self._segments()
        ligne = Text("  ", style=f"on {retrait}")
        debut = self._premier(segments)
        if debut:
            ligne = Text("‹ ", style=_t("$muted") + f" on {retrait}")
        self._zones = []
        for chemin, onglet, croix in segments[debut:]:
            x = len(ligne.plain)
            self._zones.append((x, x + len(onglet.plain), x + croix, chemin))
            ligne.append_text(onglet)
        ligne.truncate(self.size.width, pad=True)
        ligne.stylize_before(f"on {retrait}")
        return Strip(list(ligne.render(self.app.console)), self.size.width).apply_style(Style.parse(f"on {retrait}"))

    def on_click(self, event) -> None:
        for debut, fin, croix, chemin in getattr(self, "_zones", []):
            if debut <= event.x < fin:
                ecran = self.screen
                if event.x == croix:
                    ecran.ferme_onglet(chemin)
                elif chemin.resolve() != ecran.chemin.resolve():
                    ecran.apres_confirmation(lambda: ecran._bascule(chemin))
                return


class LecteurScreen(Screen):
    """Le cours en plein écran. q / Échap : on le quitte, et le questionnaire de fin de cours suit s'il y en a un."""

    BINDINGS = [
        Binding("i", "editer", "Éditer le cours"),
        Binding("ctrl+s", "enregistre", "Enregistrer", show=False),
        Binding("ctrl+k", "recherche", "Chercher dans tous les cours"),
        # Alt+J / Alt+M : barre latérale ↔ contenu, comme les panneaux du reste de logbook (J gauche, M droite)
        Binding("alt+j", "vers_explorateur", "Barre latérale", show=False),
        Binding("alt+m", "vers_contenu", "Contenu", show=False),
        Binding("ctrl+left", "largeur_barre(-2)", "Barre latérale plus étroite", show=False),
        Binding("ctrl+right", "largeur_barre(2)", "Barre latérale plus large", show=False),
        # Maj+J / Maj+M : onglet précédent / suivant, le Maj+H / Maj+L de LazyVim sur les touches de Divin (K et L
        # majuscules sont déjà le titre précédent / suivant)
        Binding("J,shift+j", "onglet(-1)", "Onglet précédent", show=False),
        Binding("M,shift+m", "onglet(1)", "Onglet suivant", show=False),
        Binding("q,escape", "quitter", "Quitter → questionnaire"),
        Binding("Q,shift+q", "quitter_sans_quiz", "Quitter sans questionnaire", show=False),
    ]

    DEFAULT_CSS = """
    LecteurScreen { background: $lb-bg; }
    #lecteur-etat { height: 1; background: $lb-bg; }
    #lecteur-nom { height: 3; background: $lb-bg; }
    #lecteur-onglets { height: 1; }
    """

    def __init__(self, store, chemin: Path, module=None, chapitre=None, ligne: int | None = None) -> None:
        super().__init__()
        self.ligne_depart = ligne        # ouvert depuis la recherche : le curseur va sur la ligne trouvée
        self.store, self.chemin, self.module, self.chapitre = store, Path(chemin), module, chapitre
        try:
            self.source = self.chemin.read_text(encoding="utf-8")
        except OSError as erreur:
            self.source = f"# Cours illisible\n\n{erreur}"
        self.mots = len(re.findall(r"\w+", "\n".join(_sans_entete(self.source))))

    def compose(self) -> ComposeResult:
        # le nom du fichier, toujours visible en haut quel que soit le défilement (20/12, Divin) : ligne vide, « ▣ nom »
        # colonne 7, ligne vide, comme l'en-tête d'Aether
        from textual.containers import Horizontal, Vertical

        from .explorateur import Explorateur

        racine = getattr(self.store, "notes_root", None) or self.chemin.parent
        # la barre latérale à gauche (Espace e), toute la hauteur sauf la barre d'état, comme dans NeoVim
        with Horizontal(id="lecteur-corps"):
            yield Explorateur(racine, self.chemin, id="explorateur")
            with Vertical(id="lecteur-page"):
                yield Onglets(id="lecteur-onglets")
                yield Static(Text.assemble(
                    "\n" + " " * MARGE, ("▣ ", _t("$primary")), (self.chemin.stem, _t("bold $text")), "\n",
                ), id="lecteur-nom")
                yield Lecture(self.source, id="lecture")
        yield Static("", id="lecteur-etat")

    def on_mount(self) -> None:
        from .explorateur import Explorateur

        self.query_one("#lecteur-corps").styles.height = "1fr"
        explorateur = self.query_one(Explorateur)
        # ouverte ou non, retenu d'un lancement à l'autre (et d'un cours à l'autre) avec les réglages du lecteur
        from .explorateur import etat

        explorateur.display = etat()["ouverte"]
        tampons = self.tampons()
        if not any(t.resolve() == self.chemin.resolve() for t in tampons):
            # un nouveau cours s'ajoute juste après celui qu'on quitte, comme dans NeoVim
            avant = getattr(self.app, "_tampon_actif", None)
            rang = next((n + 1 for n, t in enumerate(tampons) if avant and t.resolve() == avant.resolve()),
                        len(tampons))
            tampons.insert(rang, self.chemin)
        self.app._tampon_actif = self.chemin
        self.query_one(Lecture).focus()

    # Espace e / f / s / « / » : comme <leader>e, <leader>ff, <leader>sg de LazyVim (20/12, Divin : « des trucs comme
    # dans Neovim, pour ouvrir un explorateur à gauche, pour faire une recherche »)
    LEADER_SIMPLES = (
        ("e", "explorateur", "Explorateur des cours"),
        ("f", "recherche('fichiers')", "Chercher un cours"),
        ("s", "recherche('contenu')", "Chercher dans tous les cours"),
        ("slash", "cherche_ici", "Chercher dans ce cours"),
    )

    def focus_lecture(self) -> None:
        self.query_one(Lecture).focus()

    def _montre_explorateur(self, visible: bool) -> None:
        from .explorateur import Explorateur

        explorateur = self.query_one(Explorateur)
        explorateur.display = visible
        lecture = self.query_one(Lecture)
        lecture.refresh()                     # la mini-carte change de côté
        from .explorateur import enregistre_etat

        enregistre_etat(visible, explorateur.largeur)

    def action_vers_explorateur(self) -> None:
        """Alt+J : la barre latérale (ouverte au besoin) prend la main."""
        from .explorateur import Explorateur

        if not self.query_one(Explorateur).display:
            self._montre_explorateur(True)
        self.query_one(Explorateur).focus()

    def action_largeur_barre(self, pas: int) -> None:
        from .explorateur import Explorateur

        explorateur = self.query_one(Explorateur)
        if explorateur.display:
            explorateur.elargit(pas)

    def action_vers_contenu(self) -> None:
        self.focus_lecture()

    def action_explorateur(self) -> None:
        """Espace e : fermée → ouverte et active ; ouverte ailleurs → active ; active → fermée (LazyVim)."""
        from .explorateur import Explorateur

        explorateur = self.query_one(Explorateur)
        if explorateur.display and explorateur.has_focus:
            self._montre_explorateur(False)
            self.focus_lecture()
        else:
            self._montre_explorateur(True)
            explorateur.focus()

    def action_cherche_ici(self) -> None:
        lecture = self.query_one(Lecture)
        lecture.focus()
        lecture.ouvre_recherche(1)

    def on_explorateur_ouvre(self, message) -> None:
        # depuis l'arbre : pas de ligne visée, le cours s'ouvre sur son premier titre
        self._ouvre_resultat((message.chemin, None))

    def etat(self) -> None:
        """Barre d'état façon Aether : marque, mode, nom du cours… à droite mots, pourcentage, touches."""
        try:
            barre = self.query_one("#lecteur-etat", Static)
            lecture = self.query_one(Lecture)
            self.query_one(Onglets).refresh()        # le ● d'un cours modifié
        except Exception:
            return
        # barre d'état d'Aether : tout en muted sur le fond, sauf le badge du mode (gras, fond sur aplat muted)
        badge, role = {
            "edition": (" ÉDITION ", "$primary"), "insertion": (" INSERTION ", "$success"),
        }.get(lecture.mode, (" LECTURE ", "$muted"))
        r = lecture.recherche
        if r:
            # Aether : badge SEARCH (puis SEARCH LOCKED) en gras sur primary, la recherche en gras primary à côté
            badge, role = (" RECHERCHE FIXÉE " if r["fixee"] else " RECHERCHE "), "$primary"
        gauche = Text.assemble((" logbook  ", _t("$muted on $bg")), (badge, _t(f"bold $bg on {role}")))
        if r:
            compte = f" [{r['rang'] + 1}/{len(r['resultats'])}]" if r["fixee"] and r["resultats"] else ""
            gauche.append(f" {'/' if r['sens'] > 0 else '?'}{r['texte']}{compte}", style=_t("bold $primary on $bg"))
            if r["texte"] and not r["resultats"]:
                gauche.append("  aucun résultat", style=_t("$warning on $bg"))
        aide = {
            "lecture": "Entrée plier  i éditer  q questionnaire",
            "edition": "i insérer  dd  u annuler  Échap lecture  Ctrl+S",
            "insertion": "Échap édition  Ctrl+S enregistrer",
        }[lecture.mode]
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
            "Onglets",
            (
                ("d", "ferme_onglet", "Fermer cet onglet"),
                ("o", "ferme_autres", "Fermer les autres onglets"),
            ),
        ),
        "u": (
            "Interface",
            (
                ("c", "carte_cote", "Mini-carte des titres à gauche / à droite"),
                ("t", "tableaux_largeur", "Tableaux pleine largeur / à la largeur du contenu"),
                ("s", "tableaux_style", "Tableaux façon Aether / façon Tsuzuri"),
            ),
        ),
    }

    def action_carte_cote(self) -> None:
        self.query_one(Lecture).action_carte_cote()

    def action_tableaux_largeur(self) -> None:
        self.query_one(Lecture).action_tableaux_largeur()

    def action_tableaux_style(self) -> None:
        self.query_one(Lecture).action_tableaux_style()

    def action_editer(self) -> None:
        """i : ÉDITION sur place, la mise en page du lecteur gardée (20/12, Divin)."""
        self.query_one(Lecture).entre_edition()

    def action_enregistre(self) -> None:
        lecture = self.query_one(Lecture)
        texte = lecture.texte()
        try:
            # remplacement atomique dans le même dossier : jamais de cours à moitié écrit, un seul changement pour
            # Syncthing
            descripteur, temporaire = tempfile.mkstemp(dir=self.chemin.parent, prefix=".", suffix=".logbook-tmp")
            with os.fdopen(descripteur, "w", encoding="utf-8") as sortie:
                sortie.write(texte)
            os.replace(temporaire, self.chemin)
        except OSError as erreur:
            self.app.notify(f"Enregistrement impossible : {erreur}", severity="error", timeout=5)
            return
        self.source = texte
        lecture.modifie = False
        self.etat()
        self.app.notify("Enregistré.", timeout=2)

    def apres_confirmation(self, suite) -> None:
        """Lance `suite` tout de suite s'il n'y a rien à enregistrer ; sinon le panneau d'Aether d'abord : o
        enregistre puis continue, n jette les modifications (retour au fichier enregistré) puis continue, Échap ne
        fait rien."""
        lecture = self.query_one(Lecture)
        if not lecture.modifie:
            suite()
            return

        def choisi(choix: str | None) -> None:
            if choix == "enregistre":
                self.action_enregistre()
                if lecture.modifie:          # l'écriture a échoué : on ne sort pas
                    return
            elif choix == "abandonne":
                lecture.entete, lecture.brut = _decoupe(self.source)
                lecture.modifie = False
            else:
                return
            suite()

        self.app.push_screen(ConfirmeModifs(), choisi)

    def action_recherche(self, onglet: str = "contenu") -> None:
        """Ctrl+K : le panneau Recherche d'Aether sur tous les cours ; le résultat choisi s'ouvre à sa ligne."""
        from .recherche import RechercheScreen

        racine = getattr(self.store, "notes_root", None) or self.chemin.parent
        self.app.push_screen(RechercheScreen(racine, onglet), self._ouvre_resultat)

    def _ouvre_resultat(self, resultat) -> None:
        if not resultat:
            return
        chemin, ligne = resultat
        lecture = self.query_one(Lecture)
        if Path(chemin).resolve() == self.chemin.resolve():
            if ligne is None:
                self.focus_lecture()
                return
            cible = ligne - (len(self.source.splitlines()) - len(lecture.brut))
            if lecture.mode != "lecture":
                lecture.ligne_ed, lecture.col_ed = max(cible, 0), 0
                lecture._reconstruit()
            else:
                lecture._place(max((n for n, l in enumerate(lecture.lignes) if 0 <= l.source <= cible), default=0))
            return

        self.apres_confirmation(lambda: self._bascule(Path(chemin), ligne))

    # ── les onglets (bufferline) ──────────────────────────────────────────────────────────────
    def tampons(self) -> list[Path]:
        """Les cours ouverts dans la session, dans l'ordre des onglets ; partagés par tous les lecteurs (l'app)."""
        if not hasattr(self.app, "_tampons"):
            self.app._tampons, self.app._tampons_pos = [], {}
        return self.app._tampons

    def _memorise(self) -> None:
        """Retient la ligne du curseur (dans le fichier) : on retrouve le cours là où on l'a laissé."""
        lecture = self.query_one(Lecture)
        if lecture.lignes:
            source = lecture.lignes[min(lecture.curseur, len(lecture.lignes) - 1)].source
            if source >= 0:
                self.tampons()
                self.app._tampons_pos[self.chemin.resolve()] = source + len(self.source.splitlines()) - len(lecture.brut)

    def _bascule(self, chemin: Path, ligne: int | None = None) -> None:
        from . import cours

        self._memorise()
        if ligne is None:
            ligne = getattr(self.app, "_tampons_pos", {}).get(chemin.resolve())
        module, chapitre = cours.rattache(self.store, chemin)
        nouveau = LecteurScreen(self.store, chemin, module, chapitre, ligne)
        self.app.switch_screen(nouveau)

    def _rang(self) -> int:
        return next((n for n, t in enumerate(self.tampons()) if t.resolve() == self.chemin.resolve()), 0)

    def action_onglet(self, pas: int) -> None:
        tampons = self.tampons()
        if len(tampons) > 1:
            cible = tampons[(self._rang() + pas) % len(tampons)]
            self.apres_confirmation(lambda: self._bascule(cible))

    def ferme_onglet(self, chemin: Path) -> None:
        tampons = self.tampons()
        rang = next((n for n, t in enumerate(tampons) if t.resolve() == chemin.resolve()), None)
        if rang is None:
            return
        if chemin.resolve() != self.chemin.resolve():
            del tampons[rang]
            self.query_one(Onglets).refresh()
            return

        def ferme() -> None:
            del tampons[rang]
            if tampons:
                # comme NeoVim : on passe à l'onglet voisin (celui de gauche s'il n'y en a plus à droite)
                self._bascule(tampons[min(rang, len(tampons) - 1)])
            else:
                self.app.pop_screen()

        self.apres_confirmation(ferme)

    def action_ferme_onglet(self) -> None:
        self.ferme_onglet(self.chemin)

    def action_ferme_autres(self) -> None:
        self.tampons()[:] = [self.chemin]
        self.query_one(Onglets).refresh()

    def action_quitter(self) -> None:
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
        self.apres_confirmation(self.app.pop_screen)
