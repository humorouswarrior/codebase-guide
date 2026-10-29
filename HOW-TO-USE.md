# How to Use `codeguide`

A step-by-step guide to understanding a codebase with your local LLM: an instant map, generated onboarding docs, and questions answered with `file:line` citations. For how it works inside, see [HOW-IT-WORKS.md](HOW-IT-WORKS.md); for the test results, see [README.md](README.md).

---

## Contents

1. [Before you start](#1-before-you-start)
2. [In the browser: `codeguide-ui`](#2-in-the-browser-codeguide-ui)
3. [Get the lay of the land: `map`](#3-get-the-lay-of-the-land-map)
4. [Generate onboarding docs: `docs`](#4-generate-onboarding-docs-docs)
5. [Ask questions: `ask` and `chat`](#5-ask-questions-ask-and-chat)
6. [Understand one file or function: `explain`](#6-understand-one-file-or-function-explain)
7. [Explain changes: `diff`](#7-explain-changes-diff)
8. [Big repositories](#8-big-repositories)
9. [Getting better answers](#9-getting-better-answers)
10. [Use it in scripts](#10-use-it-in-scripts)
11. [Troubleshooting](#11-troubleshooting)
12. [Cheat sheet](#12-cheat-sheet)

---

## 1. Before you start

| Check | Command | Expected |
|---|---|---|
| The local server is running (not needed for `map`) | `llm status` | `server: running` (if not: `llm start`) |
| The tool is installed | `codeguide -h` | a usage message (the browser version: `codeguide-ui -h`) |
| A repository to try | `ls ~/llama.cpp/gguf-py` | a real Python package (25 files) |

It works on **git repositories** (uses git's file list, so `.gitignore` is respected) and on **plain folders** (skips `node_modules/`, `.venv/`, `build/`, `dist/`… itself). Every command takes the folder as an argument, or uses the current folder.

> 💡 **Nothing leaves your machine.** The code is read by the local model only, which is the point for code you can't upload anywhere.

---

## 2. In the browser: `codeguide-ui`

Everything below also works in a browser page, often more comfortably: citations open the code, and the diagram is clickable.

```fish
codeguide-ui                       # opens http://127.0.0.1:8766
codeguide-ui ~/code/myproject      # … with this repository open
```

Or start **codeguide** from the app menu. If it's already running, the command opens the running one, adding the repository you named.

1. **Open a repository.** Use **Open a repository** (or **+** next to *Repositories*). Type a path: folder names complete as you type (<kbd>Tab</kbd> takes the first one), or pick one of the git repositories found on this computer. *Options* takes glob patterns to leave out (`generated/*, docs/*`) and can include vendored code.
2. **Overview** appears at once, without the model. It shows the size, languages, entry points, commands and most changed files, plus the dependency diagram:
   - hover a module to light up what it uses and what uses it;
   - click it to browse its files;
   - an arrow means *uses*, a thicker line means more imports, and dashed lines are cycles.
3. **Files.** Pick a file in the tree, or filter by name with <kbd>/</kbd>. On the right are the file's summary, its definitions (click one to jump to it), and what it uses and what uses it.
   - **Explain this file**, or **Explain** next to a function, writes numbered steps. Click a step to highlight its lines.
   - **Open** opens the file in VS Code at that line.
4. **Ask.** Type a question and press <kbd>Enter</kbd>, or start from a suggestion. Each answer shows:
   - a **verdict**: *all cited lines are in the code* (green), *n citations not found* (red), or *not found in the code that was read* (amber);
   - each cited line **with the lines around it**. Click one to open the file at that line, and **Back** returns to the answer;
   - *read N files*, to see what the model looked at.

   Follow-ups work ("and how long does it wait?"). Questions are kept per repository; *Clear conversation* empties the list.
5. **Docs.** **Generate docs** shows an estimate (how many files still need a summary), then a progress bar through the four stages. You can cancel, or keep using the other tabs meanwhile; questions wait their turn. Afterwards the pages appear here: file names open the code, and *Open folder* shows the Markdown files. By default they're kept in `~/.local/share/codeguide-ui/docs/`, never inside the repository; set *Output folder* to put them elsewhere.

| Top bar | |
|---|---|
| **Model** | which model answers. File summaries are kept per model, so switching shows that model's summaries |
| **Rescan** | read the files again after you change the code. Opening a repository again also rescans it |
| **Editor** | open the repository in VS Code (or the file manager) |

> 💡 **Without the LLM server** the Overview and Files tabs work fully (the bottom-left dot is red). Ask, Explain and Docs say *start it with `llm start`*.

The page only talks to its own server on 127.0.0.1, which needs a per-run token. To stop it, press Ctrl+C in its terminal, or end `codeguide-ui` if it was started from the menu. Its data lives in `~/.local/share/codeguide-ui/`.

---

## 3. Get the lay of the land: `map`

```fish
codeguide map ~/llama.cpp/gguf-py
```

Instant (no model; 2 s even for llama.cpp's 3,200 files). It shows:

- **size and languages**: files, lines, definitions;
- **modules**: top-level folders, with big ones split (`ggml/src/ggml-cuda` …). For each: files, lines, which modules it uses, and its main classes;
- **entry points**: scripts, `main()` functions, console scripts from `pyproject.toml`, `bin` entries from `package.json`, executables;
- **commands the repository documents**: Makefile targets, npm scripts, and shell commands in the README;
- **most changed files** in the last 6 months (git only);
- **a dependency diagram** in Mermaid, built from the real imports. Paste it into any Markdown file; GitHub and VS Code render it.

---

## 4. Generate onboarding docs: `docs`

```fish
codeguide docs ~/code/myproject                  # writes ./codeguide-myproject/
codeguide docs ~/code/myproject --out ~/notes/myproject-guide
```

| File | What's in it |
|---|---|
| `README.md` | one-line description and summary; links to the rest |
| `ARCHITECTURE.md` | the main parts, the module diagram, what happens at run time step by step, entry points, size by language |
| `MODULES.md` | one section per module: purpose, how it works, the file to start with, key files, uses / used by, its definitions |
| `ONBOARDING.md` | what to read first (in order, with reasons), run / test / build commands, where things live, tests and config, most changed files |
| `FILES.md` | every file with its role and a one-line description |
| `codeguide.json` | all of it, machine-readable |

Every file name in the docs is a link to the real file. Open the folder in VS Code (Markdown preview) or push it next to the code; GitHub renders the diagrams.

**How long it takes:** the model reads every file once. On this machine that's about **1–2 s per file** (small files are grouped together), plus ~30 s for the module guides and ~35 s for the overview. For example:
- the 29-file test repository takes ~2 minutes;
- gguf-py (25 files, 19k lines) takes ~2.5 minutes.

**Reruns are cheap.** Each file's summary is cached under its content (`~/.cache/codeguide/`):
- with nothing changed, a rerun takes **0.1 s**;
- after editing one file, only that file, its module's guide and the overview are redone (~1 min).

The output folder is never inside the repository unless you ask for it with `--out`, so the docs never land in your git status by surprise.

> ✋ **What to trust.** File paths, entry points and commands in the docs come from the repository: the model can only pick from real ones. The diagram is computed from the imports. The *descriptions* are the model's reading of the code: good, but check anything important (see [HOW-IT-WORKS §5](HOW-IT-WORKS.md#5-keeping-the-model-honest)). If the model names something that exists nowhere in the repository, it's listed at the end of `ARCHITECTURE.md`.

---

## 5. Ask questions: `ask` and `chat`

```fish
cd ~/code/myproject
codeguide ask "Where is the session token checked?"
codeguide ask ~/code/myproject "How long does a session stay valid?"
codeguide chat                                    # several questions, with follow-ups
```

What you get:

```text
The sync worker retries 7 times before giving up.

  ✓ ledger/sync/worker.py:7  MAX_SYNC_RETRIES = 7

  every cited line was found in the code
  read 9 files
```

| Mark | Meaning |
|---|---|
| `✓ path:line` | the quoted line is really there (whitespace and quote style don't matter). In VS Code's terminal, Ctrl+click opens the file at that line |
| `(model said other.py:12)` | the quote is real but the model gave the wrong place; this is the corrected one |
| `✗ path:line` | the quote is **not in the code**: treat that part of the answer with care |
| **Not found in the code that was read.** | the model didn't find the answer. It is told never to guess from how such projects usually work |
| `names not found in the repository: …` | the answer mentions a file or function that doesn't exist (rare: the model is asked to fix this first) |

In `chat`, follow-ups work ("and how long does it wait between attempts?"): the last questions join the search and the conversation is sent along.

**Questions that work well:**

| Kind | Example |
|---|---|
| Where is X? | "Where is the password hashed?" |
| How does X work? | "How does the sync worker handle failures?" |
| What is the value / default of X? | "Which port does the server listen on?" |
| Tracing a path | "When the web app loads entries, which server function answers?" |
| Why? (if the repo says) | "Why does the database use WAL mode?" (answered from `docs/`) |

> 💡 Run `codeguide docs` once first. The file summaries it caches are also used by `ask`: they go into the "repository map" the model sees, and they make the search find files by what they *do*, not only by the words in their code.

---

## 6. Understand one file or function: `explain`

```fish
codeguide explain ledger/billing/splits.py                 # the whole file
codeguide explain ledger/billing/splits.py:split_evenly    # one function (or Class, or Class.method)
```

You get a summary, a numbered walkthrough (each step with a line number and a quoted line, checked like citations), "watch out" notes (edge cases, side effects), and which files it uses and which files use it (from the imports, not the model).

---

## 7. Explain changes: `diff`

```fish
codeguide diff                          # this branch: since it left main (or master), else the last commit
codeguide diff ~/code/app --base v1.2 --head v1.3
codeguide diff --uncommitted            # work in progress: staged, unstaged and new files
codeguide diff --json                   # for scripts (exit code 1 if a cited line isn't in the diff)
```

What you get:

```text
merge-base with main → HEAD  3 files, +5 -5
  2533c67 feat: validate add, add mul, rename helper

The commit validates the `add` function in `calc.py` by checking for `None` inputs, replaces the
removed `sub` function with a new `mul` function, and updates `helper` in `new_name.py`.

  modified  calc.py      +4 -2  added: mul; removed: sub; changed: add
  deleted   gone.py      +0 -2  removed: legacy
  renamed   new_name.py  +1 -1  changed: helper

calc.py  Added validation to `add` to raise a `ValueError` if `a` is `None`.
  ✓ new 2  if a is None:

For the reviewer
  • Any code relying on `sub` will break as it has been removed.
    ✓ calc.py old 5  def sub(a, b):

  every cited line is in the diff
```

| Part | Where it comes from |
|---|---|
| files, `+`/`-` counts, renames, binary files, commits | git |
| *added / removed / changed* functions and classes | both versions parsed, without the model |
| the summary, per-file notes, *For the reviewer* | the model, each with a cited line of the diff: `new N` for an added or unchanged line, `old N` for a removed one. ✓ = that line is really there |

Good to know:
- **It works on any git repository,** including a first commit, files with odd names, and uncommitted new files.
- **A shallow clone** (`git clone --depth 1`) has no parent commit to compare with. It says so; fetch more history (`git fetch --deepen=10`) or give `--base`.
- **Big diffs** are shown to the model with a budget per file, so every file is seen (`truncated` in `--json` says the rest of a long file wasn't). Lockfiles and binaries are only named.
- **Through the MCP server** it's the tool `explain_changes` (same options).

## 8. Big repositories

| Size | `map` | `docs` | `ask` |
|---|---|---|---|
| up to a few hundred files | instant | minutes; everything summarised | works well |
| thousands of files (llama.cpp: 3,200) | ~2 s | `--max-files N` (default 250): the most *important* files are summarised (most imported, entry points, READMEs); the rest are listed without a description | works: the search covers every file. Without summaries it relies on code words and paths, so name things ("the KV cache", "the Vulkan backend") |

Narrow a big repository down when you can:

```fish
codeguide docs ~/llama.cpp/tools/server             # just one part
codeguide map ~/llama.cpp --exclude 'ggml/*' --exclude 'examples/*'
codeguide docs . --include-vendored                 # vendor/, third_party/ are skipped by default
```

---

## 9. Getting better answers

| Do | Why |
|---|---|
| Run `codeguide docs` once | its cached file summaries improve both search and answers |
| Name the thing ("the retry limit of the sync worker") | the search is by words: code identifiers, file names and the summaries |
| Ask one thing at a time | each answer is checked against its citations |
| Check `✗` citations and "not found" answers | "not found" can mean "not in the code that was read": rephrase with other words, or narrow the folder |
| Use `--model coder` | the setup's strongest code model (the default whenever it's loaded) |

What it **can't** do:
- **Run the code.** It reads it. Behaviour that only shows at run time (config loaded from elsewhere, generated code) isn't visible.
- **Know your team's conventions** that aren't written down in the repository.
- **Be fast on huge repositories in `docs`:** summarising thousands of files takes hours, which is why there's `--max-files`.

---

## 10. Use it in scripts

```fish
codeguide map . --json        # modules, edges, entry points, commands, the Mermaid diagram
codeguide ask . "…" --json    # answer, found, checks (file, start_line, end_line, quote, status), files_read
codeguide explain f.py:fn --json
codeguide docs . --json       # where the docs went, seconds, names that couldn't be verified
```

Exit codes: `ask` returns 1 when a citation couldn't be verified; every error is one line on stderr with exit code 1.

Example: regenerate the docs in CI-like fashion after each pull (fish):

```fish
git pull; and codeguide docs . --out ../myproject-guide   # only changed files are re-read
```

---

## 11. Troubleshooting

| Message | Fix |
|---|---|
| `no local LLM server at http://127.0.0.1:8080` | `llm start` (not needed for `map`) |
| `no source files found in …` | the folder has no recognised source files, or they're all ignored by `.gitignore` |
| `not a folder: …` | check the path |
| `no definition named 'x' in file.py (found: …)` | use one of the names listed; methods are `Class.method` |
| An answer cites the wrong place | check the `✓`/`✗` marks; ask again with the name of the file or function |
| `docs` is slow | normal for the first run (it reads every file); use `--max-files`, or point it at a subfolder |
| Old descriptions after a big refactor | they're keyed on file content, so changed files are re-read automatically; `rm -r ~/.cache/codeguide` resets everything |
| The page says *missing or wrong token* | the server was restarted: reload the page |
| `codeguide-ui is already running: …` | it opened the running one; to restart it, stop that one first |
| Something else | `llm doctor` checks the whole setup |

---

## 12. Cheat sheet

```fish
codeguide map [DIR]                          # instant overview + dependency diagram (no model)
codeguide docs [DIR] [--out D] [--max-files N]   # ARCHITECTURE / MODULES / ONBOARDING / FILES .md
codeguide ask [DIR] "question"               # answer with checked file:line citations
codeguide chat [DIR]                         # several questions, follow-ups
codeguide explain FILE[:SYMBOL]              # walk through a file or function
codeguide diff [DIR] [--base R] [--head R] [--uncommitted]   # explain changes, with reviewer risks
codeguide-ui [DIR]                           # all of it in the browser (http://127.0.0.1:8766)
  --exclude 'glob/*'   --include-vendored   --model coder|fast|chat   --json
```
