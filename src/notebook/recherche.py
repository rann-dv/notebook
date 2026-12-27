"""Le panneau « Recherche » d'Aether (Ctrl+K), relevé sur Aether en marche le 20/12 (Divin : « les panneaux de
recherche doivent être les mêmes que Aether »).

Géométrie relevée sur un terminal 150 × 45 (onglet Contenu ; Fichiers : voir _dessine) : panneau de 110 × 25 (73 % de la largeur, 55 % de la hauteur), centré,
sans cadre, sur le fond de la page ; la page voilée autour. De haut en bas : « Recherche » à gauche et « esc » à droite,
trois lignes vides, les onglets « ← Files | Content → » (l'onglet actif en gras primary, le reste muted), une ligne
vide, la saisie suivie d'un █ primary, un trait muted, puis les résultats à gauche (« L15 → texte », numéro muted,
correspondance en gras warning, résultat choisi sur l'aplat de sélection en primary) et l'aperçu à droite après un │
muted (nom du fichier en gras primary, lignes numérotées « │  15 │ »), le compteur « 1/8 » en bas à droite.

Écart assumé : Aether cherche dans un seul carnet ouvert ; ici les résultats viennent de tous les cours, donc chaque
résultat de Contenu porte aussi le nom de son cours (muted), avant le numéro de ligne.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Static

from .themes import couleur as _t

LIMITE = 400          # résultats de contenu gardés : au-delà, la liste ne sert plus à rien


# Notebook ouvre n'importe quel dossier, le dossier personnel compris : on ne descend ni dans les dossiers cachés ni dans
# ceux des paquets, et on s'arrête à une taille que la machine (7,5 Go) porte sans peine.
IGNORES = {"node_modules", "__pycache__", "site-packages", "target", "venv"}
MAX_FICHIERS, MAX_OCTETS = 5000, 40_000_000


def fichiers_md(racine: Path) -> tuple[list[Path], bool]:
    """(les .md sous `racine`, triés ; True si la limite a coupé la liste)."""
    trouves, octets = [], 0
    for dossier, sous, noms in os.walk(racine):
        sous[:] = sorted(d for d in sous if not d.startswith(".") and d not in IGNORES)
        for nom in sorted(noms):
            if not nom.endswith(".md") or nom.startswith("."):
                continue
            chemin = Path(dossier) / nom
            try:
                octets += chemin.stat().st_size
            except OSError:
                continue
            if len(trouves) >= MAX_FICHIERS or octets > MAX_OCTETS:
                return sorted(trouves), True
            trouves.append(chemin)
    return sorted(trouves), False


class RechercheScreen(ModalScreen[tuple[Path, int] | None]):
    """Rend (fichier, ligne à 0) du résultat choisi, ou None."""

    BINDINGS = [
        Binding("escape", "ferme", "Fermer", show=False),
    ]

    MOTS = {"invite": "Chercher un cours...", "taper": "Taper pour chercher un cours...", "aucun": "Aucun cours trouvé"}
    TITRE, INVITE = "Recherche", "Chercher dans le contenu..."
    TAPER, RIEN = "Taper pour chercher dans le contenu...", "Aucun résultat"
    ONGLETS = True

    def __init__(self, racine: Path, onglet: str = "contenu") -> None:
        super().__init__()
        self.racine = Path(racine)
        self.onglet = onglet
        self.texte = ""
        self.decoupe: str | None = None          # Ctrl+V / Ctrl+S : ouvrir dans une nouvelle fenêtre (27/12)
        self.choix = 0
        self.haut = 0
        # tout le texte des cours chargé une fois (1,2 Mo pour 160 cours) : la recherche suit alors chaque lettre
        self.fichiers: list[tuple[Path, list[str]]] = []
        chemins, self.tronque = fichiers_md(self.racine)
        for chemin in chemins:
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
        if self.tronque:
            self.app.notify(f"Dossier très grand : la recherche ne porte que sur {len(self.fichiers)} fichiers.",
                            severity="warning", timeout=5)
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
                nom = chemin.stem
                m = motif.search(nom) if motif else None
                if motif is not None and m:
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
    # Deux formes, relevées sur Aether (Espace f / Espace s, 150 × 45) le 20/12 (Divin : « tu n'as pas recopié
    # exactement les deux états ») :
    # - Fichiers : un panneau ÉTROIT (80 colonnes) sans aperçu ; vide, il ne liste rien (« Type to search files... »)
    #   et ne grandit qu'avec les résultats ;
    # - Contenu : le grand panneau (110 × 25) liste | aperçu, la colonne d'aperçu présente même vide.
    # En haut des deux : une ligne vide, « Recherche » en gras primary à 2 colonnes et « esc » à 2 colonnes du bord
    # droit, deux lignes vides, les onglets à 3 colonnes, une ligne vide, la saisie (vide : son invite muted, sans
    # curseur), le trait. En bas : le compteur (ou « aucun résultat ») calé à 2 colonnes du bord droit, une ligne vide.
    def _taille(self) -> tuple[int, int]:
        largeur, hauteur = self.size
        if self.onglet == "fichiers":
            liste = min(max(len(self.resultats), 1) if self.texte else 1, max(1, round(hauteur * 25 / 45) - 10))
            return max(50, min(largeur - 4, round(largeur * 80 / 150))), 8 + liste + 2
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
        fichiers_ = self.onglet == "fichiers"

        def ligne(*morceaux) -> Text:
            t = Text.assemble(*morceaux)
            t.truncate(largeur, pad=True)
            t.stylize_before(fond)          # dessous : l'aplat du résultat choisi reste visible
            return t

        def a_droite(texte: str) -> Text:
            return ligne((" " * (largeur - len(texte) - 2), fond), (texte, muted))

        lignes = [
            ligne(),
            ligne(("  ", fond), (self.TITRE, _t("bold $primary on $bg")),
                  (" " * max(1, largeur - len(self.TITRE) - 7), fond),
                  ("esc", muted)),
            ligne(), ligne(),
        ]
        actif = _t("bold $primary on $bg")
        fichiers, contenu = (actif, muted) if fichiers_ else (muted, actif)
        lignes.append(ligne(("   ← ", muted), ("Fichiers", fichiers), (" | ", muted), ("Contenu", contenu), (" →", muted))
                      if self.ONGLETS else ligne())
        lignes.append(ligne())
        if self.texte:
            lignes.append(ligne(("   ", fond), (self.texte, _t("$text on $bg")), ("█", primary)))
        else:
            invite = self.MOTS["invite"] if fichiers_ else self.INVITE
            lignes.append(ligne(("   " + invite, muted)))
        lignes.append(ligne(("  ", fond), ("─" * (largeur - 4), muted)))
        zone = hauteur - len(lignes) - 2          # le compteur et une ligne vide en bas
        if self.choix < self.haut:
            self.haut = self.choix
        elif self.choix >= self.haut + zone:
            self.haut = self.choix - zone + 1
        if fichiers_:
            if not self.texte or not self.resultats:
                vide = self.MOTS["taper"] if not self.texte else self.MOTS["aucun"]
                lignes.append(ligne(("   " + vide, muted)))
            for n in range(self.haut, min(len(self.resultats), self.haut + zone)) if self.texte else ():
                lignes.append(ligne(("  ", fond), self._resultat(self.resultats[n], largeur - 6, n == self.choix)))
        else:
            gauche = 56 * largeur // 110             # la liste ; l'aperçu après le │ (colonne 56 sur 110)
            if self.resultats:
                apercu = self._apercu(largeur - gauche - 4, zone)
            else:
                apercu = [Text(" Aperçu", style=_t("$muted")), Text(""),
                          Text(" " + (self.TAPER if not self.texte else self.RIEN), style=_t("$muted"))]
            for k in range(zone):
                n = self.haut + k
                if n < len(self.resultats):
                    liste = self._resultat(self.resultats[n], gauche - 2, n == self.choix)
                elif k == 0 and not self.resultats:
                    liste = Text(" " + (self.TAPER if not self.texte else self.RIEN),
                                 style=_t("$muted on $bg"))
                else:
                    liste = Text("")
                liste.truncate(gauche - 2, pad=True)
                liste.stylize_before(fond)
                lignes.append(ligne(("  ", fond), liste, ("│", muted), apercu[k] if k < len(apercu) else Text("")))
        while len(lignes) < hauteur - 2:
            lignes.append(ligne())
        lignes.append(a_droite(f"{self.choix + 1}/{len(self.resultats)}" if self.resultats else "aucun résultat"))
        lignes.append(ligne())
        panneau.update(Text("\n").join(lignes))

    def _resultat(self, resultat, largeur: int, choisi: bool) -> Text:
        chemin, n, debut, fin = resultat
        texte_role = "$primary" if choisi else "$text"
        base = _t(f"{texte_role} on $selection") if choisi else _t(f"{texte_role} on $bg")
        if self.onglet == "fichiers":
            # le nom seul, comme Aether ; le choisi en gras primary sur l'aplat
            t = Text(" " + chemin.stem, style=_t("bold $primary on $selection") if choisi else _t("$text on $bg"))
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
        elif touche in ("enter", "ctrl+v", "ctrl+s"):
            # arrêtée AVANT de fermer : sinon cette Entrée filait jusqu'au lecteur ouvert et y repliait le titre
            event.stop()
            event.prevent_default()
            if self.resultats:
                chemin, n, _, _ = self.resultats[self.choix]
                self.decoupe = {"ctrl+v": "v", "ctrl+s": "s"}.get(touche)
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


class LiensEntrants(RechercheScreen):
    """Les liens qui mènent à la note ouverte (27/12, Divin) : le panneau Recherche, déjà rempli ; taper le filtre."""

    TITRE, INVITE, TAPER, RIEN = "Liens vers cette note", "Filtrer...", "Aucune note ne pointe ici.", "Aucun résultat"
    ONGLETS = False

    def __init__(self, racine: Path, entrants) -> None:
        self.entrants = [(note, n, lien.debut, lien.fin) for note, n, lien, _ in entrants]
        super().__init__(racine)

    def _cherche(self) -> None:
        self.onglet = "contenu"              # ← → et Tab n'ont rien à changer ici
        motif, lignes = self._motif(), dict(self.fichiers)
        self.resultats = [r for r in self.entrants if r[0] in lignes and r[1] < len(lignes[r[0]])
                          and (motif is None or motif.search(r[0].stem) or motif.search(lignes[r[0]][r[1]]))]
        self.choix = self.haut = 0
