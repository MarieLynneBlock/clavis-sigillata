"""Tests: no network, no key, no cost."""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import clavis
from clavis import ProblemError, load, main, make_seal, open_letter, save, seal

EXAMPLE = Path(clavis.__file__).resolve().parent / "example" / "guilty-run"


def contents(folder):
    return {
        path.relative_to(folder).as_posix(): path.read_bytes() if path.is_file() else None
        for path in folder.rglob("*")
        if path.name != ".DS_Store"
    }


class TempFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "verdict.json").write_text('{"verdict": "guilty"}\n', encoding="utf-8")
        self.file = self.root / "test.letter.json"
        self.into = self.root / "opened"
        self.receipts = self.root / "receipts"  # never the real ones

    def seal(self, folder=None, **changes):
        fields = {"sender": "probatio", "recipient": "liber", "about": "A verdict",
                  "read_first": "verdict.json", "may": ["read", "confess this run"],
                  "work": "run-7", **changes}
        return seal(folder or self.source, **fields)

    def write(self, letter, reseal=True):
        """Save a letter that someone changed by hand, with a new seal or the old one."""
        if reseal:
            letter["seal"] = make_seal(letter)
        self.file.write_text(json.dumps(letter), encoding="utf-8")

    def assert_refused(self, message, recipient="liber"):
        with self.assertRaisesRegex(ProblemError, message):
            self.open(recipient)
        self.assertFalse(self.into.exists(), "a refused letter must not leave files behind")
        self.assertFalse(self.receipts.exists(), "a refused letter is not opened")

    def open(self, recipient="liber", file=None, into=None):
        return open_letter(file or self.file, recipient, into or self.into, self.receipts)


class RoundTrip(TempFolder):
    def test_the_example_comes_out_exactly_as_it_went_in(self):
        save(self.seal(EXAMPLE), self.file)
        self.open()
        self.assertEqual(contents(EXAMPLE), contents(self.into))

    def test_every_kind_of_file_survives(self):
        (self.source / "image.bin").write_bytes(bytes(range(256)))
        (self.source / "windows.txt").write_bytes(b"one\r\ntwo\r\n")
        (self.source / "bom.txt").write_bytes(b"\xef\xbb\xbfhello")
        (self.source / "thé €.txt").write_text("€", encoding="utf-8")
        (self.source / "nothing.txt").touch()
        (self.source / "after" / "empty").mkdir(parents=True)
        save(self.seal(), self.file)
        self.open()
        self.assertEqual(contents(self.source), contents(self.into))

    def test_the_same_folder_gives_the_same_letter(self):
        first = self.seal()
        (self.source / ".DS_Store").write_bytes(b"macOS")
        self.assertEqual(first, self.seal())


class Sealing(TempFolder):
    def test_secrets_and_repositories_are_refused(self):
        for name in [".env", "deep/.env.local", ".git/config"]:
            with self.subTest(name):
                path = self.source / name
                path.parent.mkdir(exist_ok=True)
                path.write_text("secret", encoding="utf-8")
                with self.assertRaisesRegex(ProblemError, "may hold secrets"):
                    self.seal()
                path.unlink()
                if path.parent != self.source:
                    path.parent.rmdir()

    def test_an_example_env_file_is_allowed(self):
        (self.source / ".env.example").touch()
        self.seal()

    def test_a_symlink_is_refused(self):
        os.symlink(self.root, self.source / "link")
        with self.assertRaisesRegex(ProblemError, "symlink"):
            self.seal()

    def test_the_first_file_to_read_must_exist(self):
        with self.assertRaisesRegex(ProblemError, "not in the letter"):
            self.seal(read_first="missing.json")

    def test_a_field_must_be_one_line(self):
        for value in ["", " ", "two\nlines", "\x1b[31mred"]:
            with self.subTest(value), self.assertRaisesRegex(ProblemError, "one line"):
                self.seal(about=value)

    def test_another_letter_is_never_replaced(self):
        save(self.seal(), self.file)
        save(self.seal(), self.file)  # the same one is fine
        with self.assertRaisesRegex(ProblemError, "already exists"):
            save(self.seal(about="Something else"), self.file)


class Opening(TempFolder):
    def test_only_the_recipient_can_open_it(self):
        save(self.seal(), self.file)
        self.assert_refused("is for liber, not for malleus", recipient="malleus")

    def test_any_change_breaks_the_seal(self):
        for name in ["from", "to", "about", "read_first", "work", "may"]:
            with self.subTest(name):
                changed = ["anything"] if name == "may" else "changed"
                self.write({**self.seal(), name: changed}, reseal=False)
                self.assert_refused("seal is broken")
        letter = self.seal()
        letter["files"][0]["content"] = '{"verdict": "not_guilty"}\n'
        self.write(letter, reseal=False)
        self.assert_refused("seal is broken")

    def test_a_path_cannot_escape(self):
        for path in ["../out", "/tmp/out", "a/../../out", "a//b", "./a", "a\\..\\b", "C:/x"]:
            for kind in ["files", "empty_folders"]:
                with self.subTest(path=path, kind=kind):
                    letter = self.seal()
                    entry = {"path": path, "encoding": "utf-8", "content": ""}
                    letter[kind].append(entry if kind == "files" else path)
                    self.write(letter)
                    self.assert_refused("unsafe path")

    def test_paths_cannot_collide(self):
        for path in ["VERDICT.json", "verdict.json", "verdict.json/child"]:
            with self.subTest(path):
                letter = self.seal()
                letter["files"].append({"path": path, "encoding": "utf-8", "content": ""})
                self.write(letter)
                self.assert_refused("same on some systems|inside something")

    def test_bad_content_is_refused_before_anything_is_written(self):
        for encoding, content in [("base64", "?"), ("utf-8", 5), ("utf-8", "\ud800"), ("x", "")]:
            with self.subTest(encoding=encoding, content=content):
                letter = self.seal()
                entry = {"path": "z", "encoding": encoding, "content": content}
                letter["files"].append(entry)
                self.write(letter)
                self.assert_refused("cannot unpack|unknown encoding")

    def test_something_else_is_not_a_letter(self):
        for text in ["", "[]", "{}", "not json", '{"format": "clavis-letter-1"}']:
            with self.subTest(text):
                self.file.write_text(text, encoding="utf-8")
                self.assert_refused("not a")

    def test_an_existing_folder_is_left_alone(self):
        save(self.seal(), self.file)
        self.into.mkdir()
        with self.assertRaisesRegex(ProblemError, "already exists"):
            self.open()
        self.assertEqual([], list(self.into.iterdir()))

    def test_a_field_too_many_is_refused(self):
        self.write({**self.seal(), "extra": "x"})
        self.assert_refused("exactly the fields")


class OpeningOnce(TempFolder):
    def setUp(self):
        super().setUp()
        save(self.seal(), self.file)
        self.again = self.root / "again"

    def test_the_receipt_names_the_letter_and_who_opened_it(self):
        letter, file = self.open()
        self.assertEqual([file], list(self.receipts.iterdir()))
        self.assertEqual(
            {"format": "clavis-receipt-1", "letter": letter["seal"], "from": "probatio",
             "to": "liber", "about": "A verdict", "may": ["read", "confess this run"],
             "work": "run-7", "opened_by": "liber"}, json.loads(file.read_text()))

    def test_a_second_opening_is_refused_also_for_a_copy(self):
        self.open()
        copy = self.root / "another name.json"
        copy.write_text(json.dumps(json.loads(self.file.read_text())))  # other spaces, same seal
        for file in [self.file, copy]:
            with self.subTest(file), self.assertRaisesRegex(ProblemError, "already opened, by liber"):
                self.open(file=file, into=self.again)
            self.assertFalse(self.again.exists())
        self.assertEqual(1, len(list(self.receipts.iterdir())))

    def test_another_letter_with_the_same_files_can_still_be_opened(self):
        self.open()
        save(self.seal(work="run-8"), self.root / "other.json")
        self.open(file=self.root / "other.json", into=self.again)
        self.assertEqual(2, len(list(self.receipts.iterdir())))

    def test_a_damaged_receipt_still_counts(self):
        _, file = self.open()
        for text in ["", "not json", "[]", "{}"]:
            with self.subTest(text), self.assertRaisesRegex(ProblemError, "already opened"):
                file.write_text(text)
                self.open(into=self.again)

    def test_of_two_at_the_same_moment_one_wins(self):
        for round in range(20):
            file = self.root / f"{round}.json"
            save(self.seal(work=f"run-{round}"), file)
            start, results = threading.Barrier(4), []

            def go(number):
                start.wait()
                try:
                    self.open(file=file, into=self.root / f"into-{round}-{number}")
                    results.append(number)
                except ProblemError:
                    pass

            threads = [threading.Thread(target=go, args=(n,)) for n in range(4)]
            [thread.start() for thread in threads]
            [thread.join() for thread in threads]
            self.assertEqual(1, len(results))
            self.assertEqual([self.root / f"into-{round}-{results[0]}"],
                             list(self.root.glob(f"into-{round}-*")))

    def test_an_opening_that_fails_halfway_uses_nothing_up(self):
        before = set(self.root.iterdir())
        for name in ["write_bytes", "rename"]:
            with self.subTest(name):
                with mock.patch.object(Path, name, side_effect=OSError("the disk is full")):
                    with self.assertRaises(OSError):
                        self.open()
                self.assertEqual([], list(self.receipts.glob("*")))
                self.assertLessEqual(set(self.root.iterdir()) - before, {self.receipts})
        self.open()

    def test_without_a_place_for_the_receipt_nothing_is_opened(self):
        self.receipts.write_text("a file, not a folder")
        with self.assertRaises(OSError):
            self.open()
        self.assertFalse(self.into.exists())

    def test_what_a_letter_may_not_say(self):
        for changes in [{"may": []}, {"may": "read"}, {"may": ["read", ""]}, {"may": ["a\nb"]},
                        {"may": [7]}, {"may": None}, {"work": ""}, {"work": "a\nb"}, {"work": 7}]:
            with self.subTest(changes), self.assertRaises(ProblemError):
                self.seal(**changes)
            self.write({**self.seal(), **changes})
            self.assert_refused("may|work")
        self.assertIsNone(self.seal(work=None)["work"])


class CommandLine(TempFolder):
    def run_main(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(argument) for argument in arguments])
        return code, out.getvalue(), err.getvalue()

    def test_seal_and_open(self):
        code, _, _ = self.run_main(
            "seal", self.source, "--from", "probatio", "--to", "liber",
            "--about", "A verdict", "--read-first", "verdict.json", "--out", self.file,
            "--may", "read", "--may", "confess this run", "--work", "run-7",
        )
        self.assertEqual(0, code)
        self.assertEqual("probatio", load(self.file)["from"])
        code, out, _ = self.run_main("open", self.file, "--as", "liber", "--into", self.into,
                                     "--receipts", self.receipts)
        self.assertEqual(0, code)
        self.assertIn(str(self.into / "verdict.json"), out)

    def test_a_problem_exits_with_2(self):
        code, _, err = self.run_main("open", self.file, "--as", "liber", "--into", self.into,
                                     "--receipts", self.receipts)
        self.assertEqual(2, code)
        self.assertIn("Problem:", err)

    def test_the_json_result_says_the_same_as_the_exit_code(self):
        fields = {"format", "command", "result", "letter", "seal", "from", "to", "about",
                  "files", "read_first", "into", "may", "work", "receipt", "opened_by", "problem"}
        code, out, _ = self.run_main(
            "seal", self.source, "--from", "probatio", "--to", "liber",
            "--about", "A verdict", "--read-first", "verdict.json", "--out", self.file,
            "--may", "read", "--may", "confess this run", "--work", "run-7", "--json",
        )
        sealed = json.loads(out)
        self.assertEqual((0, fields, "clavis-result-2", "sealed"),
                         (code, set(sealed), sealed["format"], sealed["result"]))
        self.assertEqual((str(self.file), load(self.file)["seal"], "verdict.json", None),
                         (sealed["letter"], sealed["seal"], sealed["read_first"], sealed["into"]))

        code, out, err = self.run_main("open", self.file, "--as", "other", "--into", self.into,
                                       "--receipts", self.receipts, "--json")
        refused = json.loads(out)
        self.assertEqual((2, fields, "problem"), (code, set(refused), refused["result"]))
        self.assertIn(refused["problem"], err)
        self.assertIsNone(refused["seal"])
        self.assertFalse(self.into.exists())

        code, out, _ = self.run_main("open", self.file, "--as", "liber", "--into", self.into,
                                     "--receipts", self.receipts, "--json")
        opened = json.loads(out)
        self.assertEqual((0, "opened", sealed["seal"], "liber"),
                         (code, opened["result"], opened["seal"], opened["to"]))
        self.assertTrue(Path(opened["read_first"]).is_file())
        self.assertEqual([Path(opened["receipt"])], list(self.receipts.iterdir()))
        self.assertEqual(len(load(self.file)["files"]), opened["files"])
        for result in [sealed, opened, json.loads(Path(opened["receipt"]).read_text())]:
            self.assertEqual(("run-7", ["read", "confess this run"]), (result["work"], result["may"]))
        self.assertEqual((None, None, "liber"),
                         (sealed["receipt"], sealed["opened_by"], opened["opened_by"]))

    def test_the_sender_can_ask_for_the_receipt(self):
        save(self.seal(), self.file)

        def ask():
            code, out, _ = self.run_main("receipt", self.file, "--receipts", self.receipts, "--json")
            result = json.loads(out)
            return code, result["result"], result["opened_by"], result["work"]

        self.assertEqual((0, "not_opened", None, "run-7"), ask())
        self.open()
        self.assertEqual((0, "opened", "liber", "run-7"), ask())
        next(self.receipts.iterdir()).write_text("damaged")
        self.assertEqual((0, "opened", None, "run-7"), ask())
        self.file.write_text("no letter")
        self.assertEqual((2, "problem", None, None), ask())

    def test_a_letter_must_say_what_the_receiver_may_do(self):
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()):
            main(["seal", str(self.source), "--from", "a", "--to", "b", "--about", "c",
                  "--read-first", "verdict.json", "--out", str(self.file)])
        self.assertFalse(self.file.exists())
        self.assertEqual(2, stop.exception.code)


class HomeFolder(unittest.TestCase):
    def test_what_is_produced_is_kept_outside_the_repository(self):
        book = Path(clavis.__file__).resolve().parent
        with mock.patch.dict(os.environ):
            os.environ.pop("CLAVIS_HOME", None)
            usual = clavis.home()
            os.environ["CLAVIS_HOME"] = "~/elsewhere"
            other = clavis.home()
        self.assertEqual(Path.home() / ".bibliotheca" / "clavis", usual)
        self.assertEqual(Path.home() / "elsewhere", other)
        self.assertFalse(usual.resolve().is_relative_to(book), "a new clone would lose it")


if __name__ == "__main__":
    unittest.main()
