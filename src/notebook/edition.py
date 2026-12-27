"""(C) Les touches d'écriture de l'éditeur : ÉDITION (le NORMAL de vim) et VISUEL (27/12/2026, Divin).

Une commande de vim est une phrase, pas une touche : [nombre] opérateur [nombre] mouvement. « d3w », « ci( », « 2>> », « yap »
sont le même mécanisme ; chaque mouvement ajouté marche donc aussitôt avec tous les opérateurs, seul, et en VISUEL.
Les flèches de Divin : J gauche, K haut, L bas, M droite."""

from __future__ import annotations

import re

PAS = 4                                # >> et <<, comme Tab en INSERTION
_SUITE = object()                      # la commande n'est pas finie : on attend la touche suivante
_MOT, _GRAND_MOT = re.compile(r"\w+|[^\w\s]+"), re.compile(r"\S+")
_COUPLES = {"(": "()", ")": "()", "b": "()", "[": "[]", "]": "[]", "{": "{}", "}": "{}", "<": "<>", ">": "<>"}

# ce qui ouvre une ligne et doit rester hors des marques de mise en forme : retrait, citation, puce ou numéro, case, #
_TETE = re.compile(r"\s*(?:>\s?)*(?:(?:[-*+]|\d+[.)])\s+(?:\[.\]\s+)?|#{1,6}\s+)?")
_GUILLEMETS = ("'", '"')


def _dedans(ligne: str, c: int, ouvre: str, ferme: str) -> bool:
    pile = []
    for n, car in enumerate(ligne):
        if car == ouvre:
            pile.append(n)
        elif car == ferme and pile:
            if pile.pop() <= c <= n:
                return True
    return False


def _analyse(jetons: list[str], visuel: bool = False):
    """(nombre ou None, opérateur ou None, le reste), ou _SUITE s'il manque une touche."""
    i, nombres, operateur = 0, [], None
    while True:
        chiffres = ""
        while i < len(jetons) and jetons[i] in tuple("0123456789") and (chiffres or jetons[i] != "0"):
            chiffres += jetons[i]
            i += 1
        if chiffres:
            nombres.append(int(chiffres[:4]))
        if i == len(jetons):
            return _SUITE
        if visuel or operateur or jetons[i] not in ("d", "c", "y", "<", ">"):
            break
        operateur = jetons[i]
        i += 1
    reste = jetons[i:]
    if len(reste) == 1 and (reste[0] in ("f", "F", "t", "T") or (reste[0] == "r" and not operateur)
                            or (reste[0] in ("i", "a") and (operateur or visuel))):
        return _SUITE
    nombre = None
    for valeur in nombres:
        nombre = min((nombre or 1) * valeur, 9999)            # 2d3w = d6w
    return nombre, operateur, reste


class Edition:
    """Mêlée à Lecture, qui apporte brut, ligne_ed, col_ed, mode et l'affichage."""

    # ce que d, c, y et x ont pris : commun à tout l'éditeur, on le colle dans une autre fenêtre
    _presse: list[str] = []
    _presse_entiere = True          # des lignes entières (dd, V) se collent en dessous ; un bout de ligne, sur place
    _derniere = None                # la dernière modification (touches, frappe) : « . » la refait, dans toutes les notes
    _dernier_f = None               # le dernier f / t : ; et , le refont

    def _neuf_edition(self) -> None:
        self._attente: list[str] = []                 # la commande en cours de frappe, montrée dans la barre d'état
        self._frappe: list | None = None              # ce qu'on écrit depuis la commande, pour « . »
        self._voulue: int | None = None               # la colonne qu'on garde en montant et descendant
        self._ancre: tuple[int, int] | None = None    # VISUEL : l'autre bout de la sélection
        self._par_lignes = False                       # V : des lignes entières

    # ── ÉDITION ────────────────────────────────────────────────────────────────────────────────
    def _touche_edition(self, touche: str, car: str | None) -> bool:
        if touche == "escape":
            if self._attente:
                self._attente = []                     # commande commencée : Échap l'oublie, sans sortir
            else:
                # comme Aether : sortir de l'écriture avec des modifications demande d'abord quoi en faire
                self.screen.apres_confirmation(self.sors_edition)
            return True
        if touche == "space" and not self._attente:
            self.app.call_later(self.app.action_which_key)
            return True
        self._attente.append(car if car is not None else touche)
        jetons = self._attente
        fait = self._commande(jetons)
        if fait is _SUITE:
            return True
        self._attente = []
        if fait == "change":
            self._note_change(jetons)
        # une lettre sans commande ne s'écrit pas : on est en ÉDITION
        return bool(fait) or car is not None

    def _note_change(self, jetons) -> None:
        frappe: list = []
        Edition._derniere = (jetons, frappe)
        self._frappe = frappe if self.mode == "insertion" else None

    def _refait_change(self, fois: int) -> None:
        if Edition._derniere is None:
            self.app.notify("Rien à répéter.", timeout=2)
            return
        jetons, frappe = Edition._derniere
        for _ in range(min(fois, 200)):
            if isinstance(jetons, tuple):
                self._refait_visuel(*jetons)
            else:
                self._commande(jetons)
            for touche, car in frappe:
                self._borne()
                if self.mode != "insertion":
                    break
                if touche == "coller":
                    self._insere_colle(car)
                else:
                    self._touche_insertion(touche, car)
            if self.mode == "insertion":
                self._touche_insertion("escape", None)
            self._borne()

    def _refait_visuel(self, lignes: int, colonnes: int, par_lignes: bool, nombre: int | None, reste) -> None:
        """« . » après une sélection : la même étendue, à partir du curseur."""
        l, c = self.ligne_ed, self.col_ed
        self.mode, self._ancre, self._par_lignes = "visuel", (l, c), par_lignes
        self.ligne_ed = min(l + lignes - 1, len(self.brut) - 1)
        self.col_ed = c + colonnes - 1 if lignes == 1 else colonnes - 1
        self._borne()
        self._commande_visuel(nombre, reste)

    def _commande(self, jetons: list[str]):
        """Exécute la phrase. _SUITE : incomplète ; "change" : a modifié le texte ; faux : ne veut rien dire ici."""
        phrase = _analyse(jetons)
        if phrase is _SUITE:
            return _SUITE
        nombre, operateur, reste = phrase
        fois, cle, b = nombre or 1, reste[0], self.brut
        ici = (self.ligne_ed, self.col_ed)
        if operateur:
            if cle == operateur:
                zone = ((ici[0], 0), (min(ici[0] + fois - 1, len(b) - 1), 0), True)
            else:
                zone = self._zone(reste, nombre, operateur)
            if zone is None:
                return True
            self._opere(operateur, *zone, bouge=cle != operateur)
            return True if operateur == "y" else "change"
        but = self._but(reste, nombre)
        if but is not None:
            if but:
                self.ligne_ed, self.col_ed = but[:2]
            if cle not in ("k", "l", "up", "down"):
                self._voulue = None
            return True
        self._voulue = None
        ligne, col = b[ici[0]], ici[1]
        raccourci = {"D": "d$", "C": "c$", "Y": "y$", "S": "cc"}.get(cle)
        if raccourci:
            return self._commande([*(str(nombre) if nombre else ""), *raccourci])
        if cle in ("x", "X", "s"):
            debut, fin = (max(col - fois, 0), col) if cle == "X" else (col, min(col + fois, len(ligne)))
            if debut < fin or cle == "s":
                self._opere("c" if cle == "s" else "d", (ici[0], debut), (ici[0], fin), False, dehors=False)
                return "change"
            return True
        if cle in ("i", "a", "I", "A"):
            self._instantane()
            self.mode = "insertion"
            self.col_ed = {"i": col, "a": min(col + 1, len(ligne)), "I": len(ligne) - len(ligne.lstrip()),
                           "A": len(ligne)}[cle]
            return "change"
        if cle in ("o", "O"):
            from .lecteur import _suite_liste

            self._instantane()
            suite = _suite_liste(ligne) if cle == "o" else ""
            self.ligne_ed += cle == "o"
            b.insert(self.ligne_ed, suite)
            self.col_ed = len(suite)
            self.mode = "insertion"
            self._touche_change()
            return "change"
        if cle in ("p", "P"):
            if not self._presse:
                self.app.notify("Rien à coller. Pour le texte d'une autre appli : Ctrl+Maj+V.", timeout=3)
                return True
            self._instantane()
            if self._presse_entiere:
                self.ligne_ed += cle == "p"
                b[self.ligne_ed:self.ligne_ed] = list(self._presse) * fois
                self.col_ed = 0
            else:
                place = min(self.col_ed + (cle == "p"), len(b[self.ligne_ed]))
                morceaux = ("\n".join(self._presse) * fois).split("\n")
                self.col_ed = max(self._colle(self.ligne_ed, place, morceaux) - 1, 0)
            self._touche_change()
            return "change"
        if cle == "r":
            nouveau = reste[1]
            if len(nouveau) != 1 or col + fois > len(ligne):
                return True
            self._instantane()
            b[ici[0]] = ligne[:col] + nouveau * fois + ligne[col + fois:]
            self.col_ed = col + fois - 1
            self._touche_change()
            return "change"
        if cle == "~":
            if not ligne:
                return True
            self._instantane()
            b[ici[0]] = ligne[:col] + ligne[col:col + fois].swapcase() + ligne[col + fois:]
            self.col_ed = col + fois
            self._touche_change()
            return "change"
        if cle == "J":
            return "change" if self._joint(ici[0], ici[0] + max(fois - 1, 1)) else True
        if cle in ("v", "V"):
            self.mode = "visuel"
            self._ancre, self._par_lignes = ici, cle == "V"
            return True
        if cle == ".":
            self._refait_change(fois)
            return True
        if cle in ("u", "ctrl+r"):
            for _ in range(min(fois, 200)):
                sources = (self._annule, self._refait) if cle == "u" else (self._refait, self._annule)
                self._annuler(*sources)
                if not sources[0]:
                    break
            return True
        return False

    # ── les mouvements ──────────────────────────────────────────────────────────────────────────
    def _but(self, reste: list[str], nombre: int | None):
        """Où mène le mouvement : (ligne, colonne, "avant" | "sur" | "lignes") ; () s'il ne mène nulle part ; None si ce
        n'est pas un mouvement. « avant » : l'opérateur s'arrête avant cette case, « sur » : il la prend."""
        b, l, c = self.brut, self.ligne_ed, self.col_ed
        cle, fois, fin = reste[0], nombre or 1, len(self.brut) - 1
        if cle in ("j", "left"):
            return (l, max(c - fois, 0), "avant")
        if cle in ("m", "right"):
            return (l, min(c + fois, len(b[l])), "avant")
        if cle in ("k", "up", "l", "down", "ctrl+u", "ctrl+d", "pageup", "pagedown"):
            if cle.startswith(("ctrl", "page")):
                fois *= max(1, self.size.height // 2)
            haut = cle in ("k", "up", "ctrl+u", "pageup")
            cible = max(l - fois, 0) if haut else min(l + fois, fin)
            if cible == l:
                return ()
            if self._voulue is None:
                self._voulue = c
            return (cible, self._voulue, "lignes")
        if cle in ("0", "home"):
            return (l, 0, "avant")
        if cle == "^":
            return (l, len(b[l]) - len(b[l].lstrip()), "avant")
        if cle in ("$", "end"):
            l = min(l + fois - 1, fin)
            return (l, len(b[l]), "avant")
        if cle == "g":                 # g seul, comme en LECTURE ; gg marche donc aussi
            return (min(fois - 1, fin), 0, "lignes")
        if cle == "G":
            return (min(nombre - 1, fin) if nombre else fin, 0, "lignes")
        if cle in ("w", "b", "e", "W", "B", "E"):
            motif, pas = (_GRAND_MOT if cle.isupper() else _MOT), cle.lower()
            for _ in range(fois):
                l, c = {"w": self._mot_suivant, "b": self._mot_avant, "e": self._fin_mot}[pas](l, c, motif)
            return (l, c, "sur" if pas == "e" else "avant")
        if cle in ("{", "}"):
            pas = 1 if cle == "}" else -1
            for _ in range(fois):
                l += pas
                while 0 < l < fin and b[l].strip():
                    l += pas
                l = min(max(l, 0), fin)
            return (l, len(b[l]) if pas > 0 and b[l].strip() else 0, "avant")
        if cle in (";", ","):
            if Edition._dernier_f is None:
                return ()
            sorte, car = Edition._dernier_f
            return self._cherche_car(sorte if cle == ";" else sorte.swapcase(), car, fois, True)
        if cle in ("f", "F", "t", "T"):
            if len(reste[1]) != 1:
                return ()
            Edition._dernier_f = (cle, reste[1])
            return self._cherche_car(cle, reste[1], fois)
        return None

    def _cherche_car(self, sorte: str, car: str, fois: int, encore: bool = False):
        ligne, c = self.brut[self.ligne_ed], self.col_ed
        avant = sorte.islower()
        if encore and sorte in "tT":
            c += 1 if avant else -1               # ; après t : pas la même case une deuxième fois
        places = [n for n, x in enumerate(ligne) if x == car and (n > c if avant else n < c)]
        if len(places) < fois:
            return ()
        place = places[fois - 1] if avant else places[-fois]
        place += {"t": -1, "T": 1}.get(sorte, 0)
        return (self.ligne_ed, place, "sur" if avant else "avant")

    def _mot_suivant(self, l: int, c: int, motif) -> tuple[int, int]:
        b = self.brut
        suite = next((m.start() for m in motif.finditer(b[l]) if m.start() > c), None)
        while suite is None:
            if l == len(b) - 1:
                return l, len(b[l])
            l += 1
            suite = 0 if not b[l] else next((m.start() for m in motif.finditer(b[l])), None)
        return l, suite

    def _mot_avant(self, l: int, c: int, motif) -> tuple[int, int]:
        b = self.brut
        avant = [m.start() for m in motif.finditer(b[l]) if m.start() < c]
        while not avant:
            if l == 0:
                return 0, 0
            l -= 1
            avant = [0] if not b[l] else [m.start() for m in motif.finditer(b[l])]
        return l, avant[-1]

    def _fin_mot(self, l: int, c: int, motif) -> tuple[int, int]:
        b = self.brut
        fin = next((m.end() - 1 for m in motif.finditer(b[l]) if m.end() - 1 > c), None)
        while fin is None:
            if l == len(b) - 1:
                return l, max(len(b[l]) - 1, 0)
            l += 1
            fin = next((m.end() - 1 for m in motif.finditer(b[l])), None)
        return l, fin

    # ── ce que prend un opérateur ───────────────────────────────────────────────────────────────
    def _objet(self, autour: bool, quoi: str):
        """iw aw, i" a", i( a(, ip ap… : ((ligne, début), (ligne, fin exclue), lignes entières), ou None."""
        from .socle import _word_bounds

        b, l, c = self.brut, self.ligne_ed, self.col_ed
        ligne = b[l]
        if quoi == "w":
            bornes = _word_bounds(ligne, c, autour)
        elif quoi == "W":
            m = next((m for m in _GRAND_MOT.finditer(ligne) if m.end() > c), None)
            bornes = m and (m.start(), m.end() + (len(ligne[m.end():]) - len(ligne[m.end():].lstrip()) if autour else 0))
        elif quoi == "p":
            vide = not ligne.strip()
            debut = fin = l
            while debut > 0 and (not b[debut - 1].strip()) == vide:
                debut -= 1
            while fin < len(b) - 1 and (not b[fin + 1].strip()) == vide:
                fin += 1
            while autour and fin < len(b) - 1 and (not b[fin + 1].strip()) != vide:
                fin += 1
            return (debut, 0), (fin, 0), True
        elif quoi in _COUPLES:
            ouvre, ferme = _COUPLES[quoi]
            debut, profondeur = c, 0
            # pas dans une paire : la suivante sur la ligne, comme NeoVim
            if not _dedans(ligne, c, ouvre, ferme):
                debut = ligne.find(ouvre, c)
            while debut >= 0 and not (ligne[debut:debut + 1] == ouvre and profondeur == 0):
                profondeur += (ligne[debut:debut + 1] == ferme and debut != c) - (ligne[debut:debut + 1] == ouvre)
                debut -= 1
            fin, profondeur = debut + 1, 0
            while fin < len(ligne) and not (ligne[fin] == ferme and profondeur == 0):
                profondeur += (ligne[fin] == ouvre) - (ligne[fin] == ferme)
                fin += 1
            bornes = None if debut < 0 or fin >= len(ligne) else (debut, fin + 1) if autour else (debut + 1, fin)
        elif quoi in tuple("\"'`*_~"):
            # en Markdown les marques sont des guillemets : ci* change le mot en gras, da` enlève le code et ses `
            marque = f"({re.escape(quoi)}{'' if quoi in _GUILLEMETS else '+'})(.{'*' if quoi in _GUILLEMETS else '+'}?)"
            m = next((m for m in re.finditer(marque + r"\1", ligne) if m.end() > c), None)
            bornes = m and (m.span() if autour else m.span(2))
            if m and autour:                                   # avec l'espace d'après, sinon celui d'avant
                debut, fin = bornes
                while fin < len(ligne) and ligne[fin].isspace():
                    fin += 1
                while fin == bornes[1] and debut and ligne[debut - 1].isspace():
                    debut -= 1
                bornes = debut, fin
        else:
            bornes = None
        return ((l, bornes[0]), (l, bornes[1]), False) if bornes else None

    def _zone(self, reste: list[str], nombre: int | None, operateur: str):
        if reste[0] in ("i", "a"):
            return self._objet(reste[0] == "a", reste[1])
        b, ici = self.brut, (self.ligne_ed, self.col_ed)
        if operateur == "c" and reste[0] in ("w", "W") and b[ici[0]][ici[1]:ici[1] + 1].strip():
            reste = ["e" if reste[0] == "w" else "E"]          # cw s'arrête à la fin du mot, sans l'espace (vim)
            if re.match(r"\w(?!\w)|[^\w\s](?![^\w\s])" if reste[0] == "e" else r"\S(?!\S)", b[ici[0]][ici[1]:]) \
                    and (nombre or 1) == 1:
                return ici, (ici[0], ici[1] + 1), False        # un mot d'une lettre : e irait au suivant
        but = self._but(reste, nombre)
        self._voulue = None
        if not but:
            return None
        sorte, but = but[2], but[:2]
        debut, fin = sorted((ici, but))
        if sorte == "lignes" or operateur in ("<", ">"):
            return (debut[0], 0), (fin[0], 0), True
        if sorte == "sur":
            return debut, (fin[0], fin[1] + 1), False
        if reste[0] in ("w", "W") and fin[0] > debut[0] and not b[debut[0]] and (nombre or 1) == 1:
            return ((debut[0], 0), (debut[0], 0), operateur != "c")        # ligne vide
        if reste[0] in ("w", "W") and fin[0] > debut[0]:
            # dw sur le dernier mot : jusqu'au bout de la ligne, sans avaler la suivante
            derniere = fin[0] - 1 if not b[fin[0]][:fin[1]].strip() else fin[0]
            fin = (derniere, len(b[derniere])) if derniere < fin[0] else fin
        elif fin[1] == 0 and fin[0] > debut[0]:
            if not b[debut[0]][:debut[1]].strip():
                return (debut[0], 0), (fin[0] - 1, 0), True     # d} depuis le début d'un paragraphe : ses lignes
            fin = (fin[0] - 1, len(b[fin[0] - 1]))
        if debut == fin and operateur == "d" and reste[0] in ("w", "W") and not b[debut[0]]:
            return debut, debut, True                           # dw sur une ligne vide : elle part
        return debut, fin, False

    def _prend(self, morceaux: list[str], entiere: bool, dehors: bool = True) -> None:
        Edition._presse, Edition._presse_entiere = morceaux, entiere
        if dehors:
            self.app.copy_to_clipboard("\n".join(morceaux))      # aussi dans les autres applis, comme dans lgb

    def _texte_entre(self, debut: tuple[int, int], fin: tuple[int, int]) -> list[str]:
        b, (l1, c1), (l2, c2) = self.brut, debut, fin
        return [b[n][c1 if n == l1 else 0:c2 if n == l2 else None] for n in range(l1, l2 + 1)]

    def _opere(self, operateur: str, debut, fin, lignes: bool, bouge: bool = True, dehors: bool = True) -> None:
        b, (l1, c1), (l2, c2) = self.brut, debut, fin
        self._voulue = None
        if operateur in ("<", ">"):
            self._decale(l1, l2, 1 if operateur == ">" else -1)
            return
        if debut == fin and not lignes:                         # rien à prendre : le presse-papiers garde ce qu'il a
            if operateur == "c":
                self._instantane()
                self.ligne_ed, self.col_ed, self.mode = l1, c1, "insertion"
            return
        self._prend(b[l1:l2 + 1] if lignes else self._texte_entre(debut, fin), lignes, dehors)
        if operateur == "y":
            if bouge:
                self.ligne_ed, self.col_ed = l1, self.col_ed if lignes else c1
            return
        self._instantane()
        if lignes and operateur == "d":
            del b[l1:l2 + 1]
            if not b:
                b.append("")
            self.ligne_ed = min(l1, len(b) - 1)
            self.col_ed = len(b[self.ligne_ed]) - len(b[self.ligne_ed].lstrip())
        elif lignes:
            retrait = b[l1][:len(b[l1]) - len(b[l1].lstrip())]
            b[l1:l2 + 1] = [retrait]
            self.ligne_ed, self.col_ed = l1, len(retrait)
        else:
            b[l1:l2 + 1] = [b[l1][:c1] + b[l2][c2:]]
            self.ligne_ed, self.col_ed = l1, c1
        if operateur == "c":
            self.mode = "insertion"
        self._touche_change()

    def _decale(self, l1: int, l2: int, sens: int, fois: int = 1) -> None:
        self._instantane()
        b = self.brut
        for n in range(l1, l2 + 1):
            for _ in range(fois):
                if sens > 0:
                    b[n] = " " * PAS + b[n] if b[n].strip() else b[n]
                else:
                    b[n] = b[n][1:] if b[n].startswith("\t") else b[n][min(PAS, len(b[n]) - len(b[n].lstrip(" "))):]
        self.ligne_ed, self.col_ed = l1, len(b[l1]) - len(b[l1].lstrip())
        self._touche_change()

    def _joint(self, l1: int, l2: int) -> bool:
        b, l2 = self.brut, min(l2, len(self.brut) - 1)
        if l2 <= l1:
            return False
        self._instantane()
        for _ in range(l2 - l1):
            suite = b.pop(l1 + 1).lstrip()
            col = len(b[l1].rstrip())
            b[l1] = b[l1].rstrip() + (" " if suite and b[l1].strip() else "") + suite
            self.col_ed = col
        self.ligne_ed = l1
        self._touche_change()
        return True

    # ── VISUEL (27/12, Divin) ────────────────────────────────────────────────────────────────────
    # Les touches du champ de saisie de lgb (ui.VimKeys) : v par caractères, V par lignes, o change de bout, y d c, et
    # Espace pour la mise en forme (code, gras, italique, barré), avec les mêmes lettres et la même fonction.
    def _bornes_visuel(self) -> tuple[tuple[int, int], tuple[int, int]]:
        """(ligne, colonne) de début et de fin, fin exclue ; le caractère sous le curseur est pris, comme dans vim."""
        (l1, c1), (l2, c2) = sorted((self._ancre, (self.ligne_ed, self.col_ed)))
        if self._par_lignes:
            return (l1, 0), (l2, len(self.brut[l2]))
        return (l1, min(c1, len(self.brut[l1]))), (l2, min(c2 + 1, len(self.brut[l2])))

    def _selection(self) -> dict[int, tuple[int, int]]:
        """Colonnes sélectionnées de chaque ligne du texte ; pendant un remplacement, le passage dont on décide."""
        r = self.recherche
        if r and r.get("etape") == "choix" and r["file"]:
            n, col = r["file"][0]
            return {n: (col, col + len(r["texte"]))}
        if self.mode != "visuel" or self._ancre is None:
            return {}
        (l1, c1), (l2, c2) = self._bornes_visuel()
        return {n: (c1 if n == l1 else 0, c2 if n == l2 else len(self.brut[n])) for n in range(l1, l2 + 1)}

    def _sors_visuel(self, ou: tuple[int, int] | None = None) -> None:
        self.mode, self._ancre = "edition", None
        self._attente = []
        if ou is not None:
            self.ligne_ed, self.col_ed = ou

    def _colle(self, ligne: int, col: int, morceaux: list[str] | None = None) -> int:
        """Insère `morceaux` (par défaut ce que d / y ont pris) dans la ligne ; rend la colonne où il finit."""
        b, morceaux = self.brut, list(self._presse if morceaux is None else morceaux)
        avant, apres = b[ligne][:col], b[ligne][col:]
        morceaux[0] = avant + morceaux[0]
        fin = len(morceaux[-1])
        morceaux[-1] += apres
        b[ligne:ligne + 1] = morceaux
        self.ligne_ed = ligne + len(morceaux) - 1
        return fin

    def on_paste(self, event) -> None:
        """Ctrl+Maj+V, ou le clic du milieu : le texte d'une autre appli. En INSERTION au curseur, en ÉDITION après lui
        (comme p), en VISUEL à la place de la sélection."""
        event.stop()
        event.prevent_default()
        texte = event.text.replace("\r\n", "\n").replace("\r", "\n")
        # un copier depuis un terminal ou un PDF traîne des caractères de contrôle invisibles : pas dans la note
        texte = "".join(c for c in texte if c in "\n\t" or c.isprintable() or c in "\u200d\ufe0f\u00a0\u202f\u2009")
        if not texte:
            return
        if self.recherche and not self.recherche["fixee"]:
            etape = self.recherche.get("etape")
            if etape == "par":
                self.recherche["par"] += texte.split("\n")[0]
                self.screen.etat()
            elif etape != "choix":
                self.recherche["texte"] += texte.split("\n")[0]
                self._trouve()
            return
        if self.mode == "lecture":
            self.app.notify("Rien n'est collé en LECTURE : i pour écrire, puis colle.", severity="warning", timeout=3)
            return
        if self._frappe is not None:
            self._frappe.append(("coller", texte))           # « . » refait aussi le collage
        else:
            self._instantane()
        self._insere_colle(texte)
        self._borne()
        self._reconstruit()
        self.screen.propage(self)

    def _insere_colle(self, texte: str) -> None:
        if self.mode == "visuel":
            if self._par_lignes:
                texte = texte.removesuffix("\n")
            self._retire_selection()
            self._sors_visuel()
            col = self.col_ed
        else:
            self._borne()
            col = min(self.col_ed + (self.mode == "edition"), len(self.brut[self.ligne_ed]))
        fin = self._colle(self.ligne_ed, col, texte.split("\n"))
        self.col_ed = fin if self.mode == "insertion" else max(fin - 1, 0)
        self._touche_change()

    def _retire_selection(self) -> None:
        (l1, c1), (l2, c2) = self._bornes_visuel()
        b = self.brut
        b[l1:l2 + 1] = [b[l1][:c1] + b[l2][c2:]]
        self.ligne_ed, self.col_ed = l1, c1

    def _touche_visuel(self, touche: str, car: str | None) -> bool:
        if touche == "escape":
            if self._attente:
                self._attente = []
            else:
                self._sors_visuel()
                self._rend_lecture()
            return True
        if touche == "space" and not self._attente:
            self.app.call_later(self._menu_mise_en_forme)
            return True
        self._attente.append(car if car is not None else touche)
        phrase = _analyse(self._attente, visuel=True)
        if phrase is _SUITE:
            return True
        self._attente = []
        nombre, _, reste = phrase
        etendue = self._etendue(nombre, reste)
        fait = self._commande_visuel(nombre, reste)
        if reste[0] in ("d", "x", "c", "s", "~", "r", "<", ">", "J"):
            self._note_change(etendue)
        return fait or car is not None

    def _etendue(self, nombre: int | None, reste) -> tuple:
        (l1, c1), (l2, c2) = self._bornes_visuel()
        return l2 - l1 + 1, c2 - c1 if l1 == l2 else c2, self._par_lignes, nombre, reste

    def _commande_visuel(self, nombre: int | None, reste: list[str]) -> bool:
        b, cle = self.brut, reste[0]
        if cle == "style":
            self.action_mise_en_forme(reste[1])
            return True
        if cle in ("i", "a"):
            objet = self._objet(cle == "a", reste[1])
            if objet:
                debut, fin, self._par_lignes = objet
                self._ancre = debut
                self.ligne_ed, self.col_ed = fin if self._par_lignes else (fin[0], max(fin[1] - 1, debut[1]))
            return True
        if cle in ("v", "V"):
            if (cle == "V") == self._par_lignes:
                self._sors_visuel()
            else:
                self._par_lignes = cle == "V"
            return True
        if cle == "o":
            ici = (self.ligne_ed, self.col_ed)
            (self.ligne_ed, self.col_ed), self._ancre = self._ancre, ici
            return True
        debut, fin = self._bornes_visuel()
        if cle in ("y", "d", "x", "c", "s"):
            self._opere({"x": "d", "s": "c"}.get(cle, cle), debut, fin, self._par_lignes)
            insere = self.mode == "insertion"
            if cle == "y" and self._par_lignes:
                self.col_ed = 0
            self._sors_visuel()
            if insere:
                self.mode = "insertion"
            elif cle == "y":
                self._rend_lecture()
        elif cle in ("p", "P") and self._presse:
            # remplace la sélection
            self._instantane()
            entiere = self._par_lignes
            self._retire_selection()
            if self._presse_entiere and entiere:
                b[self.ligne_ed:self.ligne_ed + 1] = list(self._presse)
                self._sors_visuel((self.ligne_ed, 0))
            elif self._presse_entiere:
                # des lignes entières à la place d'un bout de ligne : elles se mettent entre les deux moitiés
                avant, apres = b[self.ligne_ed][:self.col_ed], b[self.ligne_ed][self.col_ed:]
                b[self.ligne_ed:self.ligne_ed + 1] = [avant, *self._presse, apres]
                self._sors_visuel((self.ligne_ed + 1, 0))
            else:
                fin = self._colle(self.ligne_ed, self.col_ed)
                self._sors_visuel((self.ligne_ed, max(fin - 1, 0)))
            self._touche_change()
        elif cle == "~" or (cle == "r" and len(reste[1]) == 1):
            self._instantane()
            for n, (a, z) in self._selection().items():
                b[n] = b[n][:a] + (b[n][a:z].swapcase() if cle == "~" else reste[1] * (z - a)) + b[n][z:]
            self._sors_visuel(debut)
            self._touche_change()
        elif cle in ("<", ">"):
            self._decale(debut[0], fin[0], 1 if cle == ">" else -1, nombre or 1)
            self._sors_visuel()
        elif cle == "J":
            self._joint(debut[0], max(fin[0], debut[0] + 1))
            self._sors_visuel()
        else:
            but = self._but(reste, nombre)             # les mêmes mouvements : la sélection suit
            if but:
                self.ligne_ed, self.col_ed = but[:2]
            if cle not in ("k", "l", "up", "down"):
                self._voulue = None
            return but is not None
        return True

    def _rend_lecture(self) -> None:
        """Une sélection faite à la souris depuis la LECTURE y revient, si rien n'a été modifié."""
        if self._de_lecture and not self.modifie:
            self.sors_edition()
        self._de_lecture = False

    def _menu_mise_en_forme(self) -> None:
        from .socle import VISUAL_STYLES, WhichKeyScreen, _wk_key_label

        entrees = [(touche, _wk_key_label(touche), nom, self, f"mise_en_forme({n})")
                   for n, (touche, nom, _marque) in enumerate(VISUAL_STYLES)]
        entrees.append(("r", _wk_key_label("r"), "Retirer la mise en forme", self, "mise_en_forme(-1)"))
        self.app.push_screen(WhichKeyScreen(entrees))

    def action_mise_en_forme(self, rang: int) -> None:
        """Ligne par ligne : une marque Markdown ne passe pas à la ligne. La puce, le # ou le > du début restent dehors :
        « **- point** » n'est plus une liste."""
        from .socle import VISUAL_STYLES, restyle_segment

        if self.mode != "visuel":
            return
        marque = "" if rang < 0 else VISUAL_STYLES[rang][2]
        selection, etendue = self._selection(), self._etendue(None, ("style", rang))
        ou = self._bornes_visuel()[0]
        self._instantane()
        avant = list(self.brut)
        for n, (a, z) in selection.items():
            tete = _TETE.match(self.brut[n])
            a = max(a, tete.end() if tete else 0)
            if a < z:
                self.brut[n], debut = restyle_segment(self.brut[n], a, z, marque)
                if n == ou[0]:
                    # sur le mot, pas sur ses marques : refaire « v i w » puis le même style le retire
                    ou = (n, debut + (len(marque) if marque and self.brut[n].startswith(marque, debut) else 0))
        if self.brut == avant:
            self._annule.pop()
        else:
            self._note_change(etendue)
            self._touche_change()
        self._sors_visuel(ou)
        self._borne()
        self._reconstruit()
        self.screen.propage(self)
