<p align="center"><img src="assets/banner.svg" alt="codebase-guide: Explain any codebase, with checked file:line citations" width="100%"></p>

# "Explain my codebase": `codeguide`

[![CI](https://github.com/humorouswarrior/codebase-guide/actions/workflows/ci.yml/badge.svg)](https://github.com/humorouswarrior/codebase-guide/actions/workflows/ci.yml) [![Live demo](https://img.shields.io/badge/live%20demo-try%20it-e0a85a)](https://codeguide.130-210-42-157.sslip.io/) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

> **TL;DR**
>
> - **What:** point it at a repository for an instant map and dependency diagram, generated onboarding docs, and Q&A or step-by-step explanations, from the terminal or a web interface.
> - **Why trust it:** every citation is a real `file:line` whose quoted line is verified; 27 of 29 on its evaluation with no made-up answers; retrieval found 29 of 29 without an embedding model.
> - **Try it:** `codeguide map .` · `codeguide ask . "Where is the session token checked?"`.

**▶ [Try the live demo](https://codeguide.130-210-42-157.sslip.io/)**: explore three of my repositories: the map, generated docs, and questions answered with checked `file:line` citations. The demo runs on a free cloud model; run it yourself and it uses your own llama.cpp server (or the cloud, if you give it a key).

**Project 4.8** from [PROJECT-IDEAS](https://github.com/humorouswarrior/llamacpp-setup/blob/main/docs/PROJECT-IDEAS.md#48-explain-my-codebase-onboarding-tool-). Point it at a repository and get:
- an instant **map** (structure, entry points, commands, a dependency diagram);
- generated **onboarding docs** (architecture, module guides, what to read first);
- **answers to questions** that cite `file:line`, with every cited line checked against the code;
- a **web interface**, `codeguide-ui`: the map with a clickable dependency diagram, a code browser with step-by-step explanations, questions whose citations open the code, and the docs rendered in place.

Everything runs on this machine with the local LLM, which is the point for code you can't upload anywhere.

> 📚 **Guides:** [HOW-TO-USE.md](HOW-TO-USE.md), step by step · [HOW-IT-WORKS.md](HOW-IT-WORKS.md), the internals and why they're built that way. This README covers what it does and how well, measured.

| | Result (final version, 2026-10-27, `coder`) |
|---|---|
| **Questions with known answers** (29, three repositories: invented, real Python package, this setup) | **27/29 correct**, 27/29 citing the right file |
| **Questions the code can't answer** (6) | **6/6 "not found": 0 made-up answers** (also 0 with `chat` and `fast`) |
| **Citations** | every cited line checked; 34/35 answers fully verified; 19.0 s per question on average |
| **Generated docs** (3 repositories) | **0 names that don't exist in the repository** (out of 93–164 mentioned) · 0 "tripwire" technologies · dependency diagram matches the real imports exactly · file paths and commands can only be real ones |
| **Speed** | `map`: 0.1 s, or 2 s for llama.cpp (3,200 files) · `docs`: ~1–2 s per file the first time, **0.1 s** on a rerun · questions: ~10–25 s |
| **Memory** | no extra model: everything goes through the one llama-server. `codeguide` itself uses ~300 MB even on llama.cpp |
| **Web interface** | `codeguide-ui` (or **codeguide** in the app menu): local only, standard library, no CDN; works without the model for the map and code |
| **Tests** | 29 unit / end-to-end tests ✅ + 26 web-interface tests (API, real model, headless browser) ✅ + a 35-question evaluation × 3 models + docs checks |

```text
$ codeguide ask "How many times does the sync worker retry before giving up?"

The sync worker retries 7 times before giving up.

  ✓ ledger/sync/worker.py:7  MAX_SYNC_RETRIES = 7

  every cited line was found in the code
  read 9 files
```

---

## Quick reference

```fish
codeguide map [DIR]                          # instant overview + Mermaid dependency diagram (no model)
codeguide docs [DIR] [--out D]               # README / ARCHITECTURE / MODULES / ONBOARDING / FILES .md
codeguide ask [DIR] "question"               # answer with checked file:line citations
codeguide chat [DIR]                         # several questions, with follow-ups
codeguide explain FILE[:SYMBOL]              # walk through a file or a function
codeguide diff [DIR] [--base R] [--head R] [--uncommitted]   # explain changes: a branch, a range, work in progress
  --exclude 'glob/*'  --include-vendored  --max-files N  --model coder|fast|chat  --json
```

Or in the browser: `codeguide-ui [DIR]` (see [below](#web-interface-codeguide-ui)).

Works on git repositories (respects `.gitignore`) and plain folders. Reads Python exactly (`ast`), and JavaScript/TypeScript, Go, Rust, C/C++/CUDA, Java/Kotlin, shell, Make and more with line patterns. Standard library only.

---

## Web interface: `codeguide-ui`

```fish
codeguide-ui                    # http://127.0.0.1:8766, opens the browser
codeguide-ui ~/code/myproject   # … with this repository open (reuses a running instance)
```

Or **codeguide** in the app menu.

![The Overview tab](ui/screenshot.png)

| Tab | What it shows | Needs the model? |
|---|---|---|
| **Overview** | size, languages, entry points, documented commands, most changed files, and the **dependency diagram** drawn from the real imports (hover a module to see its links, click it to browse its files); the written overview once docs exist | no |
| **Files** | file tree with a filter, the code with syntax highlighting, the file's summary, definitions (click to jump), what it uses and what uses it. **Explain** a file or any function: numbered steps, each a checked line you can click to highlight in the code | only for Explain |
| **Ask** | questions with follow-ups. Each answer says whether its citations were verified and shows each cited line **in context**; click one to open the file at that line. "Not found in the code" is said plainly | yes |
| **Docs** | generates the docs with a progress bar and a cancel button, then shows them as pages with a table of contents; file names open the code; the Mermaid block is drawn as the diagram | yes, to generate |

How it's built:
- **One server, one page.** `codeguide-ui` imports `codeguide` and reuses its engine, so there is no second copy of the logic. `ui/index.html` is a single file with no external resources. Its syntax highlighter, Markdown renderer and graph layout are all small hand-written code.
- **One request to the model at a time.** A single worker runs jobs in order (the server has one slot). Progress is streamed to the page, and a job can be cancelled at its next step.
- **Local only.** It listens on 127.0.0.1. Every API call needs the per-run token, and a wrong `Host` header is refused (no DNS rebinding). Only files of the opened repository can be read.
- **Kept between runs:** the repository list, questions and answers, and explanations, in `~/.local/share/codeguide-ui` (`CODEGUIDE_UI_DATA`). Docs go to its `docs/` folder unless you choose another, so never into the repository.

### Local or cloud model, and the hosted demo

With a key for an OpenAI-compatible API (`LLM_CLOUD_KEY_FILE`; the default is Groq's free tier,
`openai/gpt-oss-120b`), the model menu gains a **Cloud** entry next to the local models. Questions, explanations and
docs then go to that API, and a free tier's rate limit is waited out instead of failing.

`CODEGUIDE_UI_DEMO=1` turns it into a **public demo** behind a TLS proxy (`--host 0.0.0.0`,
`CODEGUIDE_UI_HOSTS=your.host.name`). It shows a fixed set of repositories (`CODEGUIDE_UI_REPOS`), with docs written
once by the cloud model at startup. Each visitor's questions are private, kept in memory only and forgotten an hour
after their last use. Opening folders, rescanning, generating docs and the editor are switched off. Questions and
explanations are rate limited per visitor address (5 a minute, 40 a day) and in total (300 a day).

---

## What's in the generated docs

Run on the invented test repository ("lumen-ledger", 29 files), it writes:

| File | Content (excerpt from the real output) |
|---|---|
| `ARCHITECTURE.md` | parts such as *"API & Authentication: `ledger/api` exposes the HTTP interface, routing requests to handlers in `ledger/api/routes.py`; `ledger/auth` manages session tokens…"*, the module diagram from the imports, a 6-step run-time flow, entry points, size by language |
| `MODULES.md` | per module: purpose, how its files work together, **start with** `ledger/sync/worker.py`, key files, uses / used by (computed), definitions |
| `ONBOARDING.md` | reading order (`README.md` → `docs/DECISIONS.md` → `ledger/storage/db.py` → … with reasons), commands found in the repository (`make run`, `make test`, `npm run dev`, `lumen`), where things live |
| `FILES.md` | all 29 files with role and a one-line description |

```mermaid
flowchart LR
    m0["ledger<br/><small>4 files</small>"]
    m1["ledger/storage<br/><small>3 files</small>"]
    m2["ledger/api<br/><small>3 files</small>"]
    m3["ledger/billing<br/><small>3 files</small>"]
    m4["ledger/sync<br/><small>2 files</small>"]
    m6["ledger/auth<br/><small>3 files</small>"]
    m0 -->|3| m1
    m2 --> m1
    m2 --> m6
    m2 --> m3
    m0 --> m3
    m0 --> m2
    m1 --> m0
    m4 --> m0
    m4 --> m1
```

*(The test repository's module diagram, computed from its imports: identical to the 10 dependencies it really has.)*

---

## Evaluation

[`tests/eval_codeguide.py`](tests/eval_codeguide.py) asks questions with known answers about three repositories, and checks the generated docs.

| Repository | Why | Questions |
|---|---|---|
| **lumen-ledger**, generated by [`tests/fixtures.py`](tests/fixtures.py): Python backend in 5 sub-packages, a JS frontend, a shell script, Makefile, docs, tests | every fact is **invented** (port 8423, `MAX_SYNC_RETRIES = 7`, the `X-Lumen-Session` header…), so a right answer proves the code was read. Includes a two-file trace (frontend request → server handler) and a *why* question answered from `docs/DECISIONS.md` | 16 + 3 not in the code |
| **gguf-py** (`~/llama.cpp/gguf-py`): a real Python package, 25 files, 19k lines | real code with very large files (`constants.py`) | 6 + 1 |
| **this setup**: bash, Python, Markdown; not a git repository | mixed languages, extension-less scripts, READMEs full of example answers | 7 + 2 |

**Scoring:**
- **Correct:** the key facts are in the answer and it says found; or "not found" for a question the code can't answer.
- **Right file:** a verified citation is in one of the expected files.
- **Retrieved:** an expected file was among the code shown to the model.
- **Docs:** every `backticked` name and path in the model's text must exist in the repository, and none of 16 "tripwire" technologies the test repository doesn't use (Redis, JWT, GraphQL, Docker…) may appear.

### Final results

| Model | Answerable correct | Not in code → "not found" | Made up | Right file cited | Citations all verified | Right file retrieved | Avg time |
|---|---|---|---|---|---|---|---|
| **`coder`** (Qwen3.6-35B-A3B) | **27/29** | **6/6** | **0** | **27/29** | 34/35 | 29/29 | 19.0 s |
| `chat` (Gemma 4 12B) | 26/29 | **6/6** | **0** | 26/29 | 34/35 | 28/29 | 16.3 s |
| `fast` (gpt-oss-20b) | 25/29 | **6/6** | **0** | 24/29 | 34/35 | 28/29 | 17.6 s |

*`coder` was re-run on 2026-10-27 after the two name-check and empty-file fixes found by the web interface; `chat` and `fast` are from the run before them.*

Per repository with `coder`: invented repository 18/19, gguf-py 7/7, this setup 8/9. The same total as before the fixes, but different misses:
- **Fixed by them:** "How are passwords hashed?" and "What magic number identifies a GGUF file?" are now right. In the run before, the password answer had got stuck on citation feedback, and the magic-number answer gave the constant's name without its value.
- **"Where does the backup script copy the data?"** The answer said "to the vault directory, in a dated folder" without the path (`/mnt/vault`). That's too vague: a fair miss.
- **"What prompt-cache size does the llm script give llama-server?"** The answer said **1 GB**, which equals the 1024 MB in the script, but the key asks for "1024". It's left scored as a miss rather than loosening the key after seeing the answer.

**Generated docs (`coder`, re-run):** 0 unknown names out of 97 / 95 / 165 mentioned in the three repositories' docs, 0 tripwires. Entry points, reading order and commands were all real (they can't be anything else). Times: the invented repository 129 s (rerun 0.1 s), gguf-py ~160 s, this setup ~225 s (first run, including the file summaries).

**One evaluation question was ambiguous**, and it's reported as scored: "the default size of llama-server's prompt cache". llama-server's own default really is 8 GB; the setup's script sets 1024 MB. Some models answered "8 GB", which is fair. It's reworded for future runs.

**Spot check at scale:** five questions on all of **llama.cpp** (3,215 files, 930k lines; no summaries, since summarising thousands of files takes hours). Indexing took 7 s and 306 MB (since 2026-10-29: scan 1.8 s + index 2.0 s, see below). Results:
- 3 of 5 cited the expected place: the Vulkan backend, `llama_model_load_from_file`, and the `/completion` handler;
- 1 was defensibly right elsewhere: the grammar applied in `common/sampling.cpp`;
- 1 named the right file (`src/llama-kv-cache.cpp`) but cited only the build file.

20–30 s per question (one took 99 s with retries).

### How we got here: every change, measured

| Change | Why | Result | Kept? |
|---|---|---|---|
| Fence parser for README commands | the first regex treated a *closing* ``` as an opening one and captured prose as "commands" | 2 → 15 real commands found in this setup's README | ✅ |
| JSON over 16 KB = data | evaluation result files were counted as 11,634 "lines of JSON" | the stats show code, not data | ✅ |
| Recursive module splitting, but not into dozens of tiny parts | `ggml/` was one 1,118-file module; the first fix shattered `examples/` into 30 | `ggml/src/ggml-cuda`, `ggml-vulkan`… as modules; `examples/` whole | ✅ |
| Empty files get a fixed description | the model invented roles for empty `__init__.py` files and suggested one as "start here" | no more invented roles | ✅ |
| "Describe only what the code shows" | a summary called a fixed 45 s pause "exponential backoff", and it spread to the module guide and the overview | gone in the rerun; tripwire check 0 | ✅ |
| Module guides several per request | 11 requests for 11 modules | 2 requests; `docs` 198 s → 129 s | ✅ |
| Name check on answers too | an answer named an invented file (`setup/k8s/deployment.yaml`) | made-up answers 1 → 0 | ✅ |
| …but strings from the code aren't invented names | the first version flagged `~/.lumen/ledger.db` and `/v2/settle` (they contain `/`), and models backed away from correct answers | regression test; names found literally in the code pass | ✅ |
| `--exclude`, used by the evaluation | **the evaluation was grading itself**: its own file (questions + answers) sat inside the setup repository, and the model cited it | setup questions became an honest test | ✅ |
| Quote check: `'` = `"`, `...` gaps allowed | correct quotes of long lines failed the check | fewer retries; a wrong quote still fails (test) | ✅ |
| **`codeguide diff`: explain changes** (2026-10-29) | asked for: what a branch changes and what a reviewer should check | the facts come from git, the explanation is checked against the diff; 15–18 s on a small branch, 33 s on a 5-file refactor of gguf-py with all 11 quotes verified, 1 attempt each ([HOW-TO-USE §7](HOW-TO-USE.md#7-explain-changes-diff)) | ✅ |
| **Backtick pairing in the name check** | **found by `codeguide diff`**: the pattern required 2+ characters inside backticks, so a one-letter name like `` `a` `` shifted the pairing, and phrases like "will now get" became "unknown names". That forced needless retries in `ask` too | fixed (pair first, then filter by length); retries on the test branch 2-3 → 1; regression test | ✅ |
| `find_quote` must match the line where the quote *starts* | found by a unit test: it pointed one line early | exact line numbers | ✅ |
| Code budget 30k → **18k** characters | speed | same accuracy in two A/B pairs (26 vs 26, 26 vs 25), 23.7 vs 26.7 s per question | ✅ |
| Interleave question and search-word rankings | one run's search words crowded out `detect_breaking()` | the suggested words can't push out direct matches (test) | ✅ |
| Model-suggested search words (ablation) | does the extra call (~3 s) help? | without it: 24/29 instead of 27/29 | ✅ kept |
| File summaries in the search index (ablation, offline) | the idea needed embeddings: is meaning-based search missing? | right file found 29/29 + 8/8 paraphrased questions with or without them on these repositories; they help where a question describes what a file *does* (unit test) | ✅ (and no embedding model needed) |
| A stricter evaluation key | the magic-number question accepted the word "gguf", which every answer contains; answers that never gave the value counted as correct | re-scored: `coder` 28 → 27, `fast` 26 → 25 (`chat` gave the value) | ✅ (the eval was wrong) |
| Long lines capped at 300 characters when shown; huge functions cut by size | **found by the llama.cpp spot check**: a question crashed with "context too big" (embedded data lines thousands of characters long) | no crash; plus a fallback that retries with half the code (test) | ✅ |
| **Inverted index + memoized identifier splitting** (2026-10-29) | **found by the MCP server's benchmark** ([project 7.1](https://github.com/humorouswarrior/llm-mcp/blob/main/README.md)): every query scored all 27,412 code sections of llama.cpp in pure Python, and building the index split the same identifiers 4 million times | same rankings and identical words, with search through an index | ✅ |
| "Empty" means no content at all | **found while building the web interface**: a short README (a heading counted as a comment) and `scripts/backup.sh` (two commands under comments, holding one of the evaluation's facts) were labelled "Empty file."; so was gguf-py's re-exporting `tests/__init__.py` | only files with no real line count as empty (regression tests) | ✅ |
| `path:line` in an answer is a place, not a name | **found by the web interface tests**: an answer that wrote `` `ledger/server.py:7` `` was flagged as naming an unknown file. That forced two needless retries and marked a correct, fully cited answer "unverified" (about 1 run in 5 on that question) | the line suffix is ignored by the name check; an invented `path:line` is still caught (regression test) | ✅ |

---

## Robustness

Found by deliberately feeding bad input. Bold rows were bugs, now fixed; the rest already worked. All covered by tests:

| Input | Result |
|---|---|
| Not a folder / no source files | `not a folder: …` / `no source files found in …` |
| Empty question | `the question is empty` (before any model call) |
| `explain` on a missing file / unknown symbol | `file not found` / `no definition named 'x' in f.py (found: …)` |
| LLM server down | `no local LLM server … Start it with: llm start` (`map` still works) |
| Binary, minified, lockfiles, >400 KB, `node_modules`, `.venv`, vendored code | skipped (and counted in `map`) |
| **Lines thousands of characters long** | **crashed with "context too big"** → shown cut to 300 characters; quotes still checked in full |
| **The context overflows anyway** | **traceback** → retried with half the code |
| A model reply that's cut off or isn't JSON | retried ("answer again, more briefly"); file-summary batches are retried in smaller groups |
| A repository of 3,215 files | `map` 2 s; `ask` scan + index ~4 s |

Every error is one line on stderr with exit code 1.

---

## Files

```text
projects/codebase-guide/
├── README.md              this file: what it does, how well (measured)
├── HOW-TO-USE.md          step-by-step guide
├── HOW-IT-WORKS.md        internals: scanning, docs pipeline, Q&A, checks, speed, why no embeddings
├── codeguide              the tool (Python 3 standard library) → ~/.local/bin/codeguide
├── codeguide-ui           the web interface server → ~/.local/bin/codeguide-ui
├── ui/                    index.html (the whole page), icon.svg, codeguide.desktop (install: sed "s|@HOME@|$HOME|g" ui/codeguide.desktop > ~/.local/share/applications/codeguide.desktop), screenshot.png
└── tests/
    ├── test_codeguide.py  34 tests: 24 offline + 4 for diff (offline) + 6 end-to-end with the model
    ├── test_ui.py         26 tests of the web interface: 14 API, 3 with the model, 9 in headless Brave
    ├── eval_codeguide.py  the evaluation (35 questions, 3 repositories, docs checks; --repo, --docs-only, ablations)
    ├── fixtures.py        writes the invented "lumen-ledger" repository (+ the dependencies it must have)
    └── results/eval-results-*.json   coder (+ coder-docs, coder-nowords ablation), chat, fast
```

---

## Tests

```fish
python3 projects/codebase-guide/tests/test_codeguide.py           # all 29 (needs llm start), ~3 min
python3 projects/codebase-guide/tests/test_codeguide.py Offline   # 24 without the model, < 1 s
python3 projects/codebase-guide/tests/test_ui.py                  # web interface: 26 (model + Brave for all), ~3 min
SHOTS=/tmp/shots python3 projects/codebase-guide/tests/test_ui.py Browser   # … and save screenshots
python3 projects/codebase-guide/tests/eval_codeguide.py --model coder   # full evaluation, ~20 min the first time
```

| Group | Checks |
|---|---|
| Scanning (offline) | `.gitignore` respected (and untracked-but-not-ignored files included); plain folders skip `node_modules` / `.venv` / vendored / binary / >400 KB / lockfiles / minified / JSON data; shebang scripts recognised; `--exclude` |
| Symbols and imports (offline) | Python via `ast` (functions, methods, constants, line ranges); JS, Go, Rust, C, shell, Make, Kotlin patterns; Python relative imports, JS extension / `index` resolution, C includes, shell `source` |
| Structure (offline) | the invented repository's 10 module dependencies exactly; big folders split, 40 tiny examples not; Mermaid output; entry points (script, console script, executable); commands (Makefile, npm, pyproject, README fences incl. `\` continuation, no prose, no Mermaid) |
| Search (offline) | identifier splitting and stemming; the right file ranked first; summaries find a file by what it does; search words can't push out direct matches; huge lines never exceed the budget; chunks include the file header (constants) |
| Checks (offline) | quotes: exact, whitespace / quote-style insensitive, line-number prefix, `...` gaps, wrong one rejected, out-of-range rejected; citations: corrected line, corrected file, invented → feedback, no citations → fail; names: invented ones caught, strings from the code accepted; empty files; path enums; skeletons; `map --json`; one-line errors |
| Web interface, API | token and `Host` checks; open / reopen / errors (missing, a file, empty folder); overview = the code (the 10 dependencies, commands, entry points); file text, definitions, uses / used by; paths outside the repository refused (`../`, absolute, `.git/`); `--exclude`; folder completion; kept across a restart; rescan sees new files; one worker: queueing, cancelling a queued and a running job, the worker survives; `codeguide` errors become error events |
| Web interface, model | verified answer with the cited line in its excerpt; a follow-up; a false premise ("which environment variable changes it?") answered "there isn't one"; `explain` with every step verified and kept; docs for a small repository (all five pages, outside the repository, summaries and overview shown) |
| Web interface, browser | welcome → open through the dialog with folder completion → overview whose diagram has exactly the 10 dependencies; module click → its files; filter, open, jump to a definition; Explain → steps highlight lines; Ask → verified answer with excerpt → citation opens the file at the line → Back; reload keeps everything; generate docs → progress → pages, diagram, file links; errors shown, not thrown; dark theme; no sideways scrolling on a phone in any tab; no JavaScript errors |
| End-to-end (model) | verified answer on the right file; "not found" for SMS; a follow-up ("and how long does it wait?"); `explain` with every step's quote verified and "used by" computed; `docs`: all five files, links to real files, real paths and commands, rerun from the cache in < 3 s |

**Last run (2026-10-29): 34/34 passed** (28 offline in < 1 s; all in ~4 min), with `-W error::ResourceWarning`.

---

## Limits and ideas

- **Reading, not running:** run-time behaviour (dynamic imports, generated code, outside configuration) isn't visible.
- **Huge repositories:** `docs` summarises the 250 most important files by default; `ask` searches everything but relies on code words and paths for the rest. The llama.cpp spot check above shows it works but is less precise.
- **Interpretation errors** with real names and real lines pass the checks. The citations make them quick to verify.
- **Ideas:** per-language plugins for more exact parsing (tree-sitter isn't in the standard library); embeddings for very large repositories, if RAM allows.
