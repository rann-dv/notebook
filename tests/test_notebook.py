from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Thème, session et copies de secours des tests : jamais dans ~/.local/state ni ~/.config.
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(prefix="notebook-state-")
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="notebook-config-")
from textual import events
from textual.widgets import Input, Static

from notebook import recuperation
from notebook.app import AccueilNotebook, NotebookApp, NoteScreen
from notebook.explorateur import Saisie
from notebook.lecteur import ConfirmeModifs, Lecture, Recuperation
from notebook.socle import WhichKeyScreen


class NotebookTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_note_is_written_and_never_overwritten_silently(self) -> None:
        # nb sans journal : nouvelle note, enregistrée ; changée ailleurs, elle
        # n'est pas écrasée sans demander ; Ctrl+Q ne jette rien sans demander.
        def no_journal():
            raise OSError("pas de journal")

        with tempfile.TemporaryDirectory() as folder:
            app = NotebookApp(no_journal, Path(folder))
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                self.assertIsInstance(app.screen, AccueilNotebook)
                await pilot.press("n", *"idee", "enter")
                await pilot.pause()
                await pilot.pause()
                self.assertIsInstance(app.screen, NoteScreen)
                self.assertEqual(app.screen.query_one(Lecture).mode, "insertion")
                await pilot.press(*"abc", "ctrl+s")
                note = Path(folder) / "idee.md"
                self.assertEqual(note.read_text(encoding="utf-8"), "# idee\n\nabc\n")
                note.write_text("ailleurs\n", encoding="utf-8")
                await pilot.press("d", "ctrl+s")
                await pilot.pause()
                self.assertIsInstance(app.screen, Saisie)
                await pilot.press("escape")
                self.assertEqual(note.read_text(encoding="utf-8"), "ailleurs\n")
                await pilot.press("ctrl+q")
                await pilot.pause()
                self.assertIsInstance(app.screen, ConfirmeModifs)

    async def test_split_windows_share_the_same_note(self) -> None:
        def no_journal():
            raise OSError("pas de journal")

        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "a.md"
            note.write_text("# A\n\nun\n", encoding="utf-8")
            app = NotebookApp(no_journal, Path(folder), note)
            async with app.run_test(size=(140, 40)) as pilot:
                await pilot.pause()
                # AltGr et Maj sont annoncés avant le signe qu'ils servent à écrire : le menu ne doit pas se fermer
                await pilot.press("space", "iso_level3_shift", "vertical_line")
                await pilot.pause()
                gauche, droite = app.screen.lectures()
                self.assertIs(app.screen.lecture, droite)
                await pilot.press("i", "z")
                await pilot.pause()
                self.assertTrue(any("z" in ligne.texte.plain for ligne in gauche.lignes))
                await pilot.press("alt+j")
                self.assertIs(app.screen.lecture, gauche)
                # l'autre fenêtre garde le texte : fermer celle-ci ne demande rien
                await pilot.press("q")
                await pilot.pause()
                self.assertEqual(app.screen.lectures(), [droite])
                self.assertTrue(droite.modifie)
                await pilot.press("ctrl+q")
                await pilot.pause()
                self.assertIsInstance(app.screen, ConfirmeModifs)

    async def test_visual_mode_formats_the_selection(self) -> None:
        def no_journal():
            raise OSError("pas de journal")

        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "a.md"
            note.write_text("un mot\n- point\nfin\n", encoding="utf-8")
            app = NotebookApp(no_journal, Path(folder), note)
            async with app.run_test(size=(100, 30)) as pilot:
                async def tape(*touches) -> None:
                    for touche in touches:
                        await pilot.press(touche)
                        await pilot.pause()

                await pilot.pause()
                lecture = app.screen.lecture
                await tape("e", "g", "v", "i", "w", "space", "g")
                self.assertEqual(lecture.brut[0], "**un** mot")
                await tape("v", "i", "w", "space", "g")
                self.assertEqual(lecture.brut[0], "un mot")
                # la puce reste dehors, sinon ce n'est plus une liste
                await tape("l", "V", "space", "c")
                self.assertEqual(lecture.brut[1], "- `point`")
                await tape("V", "d")
                self.assertEqual(lecture.brut, ["un mot", "fin"])
                self.assertEqual(lecture.mode, "edition")

    async def test_paste_from_another_application(self) -> None:
        def no_journal():
            raise OSError("pas de journal")

        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "a.md"
            note.write_text("un deux\n", encoding="utf-8")
            app = NotebookApp(no_journal, Path(folder), note)
            async with app.run_test(size=(100, 30)) as pilot:
                async def colle(texte: str) -> None:
                    app._driver.send_message(events.Paste(texte))
                    await pilot.pause()
                    await pilot.pause()

                await pilot.pause()
                lecture = app.screen.lecture
                await colle("rien")                       # LECTURE : la note ne change pas
                self.assertEqual(lecture.brut, ["un deux"])
                await pilot.press("i")
                await colle("a\r\nb\x1b ")
                self.assertEqual(lecture.brut, ["a", "b un deux"])
                await pilot.press("c", "escape", "u")
                self.assertEqual(lecture.brut, ["un deux"])
                await pilot.press("v", "i", "w")
                await colle("trois")
                self.assertEqual(lecture.brut, ["trois deux"])

    async def test_unsaved_text_survives_a_crash(self) -> None:
        def no_journal():
            raise OSError("pas de journal")

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            note = Path(folder) / "a.md"
            note.write_text("un\n", encoding="utf-8")
            recuperation.garde(note, "un\n", "un deux\n")
            # la copie d'un programme qui ne tourne plus
            copie = next(recuperation._dossier().glob("*.json"))
            copie.write_text(copie.read_text().replace(recuperation._naissance(os.getpid()), "0"))
            app = NotebookApp(no_journal, Path(folder), note)
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause()
                await pilot.pause()
                self.assertIsInstance(app.screen, Recuperation)
                await pilot.press("o")
                await pilot.pause()
                self.assertEqual(app.screen.lecture.brut, ["un deux"])
                self.assertEqual(note.read_text(encoding="utf-8"), "un\n")
                await pilot.press("ctrl+s")
                self.assertEqual(note.read_text(encoding="utf-8"), "un deux\n")
                self.assertEqual(list(recuperation._dossier().glob("*.json")), [])

    async def test_links_open_the_note_and_come_back(self) -> None:
        def no_journal():
            raise OSError("pas de journal")

        with tempfile.TemporaryDirectory() as folder:
            coffre = Path(folder)
            (coffre / ".obsidian").mkdir()
            (coffre / "sous").mkdir()
            (coffre / "a.md").write_text("[[cible#Le `sudo`|ici]] `[[non]]`\n[[Neuve]]\n", encoding="utf-8")
            (coffre / "sous" / "Cible.md").write_text("# Cible\n\n## Le `sudo`\n", encoding="utf-8")
            app = NotebookApp(no_journal, coffre, coffre / "a.md")
            async with app.run_test(size=(100, 30)) as pilot:
                async def tape(*touches) -> None:
                    for touche in touches:
                        await pilot.press(touche)
                        await pilot.pause()

                await pilot.pause()
                await tape("o")
                self.assertEqual(app.screen.chemin.name, "Cible.md")
                self.assertEqual(app.screen.lecture._ici()[0], 2)
                await tape("ctrl+o")
                self.assertEqual(app.screen.chemin.name, "a.md")
                await tape("l", "o", "escape")
                self.assertFalse((coffre / "Neuve.md").exists())
                await tape("o", "o")
                self.assertEqual(app.screen.chemin.name, "Neuve.md")

    async def test_vim_sentences(self) -> None:
        # [nombre] opérateur mouvement ; résultats relevés dans NeoVim
        def no_journal():
            raise OSError("pas de journal")

        texte = 'un deux trois\n\nfoo (a, b(c)) "cite" x\nfin'
        cas = {
            "yyp": 'un deux trois\n' + texte,
            "3dd": "fin",
            "d2w": texte.replace("un deux ", "", 1),
            "cwNEUF^": texte.replace("un", "NEUF", 1),
            "cwA^w.": texte.replace("un deux", "A A", 1),
            "wciwX^": texte.replace("deux", "X", 1),
            "yiw3P": "ununun" + texte,
            "3G$bbdi\"": texte.replace("cite", "", 1),
            "3Gwwci(N^": texte.replace("a, b(c)", "N", 1),
            "dapu": texte,
            "Vd.": texte.split("\n", 2)[2],
            ">>": "    " + texte,
            "rZ": "Z" + texte[1:],
            "2Jx": texte.replace("un deux trois\n", "un deux troi", 1),
        }
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "a.md"
            note.write_text(texte + "\n", encoding="utf-8")
            app = NotebookApp(no_journal, Path(folder), note)
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause()
                lecture = app.screen.lecture
                for touches, attendu in cas.items():
                    with self.subTest(touches):
                        lecture.brut = texte.split("\n")
                        lecture.entre_edition()
                        lecture.ligne_ed = lecture.col_ed = 0
                        for car in touches:
                            touche = {"^": "escape", " ": "space"}.get(car, car)
                            await lecture._on_key(events.Key(touche, None if car == "^" else car))
                        self.assertEqual("\n".join(lecture.brut), attendu)
                lecture.modifie = False

    async def test_mouse_and_replace(self) -> None:
        def no_journal():
            raise OSError("pas de journal")

        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "a.md"
            note.write_text("un **gras** mot\nchat Chat chat\n", encoding="utf-8")
            app = NotebookApp(no_journal, Path(folder), note)
            async with app.run_test(size=(100, 30)) as pilot:
                async def tape(*touches) -> None:
                    for touche in touches:
                        await pilot.press(touche)
                        await pilot.pause()

                await pilot.pause()
                lecture = app.screen.lecture
                await tape("e", "G")
                # les ** sont cachées sur la ligne où l'on n'est pas : la souris vise ce qu'on voit
                x = lecture._retrait + lecture.lignes[0].texte.plain.index("gras")
                await pilot.click(lecture, offset=(x, 0))
                self.assertEqual((lecture.ligne_ed, lecture.col_ed), (0, 5))
                await tape("G")
                await pilot.click(lecture, offset=(x, 0), times=2)
                self.assertEqual(lecture._selection(), {0: (5, 9)})
                await tape("escape", "G", "space", "r", *"chat", "enter", *"loup", "enter", "n", "t")
                self.assertEqual(lecture.brut[1], "chat loup loup")
                await tape("u")
                self.assertEqual(lecture.brut[1], "chat Chat chat")

    async def test_checkbox_completion_rename_and_session(self) -> None:
        from notebook import liens

        def no_journal():
            raise OSError("pas de journal")

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            coffre = Path(folder) / "coffre"
            (coffre / ".obsidian").mkdir(parents=True)
            note, cible = coffre / "a.md", coffre / "Réseau.md"
            note.write_text("- [ ] tâche\n`[[Réseau]]`\n", encoding="utf-8")
            cible.write_text("# R\n", encoding="utf-8")
            app = NotebookApp(no_journal, coffre, note)
            async with app.run_test(size=(140, 40)) as pilot:
                async def tape(*touches) -> None:
                    for touche in touches:
                        await pilot.press(touche)
                        await pilot.pause()
                    await pilot.pause()

                await pilot.pause()
                await tape("x")
                self.assertTrue(note.read_text(encoding="utf-8").startswith("- [x] tâche"))
                await tape("e", "G", "o", *"[[res")
                await tape("enter", "escape", "ctrl+s")
                self.assertEqual(note.read_text(encoding="utf-8").splitlines()[2], "[[Réseau]]")
                await tape("escape", "space", "vertical_line")
                app.screen._bascule(cible)
                await pilot.pause()

            # renommer : le lien suit, l'exemple en `code` reste
            avant = liens.vers(cible, coffre)
            nouveau = cible.rename(coffre / "TCP IP.md")
            corrections = liens.a_corriger(avant, cible, nouveau, coffre)
            texte, compte = liens.corrige(note.read_text(encoding="utf-8"), corrections[note])
            self.assertEqual((texte.splitlines()[1:], compte), (["`[[Réseau]]`", "[[TCP IP]]"], 1))
            nouveau.rename(cible)

            app = NotebookApp(no_journal, coffre)
            async with app.run_test(size=(140, 40)) as pilot:
                await pilot.pause()
                await pilot.press("r")
                await pilot.pause()
                await pilot.pause()
                self.assertEqual([l.doc.chemin.name for l in app.screen.lectures()], ["a.md", "Réseau.md"])


if __name__ == "__main__":
    unittest.main()
