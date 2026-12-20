"""Le lecteur de cours, au design d'Aether (20/12/2026, Divin).

« Logbook devient aussi un lecteur de texte MD, au même design qu'Aether, contrôle total. » Relevé sur Aether lui-même
(profil d'essai, 20/12) : titres précédés d'un ▼ de couleur, code en ligne sur un aplat, citations à barre ┃, tableaux
en │, trait ─ pleine largeur, mini-carte des titres dans la marge gauche, ligne du curseur marquée ▶, barre d'état en
bas (nom, mots, pourcentage, aide). Le widget Markdown de Textual n'a pas été pris : ni ligne curseur, ni pliage, ni
marge — d'où un rendu maison, ligne par ligne (Line API : seules les lignes visibles sont dessinées).

En quittant (q / Échap) : le questionnaire de fin de cours s'il y a des questions (voir cours.py). Édition : plus tard.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.geometry import Size
from textual.screen import Screen
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widgets import Static

from .themes import couleur as _t

MARGE = 7            # la mini-carte des titres tient dans les 7 premières colonnes, comme dans Aether
LARGEUR_MAX = 110    # au-delà, une ligne de lecture devient pénible à suivre

_TITRE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_TRAIT = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
_PUCE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(\[[ xX]\]\s+)?(.*)$")
_CLOTURE = re.compile(r"^\s*(```|~~~)")
# en ligne : `code`, **gras**, *italique*, ==surligné==, [[lien|alias]], [texte](url)
_EN_LIGNE = re.compile(
    r"(`[^`]+`|\*\*[^*]+\*\*|__[^_]+__|==[^=]+==|\[\[[^\]]+\]\]|\[[^\]]+\]\([^)]+\)|(?<![\w*])\*[^*\s][^*]*\*(?!\w)|(?<!\w)_[^_\s][^_]*_(?!\w))"
)


@dataclass
class Ligne:
    texte: Text
    titre: int = -1       # index du titre si la ligne EST un titre
    section: int = -1     # index du titre sous lequel elle se trouve


def _couleur_titre(niveau: int) -> str:
    return {1: "$primary", 2: "$secondary", 3: "$accent"}.get(niveau, "$info")


def en_ligne(source: str, style: str = "$text") -> Text:
    """Le markdown en ligne d'une phrase en Text Rich (couleurs du thème)."""
    texte = Text(style=_t(style))
    position = 0
    for m in _EN_LIGNE.finditer(source):
        texte.append(source[position:m.start()])
        bout = m.group(0)
        if bout.startswith("`"):
            texte.append(bout[1:-1], style=_t("$success on $element"))
        elif bout.startswith(("**", "__")):
            texte.append(bout[2:-2], style="bold")
        elif bout.startswith("=="):
            texte.append(bout[2:-2], style=_t("$bg on $warning"))
        elif bout.startswith("[["):
            cible = bout[2:-2]
            texte.append(cible.split("|", 1)[-1], style=_t("underline $info"))
        elif bout.startswith("["):
            texte.append(bout[1:bout.index("]")], style=_t("underline $info"))
        else:
            texte.append(bout[1:-1], style="italic")
        position = m.end()
    texte.append(source[position:])
    return texte


def _sans_commentaires(source: str) -> list[str]:
    """Frontmatter et commentaires HTML (le « Lu par logbook » du bloc Progression) ne se lisent pas."""
    if source.startswith("---\n"):
        fin = source.find("\n---", 4)
        if fin != -1:
            source = source[fin + 4:]
    source = re.sub(r"<!--.*?-->", "", source, flags=re.DOTALL)
    return source.splitlines()


class Lecture(ScrollView, can_focus=True):
    """Le texte du cours. K haut, L bas (touches de NeoVim de Divin), Entrée plie le titre sous le curseur."""

    BINDINGS = [
        Binding("k,up", "bouge(-1)", "Haut", show=False),
        Binding("l,down", "bouge(1)", "Bas", show=False),
        Binding("ctrl+u,pageup", "demi(-1)", "Demi-page haut", show=False),
        Binding("ctrl+d,pagedown,space", "demi(1)", "Demi-page bas", show=False),
        Binding("g,home", "extremite(0)", "Début", show=False),
        Binding("G,shift+g,end", "extremite(1)", "Fin", show=False),
        Binding("enter,tab", "plie", "Plier le titre"),
        Binding("K,shift+k", "titre(-1)", "Titre précédent", show=False),
        Binding("L,shift+l", "titre(1)", "Titre suivant", show=False),
    ]

    DEFAULT_CSS = """
    Lecture { height: 1fr; background: $lb-bg; }
    """

    def __init__(self, source: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.brut = _sans_commentaires(source)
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

    def _colonne(self) -> tuple[int, int]:
        """(retrait, largeur) de la colonne de lecture : centrée dans ce qui reste après la marge."""
        reste = max(20, self._utile() - MARGE - 2)
        largeur = min(LARGEUR_MAX, reste)
        return MARGE + (reste - largeur) // 2, largeur

    def _construit(self) -> None:
        self._largeur = self._utile()
        retrait, largeur = self._colonne()
        console = self.app.console
        lignes: list[Ligne] = []
        titres: list[tuple[int, str]] = []
        section = -1
        cache_niveau = None          # niveau d'un titre plié : on saute jusqu'au titre de niveau égal ou supérieur

        def ajoute(texte: Text, **champs) -> None:
            if cache_niveau is None:
                lignes.append(Ligne(texte, section=section, **champs))

        def blanc() -> None:
            if cache_niveau is None and lignes and lignes[-1].texte.plain.strip():
                lignes.append(Ligne(Text(""), section=section))

        def enveloppe(texte: Text, largeur_ligne: int, prefixe: Text | None = None, suite: Text | None = None) -> None:
            for n, morceau in enumerate(texte.wrap(console, max(10, largeur_ligne))):
                tete = (prefixe if n == 0 else suite) or Text("")
                ajoute(Text.assemble(tete, morceau))

        i, brut = 0, self.brut
        while i < len(brut):
            ligne = brut[i]
            m = _TITRE.match(ligne)
            if m:
                niveau = len(m.group(1))
                if cache_niveau is not None and niveau <= cache_niveau:
                    cache_niveau = None
                index = len(titres)
                titres.append((niveau, m.group(2)))
                if cache_niveau is None:
                    blanc()
                    section = index
                    plie = index in self.plies
                    couleur = _couleur_titre(niveau)
                    texte = Text.assemble(
                        ("▶ " if plie else "▼ ", _t(couleur)), en_ligne(m.group(2), f"bold {couleur}"),
                        (" …" if plie else "", _t("$muted")),
                    )
                    for n, morceau in enumerate(texte.wrap(console, largeur)):
                        lignes.append(Ligne(morceau if n == 0 else Text.assemble("  ", morceau), titre=index if n == 0 else -1, section=index))
                    lignes.append(Ligne(Text(""), section=index))
                    if plie:
                        cache_niveau = niveau
                i += 1
                continue
            if cache_niveau is not None:
                i += 1
                continue
            if not ligne.strip():
                blanc()
                i += 1
                continue
            if _CLOTURE.match(ligne):
                code = []
                i += 1
                while i < len(brut) and not _CLOTURE.match(brut[i]):
                    code.append(brut[i])
                    i += 1
                i += 1
                fond = _t("$text on $element")
                for c in code or [""]:
                    c = c.replace("\t", "    ")
                    ajoute(Text(" " + c[:largeur - 2].ljust(largeur - 1), style=fond))
                blanc()
                continue
            if _TRAIT.match(ligne):
                blanc()
                ajoute(Text("─" * largeur, style=_t("$border")))
                blanc()
                i += 1
                continue
            if ligne.lstrip().startswith("|"):
                table = []
                while i < len(brut) and brut[i].lstrip().startswith("|"):
                    table.append(brut[i].strip().strip("|"))
                    i += 1
                self._table(table, largeur, ajoute)
                blanc()
                continue
            if ligne.lstrip().startswith(">"):
                bloc = []
                while i < len(brut) and brut[i].lstrip().startswith(">"):
                    bloc.append(re.sub(r"^\s*>\s?", "", brut[i]))
                    i += 1
                barre = Text("┃ ", style=_t("$accent"))
                for morceau in bloc:
                    morceau = re.sub(r"^\[!(\w+)\][+-]?\s*", lambda c: c.group(1).upper() + " — ", morceau)
                    if morceau.strip():
                        enveloppe(en_ligne(morceau), largeur - 2, barre, barre)
                    else:
                        ajoute(barre.copy())
                blanc()
                continue
            p = _PUCE.match(ligne)
            if p:
                decalage = len(p.group(1).replace("\t", "    ")) // 2
                if p.group(3):
                    coche = p.group(3).strip()[1] in "xX"
                    marque = Text("☑ " if coche else "☐ ", style=_t("$success" if coche else "$muted"))
                elif p.group(2)[0].isdigit():
                    marque = Text(p.group(2) + " ", style=_t("$primary"))
                else:
                    marque = Text("• ", style=_t("$primary"))
                tete = Text.assemble("  " * decalage, marque)
                corps = p.group(4)
                i += 1
                # suite de l'élément sur les lignes suivantes (texte en retrait, sans puce)
                while i < len(brut) and brut[i].strip() and not _PUCE.match(brut[i]) and brut[i].startswith((" ", "\t")) \
                        and not _TITRE.match(brut[i].strip()):
                    corps += " " + brut[i].strip()
                    i += 1
                enveloppe(en_ligne(corps), largeur - len(tete.plain), tete, Text(" " * len(tete.plain)))
                continue
            paragraphe = [ligne.strip()]
            i += 1
            while i < len(brut) and brut[i].strip() and not any(
                r.match(brut[i]) for r in (_TITRE, _TRAIT, _PUCE, _CLOTURE)
            ) and not brut[i].lstrip().startswith(("|", ">")):
                paragraphe.append(brut[i].strip())
                i += 1
            enveloppe(en_ligne(" ".join(paragraphe)), largeur)
        while lignes and not lignes[-1].texte.plain.strip():
            lignes.pop()
        self.lignes, self.titres = lignes, titres
        self._retrait = retrait
        self._largeur_col = largeur
        self.curseur = min(self.curseur, max(0, len(lignes) - 1))
        self.virtual_size = Size(self._largeur, len(lignes))
        self.refresh()
        self.screen.etat()

    def _table(self, table: list[str], largeur: int, ajoute) -> None:
        rangs = [[c.strip() for c in rang.split("|")] for rang in table]
        separateur = [n for n, r in enumerate(rangs) if all(re.fullmatch(r":?-{2,}:?", c) for c in r if c)]
        rangs_texte = [r for n, r in enumerate(rangs) if n not in separateur]
        if not rangs_texte:
            return
        colonnes = max(len(r) for r in rangs_texte)
        cellules = [[en_ligne(r[c]) if c < len(r) else Text("") for c in range(colonnes)] for r in rangs_texte]
        largeurs = [max(len(rang[c].plain) for rang in cellules) for c in range(colonnes)]
        # trop large : on rogne les colonnes les plus larges jusqu'à ce que ça tienne
        while sum(largeurs) + 3 * colonnes + 1 > largeur and max(largeurs) > 6:
            largeurs[largeurs.index(max(largeurs))] -= 1
        bord = _t("$border")
        for n, rang in enumerate(cellules):
            ligne = Text("│ ", style=bord)
            for c, cellule in enumerate(rang):
                cellule = cellule.copy()
                cellule.truncate(largeurs[c], overflow="ellipsis", pad=True)
                if n == 0 and separateur:
                    cellule.stylize("bold")
                ligne.append_text(cellule)
                ligne.append(" │ ", style=bord)
            ajoute(ligne)
            if n == 0 and separateur:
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
        for rang, (index, (niveau, _)) in enumerate(titres):
            longueur = max(1, 4 - niveau)
            if index == actuel:
                carte[haut + rang] = Text(" " + "━" * (longueur + 1), style=_t("$primary"))
            else:
                carte[haut + rang] = Text(" " * (5 - longueur - 2) + " " + "─" * longueur, style=_t("$muted"))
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
        marge.truncate(MARGE - 2, pad=True)
        ligne.append_text(marge)
        ligne.append(" " * (self._retrait - MARGE + 2))
        if index < len(self.lignes):
            contenu = self.lignes[index].texte.copy()
            if index == self.curseur:
                ligne.right_crop(2)
                ligne.append("▶ ", style=_t("bold $primary"))
                contenu.truncate(self._largeur_col, pad=True)
                contenu.stylize(_t("on $element"))
            ligne.append_text(contenu)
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

    def pourcentage(self) -> int:
        if len(self.lignes) <= 1:
            return 100
        return round(100 * self.curseur / (len(self.lignes) - 1))


class LecteurScreen(Screen):
    """Le cours en plein écran. q / Échap : on le quitte, et le questionnaire de fin de cours suit s'il y en a un."""

    BINDINGS = [
        Binding("q,escape", "quitter", "Quitter → questionnaire"),
        Binding("Q,shift+q", "quitter_sans_quiz", "Quitter sans questionnaire", show=False),
    ]

    DEFAULT_CSS = """
    LecteurScreen { background: $lb-bg; }
    #lecteur-etat { height: 1; background: $lb-panel; }
    """

    def __init__(self, store, chemin: Path, module=None, chapitre=None) -> None:
        super().__init__()
        self.store, self.chemin, self.module, self.chapitre = store, Path(chemin), module, chapitre
        try:
            self.source = self.chemin.read_text(encoding="utf-8")
        except OSError as erreur:
            self.source = f"# Cours illisible\n\n{erreur}"
        self.mots = len(re.findall(r"\w+", "\n".join(_sans_commentaires(self.source))))

    def compose(self) -> ComposeResult:
        yield Lecture(self.source, id="lecture")
        yield Static("", id="lecteur-etat")

    def on_mount(self) -> None:
        self.query_one(Lecture).focus()

    def etat(self) -> None:
        """Barre d'état façon Aether : marque, mode, nom du cours… à droite mots, pourcentage, touches."""
        try:
            barre = self.query_one("#lecteur-etat", Static)
            lecture = self.query_one(Lecture)
        except Exception:
            return
        nom = re.sub(r"^\(\w\)\s*", "", self.chemin.stem)
        gauche = Text.assemble(
            (" logbook ", _t("bold $primary on $panel")), (" LECTURE ", _t("bold $bg on $primary")),
            ("  " + nom, _t("$text-soft on $panel")),
        )
        droite = Text.assemble(
            (f"{self.mots} mots  {lecture.pourcentage()}%  ", _t("$muted on $panel")),
            ("Entrée", _t("bold $text on $panel")), (" plier  ", _t("$muted on $panel")),
            ("q", _t("bold $text on $panel")), (" questionnaire ", _t("$muted on $panel")),
        )
        place = max(1, barre.size.width - len(gauche.plain) - len(droite.plain))
        barre.update(Text.assemble(gauche, (" " * place, _t("on $panel")), droite))

    def action_quitter(self) -> None:
        from . import cours
        from .quiz import QuizScreen

        if cours.questions(self.chemin):
            self.app.switch_screen(QuizScreen(self.store, self.chemin, self.module, self.chapitre))
        else:
            self.app.pop_screen()
            self.app.notify("Pas de « Question de vérification » dans ce cours : pas de questionnaire.", timeout=3)

    def action_quitter_sans_quiz(self) -> None:
        self.app.pop_screen()
