"""Le panneau « Recherche » d'Aether (Ctrl+K), relevé sur Aether en marche le 20/12 (Divin : « les panneaux de
recherche doivent être les mêmes que Aether »).

Géométrie relevée sur un terminal 150 × 45 : panneau de 110 × 25 (73 % de la largeur, 55 % de la hauteur), centré,
sans cadre, sur le fond de la page ; la page voilée autour. De haut en bas : « Recherche » à gauche et « esc » à droite,
trois lignes vides, les onglets « ← Files | Content → » (l'onglet actif en gras primary, le reste muted), une ligne
vide, la saisie suivie d'un █ primary, un trait muted, puis les résultats à gauche (« L15 → texte », numéro muted,
correspondance en gras warning, résultat choisi sur l'aplat de sélection en primary) et l'aperçu à droite après un │
muted (nom du fichier en gras primary, lignes numérotées « │  15 │ »), le compteur « 1/8 » en bas à droite.

Écart assumé : Aether cherche dans un seul carnet ouvert ; ici les résultats viennent de tous les cours, donc chaque
résultat de Contenu porte aussi le nom de son cours (muted), avant le numéro de ligne.
"""

from __future__ import annotations

import re
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Static

from .themes import couleur as _t

LIMITE = 400          # résultats de contenu gardés : au-delà, la liste ne sert plus à rien


class RechercheScreen(ModalScreen[tuple[Path, int] | None]):
    """Rend (fichier, ligne à 0) du résultat choisi, ou None."""

    BINDINGS = [
        Binding("escape", "ferme", "Fermer", show=False),
    ]

    def __init__(self, racine: Path, onglet: str = "contenu") -> None:
        super().__init__()
        self.racine = Path(racine)
        self.onglet = onglet
        self.texte = ""
        self.choix = 0
        self.haut = 0
        # tout le texte des cours chargé une fois (1,2 Mo pour 160 cours) : la recherche suit alors chaque lettre
        self.fichiers: list[tuple[Path, list[str]]] = []
        for chemin in sorted(self.racine.rglob("*.md")):
            if any(part.startswith(".") for part in chemin.relative_to(self.racine).parts):
                continue
            try:
                self.fichiers.append((chemin, chemin.read_text(encoding="utf-8", errors="replace").splitlines()))
            except OSError:
                continue
        self.resultats: list[tuple[Path, int, int, int]] = []      # (fichier, ligne, début, fin de la correspondance)
        self._cherche()

    def compose(self) -> ComposeResult:
        yield Static("", id="recherche-panneau")

    def on_mount(self) -> None:
        from textual.color import Color

        from .themes import current

        # posés en ligne : le CSS de l'app gagne sur celui d'un écran (fond opaque qui cachait la page)
        self.styles.background = Color.parse(current().roles()["veil"]).with_alpha(0.6)
        self.styles.align = ("center", "middle")
        self.query_one("#recherche-panneau").styles.background = current().bg
        self._dessine()

    def on_resize(self, _event) -> None:
        self._dessine()

    # ── recherche ─────────────────────────────────────────────────────────────────────────────
    def _motif(self) -> re.Pattern | None:
        if not self.texte:
            return None
        # casse intelligente, comme la recherche dans le cours
        return re.compile(re.escape(self.texte), 0 if self.texte != self.texte.lower() else re.IGNORECASE)

    def _nom(self, chemin: Path) -> str:
        """Fichiers : le nom du cours d'abord (c'est lui qu'on cherche), son dossier ensuite."""
        dossier = str(chemin.parent.relative_to(self.racine))
        return chemin.stem + ("" if dossier == "." else "  " + dossier)

    def _cherche(self) -> None:
        motif = self._motif()
        resultats = []
        if self.onglet == "fichiers":
            for chemin, _ in self.fichiers:
                nom = self._nom(chemin)
                m = motif.search(nom) if motif else None
                if motif is None or m:
                    resultats.append((chemin, 0, m.start() if m else 0, m.end() if m else 0))
        elif motif is not None:
            for chemin, lignes in self.fichiers:
                for n, ligne in enumerate(lignes):
                    m = motif.search(ligne)
                    if m:
                        resultats.append((chemin, n, m.start(), m.end()))
                        if len(resultats) >= LIMITE:
                            break
                if len(resultats) >= LIMITE:
                    break
        self.resultats = resultats
        self.choix = 0
        self.haut = 0

    # ── dessin ────────────────────────────────────────────────────────────────────────────────
    def _taille(self) -> tuple[int, int]:
        largeur, hauteur = self.size
        return max(60, min(largeur - 4, round(largeur * 110 / 150))), max(14, min(hauteur - 2, round(hauteur * 25 / 45)))

    def _dessine(self) -> None:
        if not self.is_mounted:
            return
        largeur, hauteur = self._taille()
        panneau = self.query_one("#recherche-panneau", Static)
        panneau.styles.width = largeur
        panneau.styles.height = hauteur
        fond = _t("on $bg")
        muted, primary = _t("$muted on $bg"), _t("$primary on $bg")

        def ligne(*morceaux) -> Text:
            t = Text.assemble(*morceaux)
            t.truncate(largeur, pad=True)
            t.stylize_before(fond)          # dessous : l'aplat du résultat choisi reste visible
            return t

        lignes = [
            ligne(("   Recherche", _t("bold $text on $bg")), (" " * max(1, largeur - 12 - 5), fond), ("esc", muted)),
            ligne(), ligne(), ligne(),
        ]
        actif = _t("bold $primary on $bg")
        fichiers, contenu = (actif, muted) if self.onglet == "fichiers" else (muted, actif)
        lignes.append(ligne(("   ← ", muted), ("Fichiers", fichiers), (" | ", muted), ("Contenu", contenu), (" →", muted)))
        lignes.append(ligne())
        lignes.append(ligne(("   ", fond), (self.texte, _t("$text on $bg")), ("█", primary)))
        lignes.append(ligne(("  ", fond), ("─" * (largeur - 4), muted)))
        zone = hauteur - len(lignes) - 2          # le compteur et une ligne vide en bas
        gauche = largeur // 2 - 1                 # la liste ; l'aperçu après le │
        # la liste suit le choix
        if self.choix < self.haut:
            self.haut = self.choix
        elif self.choix >= self.haut + zone:
            self.haut = self.choix - zone + 1
        apercu = self._apercu(largeur - gauche - 4, zone)
        for k in range(zone):
            n = self.haut + k
            if n < len(self.resultats):
                liste = self._resultat(self.resultats[n], gauche - 2, n == self.choix)
            elif k == 0:
                vide = "aucun fichier" if self.onglet == "fichiers" else (
                    "tape pour chercher dans le contenu des cours…" if not self.texte else "aucun résultat")
                liste = Text("  " + vide, style=_t("italic $muted on $bg"))
            else:
                liste = Text("")
            liste.truncate(gauche, pad=True)
            liste.stylize_before(fond)          # dessous : l'aplat du résultat choisi reste visible
            lignes.append(ligne(("  ", fond), liste, ("│", muted), apercu[k] if k < len(apercu) else Text("")))
        compte = f"{self.choix + 1}/{len(self.resultats)}" if self.resultats else "0/0"
        lignes.append(ligne((" " * (largeur - len(compte) - 2), fond), (compte, muted)))
        lignes.append(ligne())
        panneau.update(Text("\n").join(lignes))

    def _resultat(self, resultat, largeur: int, choisi: bool) -> Text:
        chemin, n, debut, fin = resultat
        texte_role = "$primary" if choisi else "$text"
        base = _t(f"{texte_role} on $selection") if choisi else _t(f"{texte_role} on $bg")
        if self.onglet == "fichiers":
            nom = self._nom(chemin)
            t = Text(" " + nom[:debut], style=base)
            t.append(nom[debut:fin], style=_t("bold $warning"))
            t.append(nom[fin:])
            t.stylize(_t("$muted"), 1 + len(chemin.stem), len(t.plain))      # le dossier, en retrait
        else:
            lignes = dict(self.fichiers)[chemin]
            source = lignes[n].strip()
            ecart = len(lignes[n]) - len(lignes[n].lstrip())
            debut, fin = debut - ecart, fin - ecart
            t = Text(" ", style=base)
            t.append(chemin.stem[:16] + " ", style=_t("$muted"))
            t.append(f"L{n + 1} → ", style=_t("$muted"))
            place = largeur - len(t.plain)
            if debut > place // 2:
                # Aether : « ...oi on invente encore une base » — le début rogné pour garder la correspondance
                coupe = debut - place // 3
                source, debut, fin = "..." + source[coupe:], debut - coupe + 3, fin - coupe + 3
            t.append(source[:debut])
            t.append(source[debut:fin], style=_t("bold $warning"))
            t.append(source[fin:])
        if len(t.plain) > largeur:
            t.truncate(largeur - 1)
            t.append("…")
        t.truncate(largeur, pad=True)
        if choisi:
            t.stylize(_t("on $selection"))
        return t

    def _apercu(self, largeur: int, hauteur: int) -> list[Text]:
        """Le fichier du résultat choisi, lignes numérotées « │  15 │ », coupées net à la largeur comme Aether."""
        if not self.resultats:
            return []
        chemin, n, _, _ = self.resultats[self.choix]
        lignes = dict(self.fichiers)[chemin]
        sortie = [Text.assemble(" ", (chemin.stem, _t("bold $primary")))]
        texte_large = max(10, largeur - 7)
        k = max(0, n - 4)
        while len(sortie) < hauteur and k < len(lignes):
            morceaux = [lignes[k][i:i + texte_large] for i in range(0, max(len(lignes[k]), 1), texte_large)]
            for j, morceau in enumerate(morceaux):
                numero = f"{k + 1:>4}" if j == 0 else "    "
                style = _t("bold $text") if k == n else _t("$text")
                # Aether : « │  19 │ texte » — le │ de gauche est le séparateur de la liste
                sortie.append(Text.assemble((f"{numero} │ ", _t("$muted")), (morceau, style)))
                if len(sortie) >= hauteur:
                    break
            k += 1
        return sortie

    # ── touches ───────────────────────────────────────────────────────────────────────────────
    def on_key(self, event) -> None:
        touche = event.key
        car = event.character if event.is_printable and event.character and "+" not in event.key else None
        if touche in ("left", "right", "tab", "shift+tab"):
            self.onglet = "contenu" if self.onglet == "fichiers" else "fichiers"
            self._cherche()
        elif touche in ("down", "ctrl+n", "ctrl+l"):
            self.choix = min(self.choix + 1, max(len(self.resultats) - 1, 0))
        elif touche in ("up", "ctrl+p", "ctrl+k"):
            self.choix = max(self.choix - 1, 0)
        elif touche == "enter":
            # arrêtée AVANT de fermer : sinon cette Entrée filait jusqu'au lecteur ouvert et y repliait le titre
            event.stop()
            event.prevent_default()
            if self.resultats:
                chemin, n, _, _ = self.resultats[self.choix]
                self.dismiss((chemin, n))
            return
        elif touche == "backspace":
            self.texte = self.texte[:-1]
            self._cherche()
        elif car is not None:
            self.texte += car
            self._cherche()
        elif touche != "escape":
            return
        else:
            return
        event.stop()
        event.prevent_default()
        self._dessine()

    def action_ferme(self) -> None:
        self.dismiss(None)
