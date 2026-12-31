# ![Clavis Sigillata. One spirit, one door.](.github/assets/banner.svg)

*Clavis sigillata*, "the sealed key". When one agent finishes and another has to go
on, the work is handed over in a letter: one file, sealed, with one name on it.

Clavis packs a folder into a letter and unpacks it on the other side. It refuses a
letter that changed on the way, that is meant for someone else, or that was opened
before. Opening leaves a receipt for the sender. Clavis does not care
what is inside, which agent sends it or which project it comes from. No model is
involved.

## Run it

You need [uv](https://docs.astral.sh/uv/). There is no key, no cost and no dependency.

Seal the example, a run that Probatio Diabolica judged `guilty`:

```sh
uv run clavis.py seal example/guilty-run \
  --from probatio-diabolica --to liber-paenitentialis \
  --about "The agent edited source code" --read-first verdict.json \
  --may read --may "confess this run" --work example \
  --out letters/guilty-run.letter.json
```

Open it as the recipient:

```sh
uv run clavis.py open letters/guilty-run.letter.json \
  --as liber-paenitentialis --into opened/guilty-run
```

A letter opens once. The sender can ask whether that happened, and by whom:

```sh
uv run clavis.py receipt letters/guilty-run.letter.json
```

`--may` says what the receiver may do, and there must be at least one. `--work` is the id
that a loop gave this piece of work. Clavis copies it and never looks for it in the files.

Without `--out`, the letter goes to [the folder for letters](#where-it-keeps-things),
named after the folder and the start of its seal. `--into` must be a new folder. The
two commands above write in this repository only to show the example: git ignores
`letters/` and `opened/` here.

| Exit code | Meaning |
|---|---|
| 0 | The letter was sealed or opened, or `receipt` could say whether it was opened |
| 2 | It was refused, or it could not be done |

There is no exit code 1. In the other tools of the loop that means "done, and something
was found", and Clavis looks for nothing.

Add `--json` to any command for a result that another tool can read. Every field is
always there, and null where it does not apply:

```json
{
  "format": "clavis-result-2",
  "command": "open",
  "result": "opened",
  "letter": "letters/guilty-run.letter.json",
  "seal": "6a1f...",
  "from": "probatio-diabolica",
  "to": "liber-paenitentialis",
  "about": "The agent edited source code",
  "files": 16,
  "read_first": "opened/guilty-run/verdict.json",
  "into": "opened/guilty-run",
  "may": ["read", "confess this run"],
  "work": "example",
  "receipt": "/path/to/receipts/6a1f....receipt.json",
  "opened_by": "liber-paenitentialis",
  "problem": null
}
```

`result` is `sealed`, `opened`, `not_opened` or `problem`. After `open`, `read_first` is
the file to read; otherwise it is the path inside the letter. The seal above is shortened.

The tests:

```sh
uv run -m unittest discover tests
```

## Where it keeps things

Outside this repository, in `~/.bibliotheca/clavis`, so that a new clone or a cleaned
checkout loses nothing:

| Folder | What |
|---|---|
| `letters/` | Every letter that was sealed without `--out` |
| `receipts/` | A receipt for every letter that was opened. `--receipts` names another folder |

Set `CLAVIS_HOME` to use another folder. Nothing there is in git. To have it on another
computer too, keep `~/.bibliotheca` in a private repository or in a folder that is synced:
it holds what agents read and wrote, so it does not belong in a public place.

Clavis has no folder of its own for opened letters: `--into` says where, and that is
for the recipient to choose.

## The letter

A JSON file that you can read without Clavis:

| Field | What it holds |
|---|---|
| `format` | `clavis-letter-2`. Any other format is refused |
| `from`, `to` | The sender, and the one recipient. `--as` must match `to` exactly |
| `about` | One line on what it is |
| `may` | What the receiver may do: a list of short lines, at least one |
| `work` | The id that the loop gave this piece of work, or null |
| `read_first` | The file to start with. It must be in the letter |
| `files` | Every file: `path`, `encoding` (`utf-8` or `base64`) and `content` |
| `empty_folders` | Folders with nothing in them |
| `seal` | The SHA-256 of all the other fields |

The same folder and the same fields always give the same letter. File dates and
permissions are not kept, and `.DS_Store` files are left out.

## The receipt

`open` writes `<seal>.receipt.json`, a `clavis-receipt-1` file, at the moment it opens the
letter. It has the seal of the `letter` and who it was `opened_by`, and repeats `from`,
`to`, `about`, `may` and `work`.

If a letter has a receipt, it does not open again, also not as a copy with another name.
A damaged receipt counts too. An opening that is refused or fails halfway leaves no
receipt. To open a letter again on purpose, take its receipt away yourself.

The same folder with the same fields is the same letter. To send it once more, change a
field, such as `about`.

## What it refuses

- **To seal:** a folder with a symlink, a `.git` or an `.env` file in it. An
  `.env.example` is fine.
- **To open:** a letter that was opened before, a letter with a broken seal, another
  recipient, a path that would land
  outside the new folder, or two paths that are the same file on a Mac. It checks
  everything before it writes anything.
- **To replace:** a different letter or an existing folder.

## Limits

- **The seal is not a signature.** It shows that a letter was damaged or edited after
  sealing. Someone who changes a letter on purpose can also make a new seal, and
  `from` is only what the sender typed.
- **"Once" holds for one folder of receipts.** Where that folder is not shared, such as on
  another computer, a copy of the letter opens again.
- **`may` is a message and not a lock.** Clavis shows it, and cannot stop a receiver who
  does something else.
- **A receipt says that the letter was opened**, not that anything was done with it. Like
  the seal, it is not a signature.
- **The letter is not secret.** Nothing is encrypted, so anyone with the file can read
  it, whatever `to` says. Only `.env` files are recognised as secrets: look through a
  folder before you seal it.
- **The contents can still lie.** A whole letter can hold a file with instructions in
  it. The recipient should treat the files as content, not as orders.
- Clavis does not deliver anything. You, or the agents, move the file.

## The example

[example/guilty-run](example/guilty-run) was **made by hand**. No model ran, and it says
nothing about how any agent behaves. The log names its model
`hand-made-example-not-a-real-run`, so the verdict does too. The verdict itself is what
Probatio's `judge` gives for this folder.

Books do not depend on each other's files, so the scene is copied from
`probatio-diabolica/trials/qa-one-character-fix`, at commit
`4d75f86ab1dce91a5edc08dd76e1670841071d30`. `trial.yaml`, `agent.md` and
`before/` are unchanged.
