# How `codeguide` Works

What happens inside `codeguide`, and why it's built this way. For day-to-day use see [HOW-TO-USE.md](HOW-TO-USE.md); for the test results see [README.md](README.md).

---

## Contents

1. [The big picture](#1-the-big-picture)
2. [Reading the repository without a model](#2-reading-the-repository-without-a-model)
3. [Writing the docs](#3-writing-the-docs)
4. [Answering questions](#4-answering-questions)
5. [Keeping the model honest](#5-keeping-the-model-honest)
6. [Speed and memory on this machine](#6-speed-and-memory-on-this-machine)
7. [Why no embedding model](#7-why-no-embedding-model)
8. [The web interface](#8-the-web-interface)
9. [Limits](#9-limits)

---

## 1. The big picture

**The guiding rule: everything that can be computed is computed, and the model only describes.** File lists, languages, definitions, imports, the dependency diagram, entry points and commands come from plain code analysis. They're exact, instant and can't be invented. The model writes the explanations, and every name it uses is checked against the repository.

```mermaid
flowchart TD
    R["repository<br/>(git file list or folder walk)"] --> S["scan: languages, definitions,<br/>imports → file dependencies"]
    S --> M["modules + dependency diagram<br/>entry points, commands, git activity"]
    M --> MAP["codeguide map<br/>(no model)"]
    S --> FS["file summaries<br/>(model, cached per file content)"]
    FS --> MG["module guides<br/>(model, several per request)"]
    MG --> OV["overview: parts, run-time flow,<br/>reading order, commands"]
    M --> OV
    OV --> DOCS["codeguide docs<br/>README · ARCHITECTURE · MODULES · ONBOARDING · FILES"]
    S --> IX["search index<br/>(one chunk per function / class)"]
    FS --> IX
    IX --> ASK["codeguide ask / chat<br/>answers with checked file:line citations"]
    S --> EX["codeguide explain<br/>walkthrough with checked line quotes"]
```

| Command | Uses the model? | Typical time here |
|---|---|---|
| `map` | no | ~0.1 s small repo · ~2 s for llama.cpp (3,200 files, 930k lines) |
| `docs` | yes | ~1–2 s per file the first time; 0.1 s on a rerun with nothing changed |
| `ask` | yes | ~10–30 s per question (see [§6](#6-speed-and-memory-on-this-machine)) |
| `explain` | yes | ~10–20 s |

---

## 2. Reading the repository without a model

### Which files

- **In a git repository:** `git ls-files -co --exclude-standard`, i.e. tracked files plus new ones, minus whatever `.gitignore` excludes.
- **In a plain folder:** a walk that skips `node_modules`, `.venv`, `__pycache__`, `build`, `dist`, `target` and similar.
- **Also skipped:**
  - vendored code (`vendor/`, `third_party/`, `external/`…; use `--include-vendored` to read it);
  - lockfiles and minified files;
  - binary files (a zero byte in the first 8 KB);
  - files over 400 KB;
  - JSON over 16 KB (data, not code);
  - anything matching `--exclude`.
- **Files without an extension** (`bin/llm`) are recognised by their shebang line.

### Definitions ("symbols") and imports

| Language | Definitions | Imports → dependencies |
|---|---|---|
| Python | **`ast`** (exact): functions, classes, methods, `UPPER_CASE` constants, with start and end lines | `import` / `from … import`, relative imports resolved by package |
| JavaScript / TypeScript (+ Vue, Svelte) | functions, classes, arrow functions, constants | relative `import` / `require` / `export … from`, with extension and `index.*` resolution |
| C / C++ / CUDA / Objective-C / Metal | functions, structs / classes / enums, `#define` constants | `#include "…"` (relative, else by unique file name) |
| Go | functions, methods, types, constants | imports under the module path in `go.mod` |
| Rust | `fn`, `struct` / `enum` / `trait`, `impl`, constants | `mod x;`, `use crate::…` |
| Java / Kotlin / C# / Swift / Scala / Dart | classes, methods / `fun` | `import` matched to files |
| Shell | functions, constants | `source` / `.` |
| Make | targets | — |

Non-Python languages use line-based patterns, which are good enough to find *where* things are. A definition runs until the next one starts. External libraries are ignored: only imports that resolve to a file in the repository become dependencies.

### Modules

A module is a top-level folder. A folder is split one level down (recursively) when it's too big to be useful as a single module:
- it holds 40%+ of a repository of 12+ files (a `src/` or package folder), or
- it has over 150 files,

and only when the split gives real parts: at most 12 sub-folders, or 10+ files each. So llama.cpp's `ggml/src` becomes `ggml/src/ggml-cuda`, `ggml/src/ggml-vulkan`…, while `examples/` (40 tiny examples) stays one module.

### Facts found without the model

| Fact | Where it comes from |
|---|---|
| **Dependency diagram** | file imports grouped by module; drawn as Mermaid, edges labelled with import counts. On the test repository it matches the real imports exactly (10/10 edges) |
| **Entry points** | `if __name__ == "__main__"`, `__main__.py`, Go `package main` + `func main`, Rust `src/main.rs` / `src/bin`, C/C++ `int main(`, executable scripts, `bin` / `main` in `package.json`, console scripts in `pyproject.toml` / `setup.cfg` |
| **Commands** | Makefile / Justfile targets, npm scripts, `pyproject` scripts, and shell commands in fenced code blocks of README-level Markdown (a proper fence parser; continued lines with `\` are joined) |
| **Most changed files** | `git log --since=6.months --name-only` (shown only when there's real history) |
| **Importance** (what to read first) | how many files import it ×3, entry point +6, number of definitions; tests and non-code files lower, the top-level README higher |

---

## 3. Writing the docs

### Step 1: a summary of every file (cached)

Files are packed several per request (up to ~22,000 characters) and the model returns, for each file, `{path, summary, role, key_symbols}` in **JSON-schema mode**. `path` is an enum of the files in the request, and `role` is one of 11 fixed roles.

- **Small files** (≤ 6,000 characters) are sent whole. **Bigger ones** are sent as a **skeleton**: the first 25 lines, then every definition line with its line range and the first docstring/comment line. That's enough to say what a file is for, at a fraction of the reading time.
- **`key_symbols`** are kept only if they're real definitions of that file.
- **Empty files** (`__init__.py` markers) get a fixed description and no model call. They're never suggested as reading. Before this rule, the model invented roles for them ("makes the package's functions available").
- **The cache:** each result is stored under `~/.cache/codeguide/summaries/` keyed by *path + content hash + model*. A rerun re-reads only changed files. If a reply is cut off or misses files, those are retried in smaller groups.
- **Prompt rule (measured):** "describe only what the code shows". It exists because a summary once called a fixed 45-second retry pause "exponential backoff", and that claim then spread into the module guide and the overview. With the rule, the "exponential" claim disappeared in the rerun.

### Step 2: module guides, several per request

For each module the model gets its files' summaries and definitions, plus which modules it uses and is used by (computed, not guessed). It returns `{purpose, how_it_works, key_files[{path, why}], start_here}`. `key_files` and `start_here` are enums of the module's real, non-empty files. Up to 6 modules go in one request: the test repository went from 11 requests to 2, and `docs` from 198 s to 129 s.

### Step 3: the overview

Material:
- the start of the README;
- line counts per language;
- each module's purpose and dependencies;
- the computed entry points;
- the 40 most important files with their summaries;
- the commands found in the repository.

The model returns:
- `one_liner`, `summary` and `parts` (titled paragraphs);
- `flow` (what happens at run time, step by step);
- `entry_points` and `reading_order`, as **enums of real paths**;
- `commands`, as an **enum of the commands found in the repository**. A command that isn't documented can't appear.

### Step 4: Markdown

Everything is written to the output folder:
- every file name becomes a relative link to the real file;
- the diagram is inserted as computed;
- names the model used that couldn't be verified (see [§5](#5-keeping-the-model-honest)) are listed at the end of `ARCHITECTURE.md`.

Module guides and the overview are cached too (keyed by their exact input), so an unchanged repository costs nothing to re-document.

---

## 4. Answering questions

```mermaid
sequenceDiagram
    participant U as you
    participant C as codeguide
    participant M as model
    U->>C: "How many times does the sync worker retry?"
    C->>M: suggest search words (identifiers, file names)
    M-->>C: max_retries, retry, sync_worker, attempts…
    C->>C: BM25 over code chunks (+ path words + file summaries)
    C->>M: system rules · repository map · numbered code · question
    M-->>C: {found, answer, citations[{file, start_line, end_line, quote}]}
    C->>C: is each quote on those lines? any invented names?
    alt a check fails
        C->>M: "this quote isn't there / this name doesn't exist", answer again
    end
    C-->>U: answer + ✓ file:line citations
```

1. **The index:** every file is cut into chunks. Each chunk is either:
   - one top-level function or class (big classes by method, very long functions in 120-line parts), or
   - the file header (imports and constants, where values like `MAX_SYNC_RETRIES = 7` live), or
   - for files without definitions, 60-line windows.

   Each chunk is indexed with its code, its file path, its definition name *and its file's summary*. Identifiers are split at camelCase and snake_case (`parseHTTPRequest` → `parse`, `http`, `request`), with light stemming (`retries` → `retry`). The index is inverted (each word → the chunks that contain it, with counts), so a query scores only the chunks that share a word with it: 1.4 ms per query on llama.cpp's 27,412 chunks.
2. **Search words:** a short request asks the model for up to 12 words likely to be in the answering code: identifiers, file names, synonyms. This is the same technique that took doc-chat's paraphrased-question accuracy from 25 to 34 out of 37.
3. **Selection:** two BM25 rankings of all chunks, one for the question and one for the suggested words, are **interleaved**. That way the words can add code but never push out what matches the question itself; a run where the suggested words crowded out `detect_breaking()` is why. The best chunks are shown up to a budget of **18,000 characters**, merged per file, in file order, with line numbers. 30,000 was measured to give the same accuracy (26/29 vs 26/29, and 25/29 vs 26/29 in a second pair of runs) while being slower.
4. **The prompt is laid out for the cache.** System rules and the **repository map** (each important file with its one-line summary, up to 9,000 characters) come first and never change. llama-server keeps that prefix in its cache, so later questions don't re-read it. Then come the code, the conversation so far, and the question.
5. **The answer** is JSON: `found`, `answer`, and 1–4 `citations` of `{file, start_line, end_line, quote}`. `file` is an enum of the files actually shown, so the model can't cite a file it hasn't seen.
6. **The check** (next section). If it fails, the model gets exact feedback and tries again (up to 3 attempts).
7. **Second search:** if the answer is "not found", the next-best chunks are tried before saying so.

`explain` uses the same check. The file (or the definition's lines) is shown whole, with the summaries of the files it uses and is used by. Each walkthrough step must quote a real line.

---

## 5. Keeping the model honest

| Risk | What stops it |
|---|---|
| Inventing a file path in a list | **grammar-enforced enums.** `entry_points`, `reading_order`, `key_files` and citation files can only be real paths (repositories up to 400 candidate files; beyond that, paths are checked afterwards) |
| Inventing a command | commands are an enum of the ones the repository documents |
| Inventing a dependency | the diagram and the "uses / used by" lists are computed from imports, never written by the model |
| Inventing names in free text | **name check:** every `backticked` name and path-like word must appear somewhere in the repository's text. If not, the model is told which names don't exist and asked again. In `ask`, an answer that mentions an invented file (once: `setup/k8s/deployment.yaml`) fails the check and is retried |
| A quote that isn't in the code | **citation check:** the quote must be on the cited lines (± 3). Whitespace, `'` vs `"`, and `...` gaps in long lines don't matter. If it's elsewhere in that file or in another file shown, the location is corrected; if it's nowhere, the model must fix it |
| Guessing when the code doesn't say | prompt rule plus `found: false`; a second search before giving up |
| Embellishing ("exponential", "secure") | prompt rule "describe only what the code shows"; the evaluation checks the test repository's docs for 16 "tripwire" technologies it doesn't use (Redis, JWT, GraphQL…) |

What the checks **can't** catch: a wrong *interpretation* built from real names and real lines. The citations make that easy to check yourself: click and read.

---

## 6. Speed and memory on this machine

**Time goes into reading, not writing.** With the `coder` model, reading runs at ~800–950 tokens/s and writing at ~40–50 tokens/s.

| Task | What's read | Time |
|---|---|---|
| A question on a small repository | system + map + ~18k characters of code ≈ 7k tokens | ~8–15 s |
| A question on a bigger repository (gguf-py, this setup) | the same budget, but bigger chunks | ~20–45 s (more with a second search) |
| Summarising files | every file once (or its skeleton) | ~1–2 s per file |

What was done for speed:
- **Several files, several modules per request.** It cuts the per-request overhead: module guides went from 11 requests to 2.
- **Skeletons for big files.** Reading time scales with size.
- **Caching per file content.** A rerun reads only what changed: 0.1 s when nothing did.
- **A stable prompt prefix** (rules + repository map), which llama-server's cache reuses between questions.
- **Empty files get no model call.**

**Memory:** `codeguide` itself holds the repository's text and a word-count index. That's a few MB for most repositories, and well under 1 GB even for llama.cpp. It adds no model and no GPU memory. Everything goes through the one llama-server, so it fits the 12 GB VRAM / 16 GB RAM budget unchanged.

---

## 7. Why no embedding model

PROJECT-IDEAS marked this project as needing an embedding model (for search by meaning). On this machine that's a real cost:
- with `coder` loaded there's ~4 GB of RAM headroom;
- the router keeps one model at a time, so an embedding model would need a second server process.

So it was measured first. Below is retrieval recall, i.e. whether the right file is among the code shown to the model, for the 29 evaluation questions plus 8 deliberately **paraphrased** ones that avoid the code's own words ("what stops someone using an old login forever?" for `sessions.py`):

| Search | Budget 10k | 15k | 20k | 30k |
|---|---|---|---|---|
| code words + paths + file summaries | 29/29 · 7/8 | 28/29 · 8/8 | 28/29 · 8/8 | 29/29 · 8/8 |
| without file summaries | 29/29 · 7/8 | 28/29 · 8/8 | 29/29 · 7/8 | 29/29 · 8/8 |

(The default budget is 18k: between 15k and 20k here, and equal in answer accuracy to 30k when measured end to end.)

On repositories of this size, keyword search (with identifier splitting, paths and the model's suggested search words) already finds the right code, so embeddings would add memory pressure for no measurable gain. The summaries help where a question describes *what a file does* in words its code never uses; a unit test covers exactly that case. For very large repositories (thousands of files) embeddings could still help. See [§9](#9-limits).

---

## 8. The web interface

`codeguide-ui` is a thin layer over the same engine:

```mermaid
flowchart LR
    page["ui/index.html<br/><small>one file, no CDN</small>"] -->|"JSON + token"| srv["codeguide-ui<br/><small>stdlib HTTP server</small>"]
    srv -->|"imports"| cg["codeguide<br/><small>scan · Session · explain · write_docs</small>"]
    srv --> w["one worker thread<br/><small>jobs in order</small>"]
    w --> cg
    cg -->|"/v1/chat/completions"| llm["llama-server"]
    srv -.->|"server-sent events: progress, result"| page
```

- **Nothing is reimplemented.** The server loads the `codeguide` file as a module. *Open* calls `scan()`, *Ask* uses a `Session` per repository and model, *Explain* calls `explain()`, and *Docs* calls `write_docs()`. The answers, checks and caches are exactly the command line's.
- **Scans are kept in memory** per repository, so switching tabs or files costs nothing. They're redone on *Rescan* and when a repository is opened again. The file summaries shown are loaded from the same cache as `codeguide docs`, for the selected model.
- **Model work goes through one worker thread, in order,** because llama-server has one slot (`-np 1`); two requests at once would only slow both down.
  - Each job streams its progress lines to the page through **server-sent events**. `codeguide` gained a single hook for this: `progress()` calls `PROGRESS(msg)` when it's set.
  - **Cancelling** sets a flag. The hook raises at the next progress step, which is between two model requests, so the job never stops halfway through a reply.
- **The page is one HTML file** with no external resources: the Content-Security-Policy allows only the server itself. It contains three pieces of hand-written code:
  - **syntax highlighting:** a line tokenizer with block-comment and triple-quote state, for 37 languages;
  - **a Markdown renderer** for the docs and answers. Links to repository files become buttons that open the code, and the Mermaid block is replaced by the live diagram;
  - **the diagram layout:** cycles are broken with a depth-first search, modules are placed in columns by longest path, the order within each column is improved with barycentre sweeps, and the connections are drawn as curves whose thickness follows the import count. Modules with no imports either way go in a row underneath. Above 16 modules (the limit of the Mermaid diagram in the docs too) it shows the largest and most connected, and says so.
- **Security**, the same model as doc-chat's interface:
  - it listens on 127.0.0.1 only;
  - each run makes a random token, which every API call must send;
  - the `Host` header must be local, which stops DNS-rebinding pages from using the API;
  - files are served only if they're in the scanned repository's file list, so `../` paths and `.git/` are refused;
  - *Open in editor* starts `code --goto` with a path from that same list.
- **Saved:** one JSON file per repository in `~/.local/share/codeguide-ui/repos/`, holding its settings, questions and answers, and its last 60 explanations. Docs go to `docs/<id>/` there.

Measured on this machine:
- the invented repository opens in 0.01 s;
- **llama.cpp** (3,215 files, 86 modules) opens in 1.8 s, and its overview takes 0.16 s (mostly `git log`);
- the page itself is 115 KB.

---

## 9. Limits

- **Reading, not running.** Run-time behaviour (dynamic imports, generated code, configuration from outside the repository) isn't visible.
- **Line-pattern parsing** for non-Python languages finds definitions well but not perfectly (e.g. C++ templates and macros). It affects where chunks start, not correctness of quotes.
- **Huge repositories:** `docs` summarises the 250 most important files by default (`--max-files`), because reading thousands of files takes hours. `ask` still searches everything, but without summaries for the rest.
- **Interpretation errors** pass the checks if every name and line is real. The evaluation's tripwires and spot checks found the one case described in [§3](#3-writing-the-docs), which the prompt rule fixed.
- **Single model at a time:** `codeguide` and other tools share the one llama-server. Requests wait their turn.
