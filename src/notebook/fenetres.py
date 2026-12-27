"""(C) Les fenêtres côte à côte de l'éditeur, comme les splits de NeoVim (27/12/2026, Divin).

Toutes les fenêtres sont des sœurs dans UN seul widget, et c'est un arbre à part qui dit où chacune se place : Textual ne
sait pas déplacer un widget d'un conteneur à un autre sans le détruire, et chaque découpe aurait perdu le curseur,
l'annulation et le défilement des fenêtres déjà là. Les séparateurs sont dessinés par ce widget, dans les cases que les
fenêtres laissent libres : c'est ce qui permet de vraies jonctions (├ ┬ ┼) là où deux traits se rencontrent."""

from __future__ import annotations

from rich.text import Text
from textual.geometry import NULL_OFFSET, Region, Size, Spacing
from textual.layout import Layout, WidgetPlacement
from textual.widget import Widget

from .themes import couleur as _t

COTE, DESSOUS = "v", "s"                 # :vsplit (côte à côte) et :split (l'une sous l'autre)
LARGEUR_MIN, HAUTEUR_MIN = 30, 5
_JONCTIONS = {                           # (haut, bas, gauche, droite)
    (True, True, False, False): "│", (False, False, True, True): "─", (True, True, False, True): "├",
    (True, True, True, False): "┤", (False, True, True, True): "┬", (True, False, True, True): "┴",
    (True, True, True, True): "┼",
}


class Noeud:
    """Une découpe : ses enfants (fenêtres ou découpes) se partagent la place selon leur poids."""

    def __init__(self, sens: str, enfants: list) -> None:
        self.sens, self.enfants = sens, enfants
        self.poids = [1] * len(enfants)


def _compte(element, sens: str) -> int:
    """Combien de fenêtres alignées dans ce sens : trois colonnes doivent faire un tiers chacune."""
    if not isinstance(element, Noeud):
        return 1
    comptes = [_compte(e, sens) for e in element.enfants]
    return sum(comptes) if element.sens == sens else max(comptes)


class _Disposition(Layout):
    name = "fenetres"

    def arrange(self, parent, children, size, greedy=True):
        rects = parent.rects(size)[0]
        return [WidgetPlacement(rects[w], NULL_OFFSET, Spacing(), w) for w in children if w in rects]


class Fenetres(Widget):
    ALLOW_SELECT = False                 # tirer un trait à la souris y laissait une case « sélectionnée »
    DEFAULT_CSS = """
    Fenetres { width: 1fr; height: 1fr; }
    """

    def __init__(self, premiere: Widget, **kwargs) -> None:
        super().__init__(premiere, **kwargs)
        self.racine = premiere
        self._disposition = _Disposition()
        self._tire: tuple[Noeud, int] | None = None       # séparateur tenu à la souris

    @property
    def layout(self) -> Layout:
        # pas par le style : Textual n'y accepte que ses dispositions à lui
        return self._disposition

    # ── l'arbre ───────────────────────────────────────────────────────────────────────────────
    def toutes(self) -> list:
        """Les fenêtres, dans l'ordre de lecture."""
        def feuilles(element):
            return [f for e in element.enfants for f in feuilles(e)] if isinstance(element, Noeud) else [element]
        return feuilles(self.racine)

    def _noeuds(self) -> list[Noeud]:
        def descend(element):
            return [element, *(n for e in element.enfants for n in descend(e))] if isinstance(element, Noeud) else []
        return descend(self.racine)

    def _au_dessus(self, element) -> Noeud | None:
        return next((n for n in self._noeuds() if any(e is element for e in n.enfants)), None)

    def _rang(self, noeud: Noeud, element) -> int:
        return next(k for k, e in enumerate(noeud.enfants) if e is element)

    def _remplace(self, ancien, nouveau) -> None:
        parent = self._au_dessus(ancien)
        if parent is None:
            self.racine = nouveau
        else:
            parent.enfants[self._rang(parent, ancien)] = nouveau

    def coupe(self, fenetre, nouvelle, sens: str) -> bool:
        """Ouvre `nouvelle` à droite ou en dessous (splitright et splitbelow, comme LazyVim). Faux, et rien ne change, si
        une fenêtre devenait trop petite pour être lue."""
        avant = [(n, list(n.poids)) for n in self._noeuds()]
        parent = self._au_dessus(fenetre)
        if parent is not None and parent.sens == sens:
            rang = self._rang(parent, fenetre) + 1
            parent.enfants.insert(rang, nouvelle)
            parent.poids.insert(rang, 1)
        else:
            self._remplace(fenetre, Noeud(sens, [fenetre, nouvelle]))
        self._partage()
        rects = self.rects(self.size)[0].values()
        cote = min(r.width for r in rects) if sens == COTE else min(r.height for r in rects)
        if cote < (LARGEUR_MIN if sens == COTE else HAUTEUR_MIN):
            self._ote(nouvelle)
            for noeud, poids in avant:
                noeud.poids = poids
            return False
        self.mount(nouvelle)
        self.redispose()
        return True

    def _ote(self, fenetre) -> None:
        parent = self._au_dessus(fenetre)
        rang = self._rang(parent, fenetre)
        del parent.enfants[rang], parent.poids[rang]
        if len(parent.enfants) == 1:
            reste = parent.enfants[0]
            haut = self._au_dessus(parent)
            if haut is not None and isinstance(reste, Noeud) and reste.sens == haut.sens:
                # une découpe du même sens que celle du dessus : ses enfants y remontent
                rang = self._rang(haut, parent)
                haut.enfants[rang:rang + 1] = reste.enfants
                haut.poids[rang:rang + 1] = reste.poids
            else:
                self._remplace(parent, reste)

    def retire(self, fenetre) -> None:
        self._ote(fenetre)
        self._partage()
        fenetre.remove()
        self.redispose()

    def _partage(self) -> None:
        for noeud in self._noeuds():
            noeud.poids = [_compte(e, noeud.sens) for e in noeud.enfants]

    def egalise(self) -> None:
        self._partage()
        self.redispose()

    def redispose(self) -> None:
        self._clear_arrangement_cache()
        self.refresh(layout=True)

    # ── les places ────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _tailles(noeud: Noeud, longueur: int) -> list[int]:
        libre = max(len(noeud.enfants), longueur - len(noeud.enfants) + 1)
        total = sum(noeud.poids)
        bornes, cumul = [0], 0
        for poids in noeud.poids:
            cumul += poids
            bornes.append(round(libre * cumul / total))
        return [max(1, b - a) for a, b in zip(bornes, bornes[1:])]

    def rects(self, taille: Size) -> tuple[dict, list[tuple[Region, Noeud, int]]]:
        """La place de chaque fenêtre, et les séparateurs : (région, découpe, rang de l'enfant à sa gauche / au-dessus)."""
        places, traits = {}, []

        def pose(element, r: Region) -> None:
            if not isinstance(element, Noeud):
                places[element] = r
                return
            cote = element.sens == COTE
            x, y = r.x, r.y
            for k, t in enumerate(self._tailles(element, r.width if cote else r.height)):
                if k:
                    traits.append((Region(x, y, 1, r.height) if cote else Region(x, y, r.width, 1), element, k - 1))
                    x, y = (x + 1, y) if cote else (x, y + 1)
                pose(element.enfants[k], Region(x, y, t, r.height) if cote else Region(x, y, r.width, t))
                x, y = (x + t, y) if cote else (x, y + t)

        pose(self.racine, Region(0, 0, taille.width, taille.height))
        return places, traits

    def voisine(self, fenetre, cote: str, ligne: int = 0):
        """La fenêtre d'à côté (j gauche, k haut, l bas, m droite) ; s'il y en a plusieurs, celle en face de `ligne`."""
        places = self.rects(self.size)[0]
        ici = places[fenetre]
        px, py = ici.x, ici.y + min(ligne, ici.height - 1)
        point = {"j": (ici.x - 2, py), "m": (ici.right + 1, py), "k": (px, ici.y - 2), "l": (px, ici.bottom + 1)}[cote]
        if cote in "jm" and any(point[1] == t.y for t, n, _ in self.rects(self.size)[1] if n.sens == DESSOUS):
            point = (point[0], point[1] + 1)             # en face d'un trait : la fenêtre juste en dessous
        if cote in "kl" and any(point[0] == t.x for t, n, _ in self.rects(self.size)[1] if n.sens == COTE):
            point = (point[0] + 1, point[1])
        return next((f for f, r in places.items() if r.contains(*point)), None)

    # ── tailles ───────────────────────────────────────────────────────────────────────────────
    def _deplace_trait(self, noeud: Noeud, rang: int, pas: int) -> None:
        cote = noeud.sens == COTE
        places = self.rects(self.size)[0]

        def etendue(element) -> int:
            regions = [places[f] for f in ([element] if not isinstance(element, Noeud) else self._feuilles(element))]
            return max(r.right for r in regions) - min(r.x for r in regions) if cote else \
                max(r.bottom for r in regions) - min(r.y for r in regions)

        tailles = [etendue(e) for e in noeud.enfants]
        mini = LARGEUR_MIN if cote else HAUTEUR_MIN
        planchers = [min(t, mini * _compte(e, noeud.sens) + _compte(e, noeud.sens) - 1)
                     for t, e in zip(tailles, noeud.enfants)]
        pas = max(planchers[rang] - tailles[rang], min(pas, tailles[rang + 1] - planchers[rang + 1]))
        tailles[rang] += pas
        tailles[rang + 1] -= pas
        noeud.poids = tailles
        self.redispose()

    def _feuilles(self, element) -> list:
        return [f for e in element.enfants for f in self._feuilles(e)] if isinstance(element, Noeud) else [element]

    def agrandit(self, fenetre, sens: str, pas: int) -> bool:
        """Plus large (sens v) ou plus haute (sens s) de `pas` cases ; négatif : plus petite."""
        element = fenetre
        while (parent := self._au_dessus(element)) is not None:
            if parent.sens == sens:
                rang = self._rang(parent, element)
                if rang < len(parent.enfants) - 1:
                    self._deplace_trait(parent, rang, pas)
                else:
                    self._deplace_trait(parent, rang - 1, -pas)
                return True
            element = parent
        return False

    def _trait_sous(self, x: int, y: int):
        return next(((n, k) for r, n, k in self.rects(self.size)[1] if r.contains(x, y)), None)

    def on_mouse_down(self, event) -> None:
        self._tire = self._trait_sous(event.x, event.y)
        if self._tire:
            self.capture_mouse()

    def on_mouse_move(self, event) -> None:
        if self._tire:
            region = next((r for r, n, k in self.rects(self.size)[1] if (n, k) == self._tire), None)
            if region is not None:
                pas = event.x - region.x if self._tire[0].sens == COTE else event.y - region.y
                if pas:
                    self._deplace_trait(*self._tire, pas)

    def on_mouse_up(self, _event) -> None:
        if self._tire:
            self._tire = None
            self.release_mouse()

    # ── les traits ────────────────────────────────────────────────────────────────────────────
    def render(self) -> Text:
        traits = self.rects(self.size)[1]
        if not traits:
            return Text("")
        debout, couche = set(), set()
        for r, noeud, _ in traits:
            cases = {(x, y) for x in range(r.x, r.right) for y in range(r.y, r.bottom)}
            (debout if noeud.sens == COTE else couche).update(cases)
        lignes = [[" "] * self.size.width for _ in range(self.size.height)]
        for x, y in debout | couche:
            if (x, y) in debout:
                bras = (True, True, (x - 1, y) in couche, (x + 1, y) in couche)
            else:
                bras = ((x, y - 1) in debout, (x, y + 1) in debout, True, True)
            if y < len(lignes) and x < self.size.width:
                lignes[y][x] = _JONCTIONS[bras]
        return Text("\n".join("".join(ligne) for ligne in lignes), style=_t("$border"), no_wrap=True)
