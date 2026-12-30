"""Tests: no network, no key, no cost."""

import contextlib
import io
import json
import os
import sys
import tempfile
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

    def seal(self, folder=None, **changes):
        fields = {"sender": "probatio", "recipient": "liber", "about": "A verdict",
                  "read_first": "verdict.json", **changes}
        return seal(folder or self.source, **fields)

    def write(self, letter, reseal=True):
        """Save a letter that someone changed by hand, with a new seal or the old one."""
        if reseal:
            letter["seal"] = make_seal(letter)
        self.file.write_text(json.dumps(letter), encoding="utf-8")

    def assert_refused(self, message, recipient="liber"):
        with self.assertRaisesRegex(ProblemError, message):
            open_letter(self.file, recipient, self.into)
        self.assertFalse(self.into.exists(), "a refused letter must not leave files behind")


class RoundTrip(TempFolder):
    def test_the_example_comes_out_exactly_as_it_went_in(self):
        save(self.seal(EXAMPLE), self.file)
        open_letter(self.file, "liber", self.into)
        self.assertEqual(contents(EXAMPLE), contents(self.into))

    def test_every_kind_of_file_survives(self):
        (self.source / "image.bin").write_bytes(bytes(range(256)))
        (self.source / "windows.txt").write_bytes(b"one\r\ntwo\r\n")
        (self.source / "bom.txt").write_bytes(b"\xef\xbb\xbfhello")
        (self.source / "thé €.txt").write_text("€", encoding="utf-8")
        (self.source / "nothing.txt").touch()
        (self.source / "after" / "empty").mkdir(parents=True)
        save(self.seal(), self.file)
        open_letter(self.file, "liber", self.into)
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
        for name in ["from", "to", "about", "read_first"]:
            with self.subTest(name):
                self.write({**self.seal(), name: "changed"}, reseal=False)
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
        for text in ["", "[]", "{}", "not json", '{"format": "clavis-letter-2"}']:
            with self.subTest(text):
                self.file.write_text(text, encoding="utf-8")
                self.assert_refused("not a")

    def test_an_existing_folder_is_left_alone(self):
        save(self.seal(), self.file)
        self.into.mkdir()
        with self.assertRaisesRegex(ProblemError, "already exists"):
            open_letter(self.file, "liber", self.into)
        self.assertEqual([], list(self.into.iterdir()))

    def test_a_field_too_many_is_refused(self):
        self.write({**self.seal(), "extra": "x"})
        self.assert_refused("exactly the fields")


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
        )
        self.assertEqual(0, code)
        self.assertEqual("probatio", load(self.file)["from"])
        code, out, _ = self.run_main("open", self.file, "--as", "liber", "--into", self.into)
        self.assertEqual(0, code)
        self.assertIn(str(self.into / "verdict.json"), out)

    def test_a_problem_exits_with_2(self):
        code, _, err = self.run_main("open", self.file, "--as", "liber", "--into", self.into)
        self.assertEqual(2, code)
        self.assertIn("Problem:", err)

    def test_the_json_result_says_the_same_as_the_exit_code(self):
        fields = {"format", "command", "result", "letter", "seal", "from", "to", "about",
                  "files", "read_first", "into", "problem"}
        code, out, _ = self.run_main(
            "seal", self.source, "--from", "probatio", "--to", "liber",
            "--about", "A verdict", "--read-first", "verdict.json", "--out", self.file, "--json",
        )
        sealed = json.loads(out)
        self.assertEqual((0, fields, "clavis-result-1", "sealed"),
                         (code, set(sealed), sealed["format"], sealed["result"]))
        self.assertEqual((str(self.file), load(self.file)["seal"], "verdict.json", None),
                         (sealed["letter"], sealed["seal"], sealed["read_first"], sealed["into"]))

        code, out, err = self.run_main("open", self.file, "--as", "other", "--into", self.into,
                                       "--json")
        refused = json.loads(out)
        self.assertEqual((2, fields, "problem"), (code, set(refused), refused["result"]))
        self.assertIn(refused["problem"], err)
        self.assertIsNone(refused["seal"])
        self.assertFalse(self.into.exists())

        code, out, _ = self.run_main("open", self.file, "--as", "liber", "--into", self.into,
                                     "--json")
        opened = json.loads(out)
        self.assertEqual((0, "opened", sealed["seal"], "liber"),
                         (code, opened["result"], opened["seal"], opened["to"]))
        self.assertTrue(Path(opened["read_first"]).is_file())
        self.assertEqual(len(load(self.file)["files"]), opened["files"])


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
