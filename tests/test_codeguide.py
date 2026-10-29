#!/usr/bin/env python3
"""Tests for codeguide.

  python3 tests/test_codeguide.py           all tests (the WithServer group needs `llm start`)
  python3 tests/test_codeguide.py Offline   only the tests that don't need the server
"""
import importlib.machinery, importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "codeguide")
CACHE_DIR = tempfile.mkdtemp(prefix="codeguide-cache-")
os.environ["CODEGUIDE_CACHE"] = CACHE_DIR  # never touch the real cache
sys.path.insert(0, HERE)
import fixtures  # noqa: E402

loader = importlib.machinery.SourceFileLoader("codeguide", SCRIPT)
spec = importlib.util.spec_from_loader("codeguide", loader)
cg = importlib.util.module_from_spec(spec)
loader.exec_module(cg)


def server_up():
    try:
        urllib.request.urlopen(cg.URL + "/health", timeout=3)
        return True
    except OSError:
        return False


def run(*args, cwd=None):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=900, cwd=cwd)


def write(root, files):
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb" if isinstance(text, bytes) else "w") as f:
            f.write(text)


class Offline(unittest.TestCase):
    """Scanning, symbols, imports, grouping, search and the checks: no model needed."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cg-test-")
        cls.fx = fixtures.build_repo(cls.tmp)
        cls.repo = cg.scan(cls.fx)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def setUp(self):
        self.d = tempfile.mkdtemp(dir=self.tmp)

    # scanning
    def test_git_repo_respects_gitignore(self):
        write(self.fx, {"secret.db": "x", "node_modules/pkg/index.js": "export const A = 1;\n", "notes/todo.md": "# todo\n"})
        repo = cg.scan(self.fx)
        paths = set(repo.by_path)
        self.assertNotIn("secret.db", paths)
        self.assertNotIn("node_modules/pkg/index.js", paths)
        self.assertIn("notes/todo.md", paths)  # untracked but not ignored: included
        os.remove(os.path.join(self.fx, "notes/todo.md"))
        os.rmdir(os.path.join(self.fx, "notes"))
        self.assertTrue(repo.is_git)

    def test_plain_folder_skips_junk(self):
        write(self.d, {"app.py": "def main():\n    pass\n", "node_modules/x/y.js": "var a;\n", ".venv/lib/z.py": "x = 1\n",
                       "vendor/lib.c": "int f(void) { return 1; }\n", "img.png": b"\x89PNG\r\n\x1a\n\0\0\0",
                       "big.py": "x = 1\n" * 100_000, "package-lock.json": "{}", "app.min.js": "var a=1;" * 200,
                       "data.json": json.dumps(list(range(10_000))), "conf.json": '{"a": 1}',
                       "bin/tool": "#!/usr/bin/env python3\nprint('hi')\n"})
        repo = cg.scan(self.d)
        self.assertEqual(sorted(repo.by_path), ["app.py", "bin/tool", "conf.json"])
        self.assertFalse(repo.is_git)
        self.assertEqual(repo.by_path["bin/tool"].lang, "Python")  # from the shebang
        self.assertTrue(set(repo.skipped) >= {"binary", "over 400 KB", "data files", "lockfiles / minified"})
        self.assertEqual(len(cg.scan(self.d, include_vendored=True).files), 4)

    def test_exclude(self):
        repo = cg.scan(self.fx, exclude=["web/*", "tests/test_splits.py"])
        self.assertFalse(any(p.startswith("web/") for p in repo.by_path))
        self.assertNotIn("tests/test_splits.py", repo.by_path)
        self.assertIn("tests/test_rounding.py", repo.by_path)
        r = run("map", self.fx, "--exclude", "ledger/*", "--json")
        self.assertFalse([p for m in json.loads(r.stdout)["modules"].values() for p in m if p.startswith("ledger/")])

    def test_errors_are_one_clean_line(self):
        empty = tempfile.mkdtemp(dir=self.tmp)
        cases = [(["map", "/no/such/dir"], "not a folder"), (["map", empty], "no source files"),
                 (["ask", self.fx, "  "], "question is empty"), (["explain", "/no/file.py"], "file not found"),
                 (["explain", os.path.join(self.fx, "ledger/config.py:nope")], "no definition named 'nope'")]
        for args, msg in cases:
            r = run(*args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn(msg, r.stderr, args)
            self.assertNotIn("Traceback", r.stderr, args)

    # symbols
    def test_python_symbols(self):
        f = self.repo.by_path["ledger/auth/sessions.py"]
        names = {s[0]: s for s in f.symbols}
        self.assertEqual(names["SESSION_TTL"][1], "constant")
        self.assertEqual(names["require_session"][1], "function")
        start, end = names["require_session"][2:]
        self.assertTrue(f.lines[start - 1].startswith("def require_session"))
        self.assertGreater(end, start + 5)
        self.assertIn(("EntryIn.parse", "method"), {(s[0], s[1]) for s in self.repo.by_path["ledger/api/schemas.py"].symbols})

    def test_other_language_symbols(self):
        write(self.d, {
            "a.js": "export async function load(x) {}\nexport class View {}\nconst add = (a, b) => a + b;\nexport const MAX_ITEMS = 5;\n",
            "b.go": "package main\n\ntype Server struct{}\n\nfunc (s *Server) Start() error {\n\treturn nil\n}\n\nfunc main() {}\n",
            "c.rs": "pub struct Cache;\nimpl Cache {}\npub fn get(k: u32) -> u32 { k }\npub const LIMIT: u32 = 3;\n",
            "d.c": "#define BUF_SIZE 64\nstruct node {\n  int v;\n};\nstatic int add_one(int x)\n{\n  return x + 1;\n}\nint main(void) {\n  return 0;\n}\n",
            "e.sh": "#!/bin/bash\nRETRIES=3\nbackup() {\n  echo hi\n}\n", "Makefile": "build:\n\tcc d.c\ntest: build\n\t./a.out\n",
            "f.kt": "class Repo {\n  fun load(id: Int): String = \"\"\n}\n"})
        repo = cg.scan(self.d)
        got = {p: {s[0] for s in f.symbols} for p, f in repo.by_path.items()}
        self.assertEqual(got["a.js"], {"load", "View", "add", "MAX_ITEMS"})
        self.assertEqual(got["b.go"], {"Server", "Start", "main"})
        self.assertEqual(got["c.rs"], {"Cache", "get", "LIMIT"})
        self.assertEqual(got["d.c"], {"BUF_SIZE", "node", "add_one", "main"})
        self.assertEqual(got["e.sh"], {"RETRIES", "backup"})
        self.assertEqual(got["Makefile"], {"build", "test"})
        self.assertEqual(got["f.kt"], {"Repo", "load"})

    # imports → dependencies
    def test_import_resolution(self):
        self.assertEqual(self.repo.by_path["ledger/server.py"].deps, {"ledger/api/routes.py", "ledger/storage/db.py"})
        self.assertEqual(self.repo.by_path["web/src/app.js"].deps, {"web/src/api.js", "web/src/format.js"})
        write(self.d, {"pkg/__init__.py": "", "pkg/core.py": "from . import util\nfrom .util import helper\nfrom ..top import x\n",
                       "pkg/util.py": "def helper():\n    pass\n", "top.py": "x = 1\n",
                       "src/main.c": '#include "net/socket.h"\n#include <stdio.h>\n', "src/net/socket.h": "int s;\n",
                       "ui/index.js": "export const a = 1;\n", "ui/main.js": "import { a } from './index';\nconst b = require('./lib/b.js');\n",
                       "ui/lib/b.js": "module.exports = 1;\n", "run.sh": "#!/bin/sh\n. ./lib.sh\n", "lib.sh": "f() { :; }\n"})
        repo = cg.scan(self.d)
        self.assertEqual(repo.by_path["pkg/core.py"].deps, {"pkg/util.py", "pkg/__init__.py", "top.py"})
        self.assertEqual(repo.by_path["src/main.c"].deps, {"src/net/socket.h"})
        self.assertEqual(repo.by_path["ui/main.js"].deps, {"ui/index.js", "ui/lib/b.js"})
        self.assertEqual(repo.by_path["run.sh"].deps, {"lib.sh"})

    def test_module_edges_match_the_code(self):
        self.assertEqual(set(self.repo.module_edges()), fixtures.EXPECTED_EDGES)
        self.assertTrue({"ledger", "ledger/api", "ledger/auth", "ledger/sync"} <= set(self.repo.modules))  # split by sub-package

    def test_big_folders_split_but_many_tiny_ones_do_not(self):
        files = {f"engine/backend{i}/k{j}.c": f"int f{i}_{j}(void) {{ return {j}; }}\n" for i in range(3) for j in range(60)}
        files.update({f"examples/ex{i}/main.c": "int main(void) { return 0; }\n" for i in range(40)})
        files.update({f"examples/ex{i}/README.md": "# example\n" for i in range(40)})
        write(self.d, files)
        mods = cg.scan(self.d).modules
        self.assertIn("engine/backend0", mods)   # 180 files in 3 parts: split
        self.assertIn("examples", mods)          # 80 files in 40 tiny parts: kept whole
        self.assertNotIn("examples/ex1", mods)

    def test_mermaid(self):
        m = cg.mermaid_modules(self.repo)
        self.assertTrue(m.startswith("flowchart LR"))
        ids = dict(l.strip().split("[", 1) for l in m.split("\n")[1:] if "[" in l and "-->" not in l)
        self.assertIn('"ledger/api<br/><small>3 files</small>"]', ids.values())
        self.assertEqual(sum("-->" in l for l in m.split("\n")), len(fixtures.EXPECTED_EDGES))
        self.assertIn("docs<br/><small>1 file</small>", m)

    # facts found without the model
    def test_entry_points_and_commands(self):
        entries = {e["path"] for e in cg.entry_points(self.repo)}
        self.assertEqual(entries, {"ledger/server.py", "ledger/cli.py", "scripts/backup.sh"})
        cmds = [c["command"] for c in cg.commands(self.repo)]
        for c in ("make run", "make test", "npm run dev", "lumen"):
            self.assertIn(c, cmds)
        self.assertNotIn("all", cmds)

    def test_readme_code_blocks(self):
        md = "Intro\n\n```bash\nmake build\n```\n\nProse with make words.\n\n```mermaid\nflowchart\n```\n\n```fish\ncmake -B build \\\n  -DOPT=ON\nllm start  # starts it\n```\n"
        write(self.d, {"README.md": md, "main.py": "def main():\n    pass\n"})
        cmds = [c["command"] for c in cg.commands(cg.scan(self.d))]
        self.assertEqual(cmds, ["make build", "cmake -B build -DOPT=ON", "llm start"])  # no prose, no mermaid

    # search
    def test_code_words(self):
        w = cg.code_words("parseHTTPRequest max_sync_retries")
        for x in ("parsehttprequest", "parse", "http", "request", "max_sync_retries", "max", "sync", "retry"):
            self.assertIn(x, w)

    def test_index_finds_the_right_code(self):
        idx = cg.Index(self.repo)
        top = lambda q: idx.chunks[idx.rank(q)[0]]["file"]  # noqa: E731
        self.assertEqual(top("sync retries"), "ledger/sync/worker.py")
        self.assertEqual(top("password hashing scrypt"), "ledger/auth/passwords.py")
        self.assertEqual(top("currency format locale"), "web/src/format.js")

    def test_summaries_make_search_find_meaning(self):
        repo = cg.scan(self.fx)
        idx = cg.Index(repo)
        q = "what protects the household records on an external drive"  # no word of the script's own text
        before = idx.chunks[idx.rank(q)[0]]["file"]
        repo.by_path["scripts/backup.sh"].summary = "Protects all household records with an external drive."
        idx2 = cg.Index(repo)
        self.assertNotEqual(before, "scripts/backup.sh")  # the code itself shares no words with the question
        self.assertEqual(idx2.chunks[idx2.rank(q)[0]]["file"], "scripts/backup.sh")

    def test_search_words_cannot_push_out_the_question(self):
        idx = cg.Index(self.repo)
        noisy = " ".join(["format currency locale display intl"] * 5)  # words that all point elsewhere
        picked = idx.select("How many times does the sync worker retry?", budget=1500, extra=noisy)
        files = [c["file"] for c in picked]
        self.assertIn("ledger/sync/worker.py", files)
        self.assertIn("web/src/format.js", files)

    def test_huge_lines_never_blow_the_budget(self):
        # mostly normal code with some very long lines (embedded data), like llama.cpp's generated sources
        body = [f"    DATA_{i} = '{'x' * 5000}'" if i % 40 == 0 else f"    value_{i} = {i}" for i in range(1200)]
        write(self.d, {"gen.py": "def blob():\n" + "\n".join(body) + "\n", "main.py": "from gen import blob\n\ndef run():\n    return blob()\n"})
        repo = cg.scan(self.d)
        self.assertIn("gen.py", repo.by_path)  # not skipped as minified or too big
        idx = cg.Index(repo)
        code, shown = cg.show_chunks(repo, idx.select("blob data value", budget=18_000))
        self.assertIn("gen.py", shown)
        self.assertLess(len(code), 18_000)
        self.assertTrue(all(len(l) < cg.SHOW_LINE + 20 for l in code.split("\n")))

    def test_chunks_cover_header_and_definitions(self):
        f = self.repo.by_path["ledger/sync/worker.py"]
        labels = [c[2] for c in cg.chunks_of(f)]
        self.assertEqual(labels[0], "worker.py header")
        self.assertIn("push", labels)
        self.assertIn("MAX_SYNC_RETRIES", labels)

    # checking the model's citations and names
    def test_find_quote(self):
        lines = self.repo.by_path["ledger/sync/worker.py"].lines
        n = next(i for i, l in enumerate(lines, 1) if l.startswith("MAX_SYNC_RETRIES"))
        self.assertEqual(cg.find_quote(lines, "MAX_SYNC_RETRIES = 7"), n)
        self.assertEqual(cg.find_quote(lines, "  MAX_SYNC_RETRIES   =  7  "), n)        # whitespace-insensitive
        self.assertEqual(cg.find_quote(lines, f"{n:>5}│ MAX_SYNC_RETRIES = 7"), n)       # line-number prefix copied too
        self.assertIsNone(cg.find_quote(lines, "MAX_SYNC_RETRIES = 9"))
        self.assertIsNone(cg.find_quote(lines, "MAX_SYNC_RETRIES = 7", 1, n - 1))       # outside the range
        push = next(i for i, l in enumerate(lines, 1) if "urllib.request.Request(PUSH_URL" in l)
        self.assertEqual(cg.find_quote(lines, "req = urllib.request.Request(PUSH_URL, ... {'Content-Type': 'application/json'})"), push)
        self.assertIsNone(cg.find_quote(lines, "req = urllib.request.Request(PUSH_URL, ... {'Content-Type': 'text/xml'})"))

    def test_check_citations(self):
        lines = self.repo.by_path["ledger/sync/worker.py"].lines
        n = next(i for i, l in enumerate(lines, 1) if l.startswith("MAX_SYNC_RETRIES"))
        ok = cg.check_citations(self.repo, {"found": True, "citations": [
            {"file": "ledger/sync/worker.py", "start_line": n, "end_line": n, "quote": "MAX_SYNC_RETRIES = 7"}]}, [])
        self.assertTrue(ok["ok"])
        moved = cg.check_citations(self.repo, {"found": True, "citations": [
            {"file": "ledger/sync/worker.py", "start_line": n + 15, "end_line": n + 15, "quote": "MAX_SYNC_RETRIES = 7"}]}, [])
        self.assertEqual((moved["results"][0]["start_line"], moved["results"][0]["moved_from"]), (n, f"ledger/sync/worker.py:{n + 15}"))
        other = cg.check_citations(self.repo, {"found": True, "citations": [
            {"file": "ledger/config.py", "start_line": 3, "end_line": 3, "quote": "MAX_SYNC_RETRIES = 7"}]}, ["ledger/sync/worker.py"])
        self.assertEqual(other["results"][0]["file"], "ledger/sync/worker.py")
        bad = cg.check_citations(self.repo, {"found": True, "citations": [
            {"file": "ledger/sync/worker.py", "start_line": 1, "end_line": 1, "quote": "RETRY_LIMIT = 3"}]}, ["ledger/sync/worker.py"])
        self.assertFalse(bad["ok"])
        self.assertIn("RETRY_LIMIT = 3", bad["feedback"])
        self.assertFalse(cg.check_citations(self.repo, {"found": True, "citations": []}, [])["ok"])
        self.assertTrue(cg.check_citations(self.repo, {"found": False, "citations": []}, [])["ok"])

    def test_unknown_mentions(self):
        text = ("`split_evenly` in `ledger/billing/splits.py` uses `round_half_even()`; the `push` loop retries "
                "`MAX_SYNC_RETRIES` times. `make run` starts it. Also `validate_token` in auth/tokens.py and `RetryPolicy`.")
        self.assertEqual(cg.unknown_mentions(self.repo, text), ["RetryPolicy", "auth/tokens.py", "validate_token"])
        # strings from the code that look like paths are not invented files (this once made answers back off)
        self.assertEqual(cg.unknown_mentions(self.repo, "Default `~/.lumen/ledger.db`; route `/v2/settle`; `PUSH_URL`."), [])
        self.assertEqual(cg.unknown_mentions(self.repo, "It is defined in `setup/k8s/deployment.yaml`."), ["setup/k8s/deployment.yaml"])
        # a place in a file is not a name: `path:line` and `path:a-b` (seen in real answers)
        self.assertEqual(cg.unknown_mentions(self.repo, "See `ledger/server.py:7` and `ledger/billing/splits.py:7-14`."), [])
        self.assertIn("ledger/nope.py", cg.unknown_mentions(self.repo, "See `ledger/nope.py:7`."))  # still caught
        # a one-letter name in backticks must not shift the pairing (it made "` will now get `" a "name")
        self.assertEqual(cg.mentions("Callers passing `None` as `a` will now get `ValueError`."), {"None", "ValueError"})
        self.assertEqual(cg.unknown_mentions(self.repo, "If `x` is empty, `split_evenly` returns `{}`."), [])

    def test_trivial_files_and_path_enum(self):
        self.assertTrue(cg.trivial(self.repo.by_path["ledger/api/__init__.py"]))
        self.assertFalse(cg.trivial(self.repo.by_path["ledger/__init__.py"]))  # holds VERSION
        self.assertFalse(cg.trivial(self.repo.by_path["scripts/backup.sh"]))  # two real lines under comments
        short = cg.File("NOTES.md", "Markdown", "# Notes\n\nOne line of text.\n")
        self.assertFalse(cg.trivial(short))  # a Markdown heading is not a comment
        self.assertEqual(cg.path_field(["b", "a", "a"]), {"type": "string", "enum": ["a", "b"]})
        self.assertNotIn("enum", cg.path_field([f"f{i}" for i in range(cg.ENUM_LIMIT + 1)]))

    def test_skeleton_of_a_big_file(self):
        f = cg.File("big.py", "Python", '"""Big module."""\n' + "\n".join(f"def f{i}():\n    return {i}\n" for i in range(800)))
        cg.extract(f)
        sk = cg.skeleton(f)
        self.assertLessEqual(len(sk), cg.FULL_TEXT + 500)
        self.assertIn("def f30():  [lines", sk)
        self.assertIn("definitions in total", sk)

    def test_map_json(self):
        r = run("map", self.fx, "--json")
        d = json.loads(r.stdout)
        self.assertEqual(d["files"], len(self.repo.files))
        self.assertEqual({(e["from"], e["to"]) for e in d["module_edges"]}, fixtures.EXPECTED_EDGES)
        self.assertTrue(d["mermaid"].startswith("flowchart"))


GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def build_change_repo():
    """A repository whose `feature` branch has every kind of change: modified, renamed, deleted, binary, a path with
    spaces and non-ASCII characters. Hostile git settings are on, to prove they don't change what's parsed."""
    root = tempfile.mkdtemp(prefix="cg-diff-")
    git = lambda *a: subprocess.run(["git", "-C", root, *a], check=True, capture_output=True, env=GIT_ENV)  # noqa: E731

    def write(rel, text):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    git("init", "-q", "-b", "main")
    git("config", "diff.noprefix", "true")
    git("config", "diff.external", "false")
    write("calc.py", "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n")
    write("old_name.py", "X = 1\n\ndef helper():\n    return X\n")
    write("gone.py", "def legacy():\n    pass\n")
    git("add", "-A")
    git("commit", "-qm", "initial")
    git("checkout", "-qb", "feature")
    write("calc.py", "def add(a, b):\n    if a is None:\n        raise ValueError('a is None')\n    return a + b\n\n\n"
                     "def mul(a, b):\n    return a * b\n")
    git("mv", "old_name.py", "new_name.py")
    write("new_name.py", "X = 1\n\ndef helper():\n    return X + 1\n")
    git("rm", "-q", "gone.py")
    with open(os.path.join(root, "logo.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n\0\0\0\x01")
    write("dir with space/ünïcode file.py", "def hello():\n    return 'hi'\n")
    git("add", "-A")
    git("commit", "-qm", "feat: validate add, add mul")
    return root


class Changes(unittest.TestCase):
    """codeguide diff: the facts computed from git (no model), on every kind of change."""

    @classmethod
    def setUpClass(cls):
        cls.root = build_change_repo()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def write(self, rel, text):
        with open(os.path.join(self.root, rel), "w") as f:
            f.write(text)

    def test_every_kind_of_change(self):
        info = cg.collect_changes(self.root)
        self.assertEqual(info["base"], "merge-base with main")
        self.assertEqual([c["subject"] for c in info["commits"]], ["feat: validate add, add mul"])
        f = {x["path"]: x for x in info["files"]}
        self.assertEqual(set(f), {"calc.py", "new_name.py", "gone.py", "logo.png", "dir with space/ünïcode file.py"})
        self.assertEqual((f["calc.py"]["status"], f["calc.py"]["added"], f["calc.py"]["deleted"]), ("modified", 4, 2))
        self.assertEqual((f["calc.py"]["symbols_added"], f["calc.py"]["symbols_removed"], f["calc.py"]["symbols_changed"]),
                         (["mul"], ["sub"], ["add"]))
        self.assertEqual((f["new_name.py"]["status"], f["new_name.py"]["old_path"], f["new_name.py"]["symbols_changed"]),
                         ("renamed", "old_name.py", ["helper"]))
        self.assertEqual((f["gone.py"]["status"], f["gone.py"]["old_path"], f["gone.py"]["symbols_removed"]), ("deleted", None, ["legacy"]))
        self.assertTrue(f["logo.png"]["binary"])
        self.assertEqual(f["dir with space/ünïcode file.py"]["symbols_added"], ["hello"])
        self.assertEqual(cg.side_lines(f["calc.py"], "new")[3], "        raise ValueError('a is None')")
        self.assertEqual(cg.side_lines(f["calc.py"], "old")[5], "def sub(a, b):")
        text, _ = cg.diff_for_model(info["files"])
        self.assertIn("(not shown: binary)", text)
        self.assertIn("+     new 2 │     if a is None:", text)

    def test_uncommitted_work_includes_untracked_files(self):
        with open(os.path.join(self.root, "calc.py")) as f:
            original = f.read()
        self.write("calc.py", original + "\n# note\n")
        self.write("fresh.py", "def fresh():\n    return 1\n")
        try:
            info = cg.collect_changes(self.root, uncommitted=True)
            f = {x["path"]: x for x in info["files"]}
            self.assertEqual(f["calc.py"]["status"], "modified")
            self.assertEqual((f["fresh.py"]["status"], f["fresh.py"]["untracked"], f["fresh.py"]["symbols_added"]),
                             ("added", True, ["fresh"]))
        finally:
            self.write("calc.py", original)
            os.remove(os.path.join(self.root, "fresh.py"))

    def test_edge_cases_and_bad_input(self):
        self.assertEqual(cg.collect_changes(self.root, base="HEAD", head="HEAD")["files"], [])
        self.assertEqual(cg.collect_changes(self.root, base="")["base"], "merge-base with main")  # empty = not given
        for bad in ("--output=/tmp/x", "-x", "a b", "HEAD\nx", "nope"):
            with self.assertRaises(cg.GitError, msg=bad):
                cg.collect_changes(self.root, base=bad)
        with self.assertRaises(cg.GitError):
            cg.collect_changes(tempfile.mkdtemp())  # not a git repository
        empty = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", empty], check=True)
        with open(os.path.join(empty, "a.py"), "w") as f:
            f.write("x = 1\n")
        with self.assertRaisesRegex(cg.GitError, "no commits yet"):
            cg.collect_changes(empty)
        self.assertEqual([x["status"] for x in cg.collect_changes(empty, uncommitted=True)["files"]], ["added"])
        self.assertEqual(cg.collect_changes(self.root, head="main")["base"], "the empty tree (first commit)")
        shallow = os.path.join(tempfile.mkdtemp(), "s")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "feature", f"file://{self.root}", shallow],
                       check=True, capture_output=True)
        with self.assertRaisesRegex(cg.GitError, "shallow clone"):
            cg.collect_changes(shallow)  # not "everything is new": the parent just wasn't fetched
        with self.assertRaisesRegex(cg.GitError, "either `head` or `uncommitted`"):
            cg.collect_changes(self.root, head="HEAD", uncommitted=True)

    def test_submodules_are_read_too(self):
        """A parent repository with a submodule: git lists the submodule as one entry; its files must be scanned."""
        tmp = tempfile.mkdtemp(prefix="cg-sub-")
        child, parent = os.path.join(tmp, "child"), os.path.join(tmp, "parent")
        git = lambda d, *a: subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, env=GIT_ENV)  # noqa: E731
        for d in (child, parent):
            os.makedirs(d)
            git(d, "init", "-q", "-b", "main")
        with open(os.path.join(child, "lib.py"), "w") as f:
            f.write("def helper():\n    return 1\n")
        git(child, "add", "-A")
        git(child, "commit", "-qm", "child")
        with open(os.path.join(parent, "main.py"), "w") as f:
            f.write("from lib.lib import helper\n")
        git(parent, "-c", "protocol.file.allow=always", "submodule", "add", "-q", child, "lib")
        os.makedirs(os.path.join(parent, "nested"))  # a nested repository that isn't a submodule (yet)
        git(os.path.join(parent, "nested"), "init", "-q")
        with open(os.path.join(parent, "nested", "tool.py"), "w") as f:
            f.write("X = 1\n")
        paths = {f.path for f in cg.scan(parent).files}
        self.assertTrue({"main.py", "lib/lib.py", "nested/tool.py"} <= paths, paths)
        os.makedirs(os.path.join(tmp, "empty-sub"))  # an uninitialised submodule: an empty folder, skipped quietly
        shutil.rmtree(tmp, ignore_errors=True)

    def test_an_empty_diff_needs_no_model(self):
        res = cg.explain_changes(self.root, "no-such-model", base="HEAD", head="HEAD")
        self.assertEqual((res["files_changed"], res["verified"], res["attempts"]), (0, True, 0))


@unittest.skipUnless(server_up(), "llama-server not running (llm start)")
class WithServer(unittest.TestCase):
    """End-to-end against the loaded model, on the fictional repository."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cg-test-")
        cls.fx = fixtures.build_repo(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def ask(self, q):
        r = run("ask", self.fx, q, "--json")
        self.assertNotIn("Traceback", r.stderr)
        return json.loads(r.stdout)

    def test_answer_with_verified_citation(self):
        res = self.ask("Which port does the API server listen on by default?")
        self.assertTrue(res["found"])
        self.assertIn("8423", res["answer"])
        self.assertTrue(res["verified"])
        self.assertIn("ledger/server.py", [c["file"] for c in res["checks"]])

    def test_not_in_the_code(self):
        self.assertFalse(self.ask("Which function sends SMS notifications?")["found"])

    def test_follow_up(self):
        s = cg.Session(cg.scan(self.fx), cg.pick_model(None))
        first = s.ask("Which constant limits how often the sync worker retries?")
        self.assertIn("MAX_SYNC_RETRIES", first["answer"])
        second = s.ask("And how long does it wait between attempts?")
        self.assertIn("45", second["answer"])

    def test_explain_symbol(self):
        r = run("explain", os.path.join(self.fx, "ledger/billing/splits.py:split_evenly"), "--json")
        res = json.loads(r.stdout)
        self.assertGreaterEqual(len(res["steps"]), 2)
        self.assertTrue(all(s["status"] == "ok" for s in res["steps"]), res["steps"])
        self.assertEqual(res["used_by"], sorted(["ledger/api/routes.py", "ledger/cli.py", "tests/test_splits.py"]))
        self.assertIn("first", (res["summary"] + " ".join(s["text"] for s in res["steps"])).lower())

    def test_docs(self):
        out = os.path.join(self.tmp, "docs")
        r = run("docs", self.fx, "--out", out, "--json")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        res = json.loads(r.stdout)
        self.assertEqual(set(res["files"]), {"README.md", "ARCHITECTURE.md", "MODULES.md", "ONBOARDING.md", "FILES.md"})
        arch = open(os.path.join(out, "ARCHITECTURE.md")).read()
        self.assertIn("```mermaid", arch)
        self.assertIn("../lumen-ledger/ledger/server.py", arch)  # links point at the real files
        data = json.load(open(os.path.join(out, "codeguide.json")))
        repo = cg.scan(self.fx)
        for r_ in data["overview"]["reading_order"] + data["overview"]["entry_points"]:
            self.assertIn(r_["path"], repo.by_path)
        self.assertTrue({"make run", "make test"} & {c["command"] for c in data["overview"]["commands"]})
        again = run("docs", self.fx, "--out", out, "--json")  # nothing changed: everything from the cache
        self.assertLess(json.loads(again.stdout)["seconds"], 3)


    def test_explain_changes_with_verified_citations(self):
        root = build_change_repo()
        res = cg.explain_changes(root, cg.pick_model(None), repo=cg.scan(root))
        self.assertTrue(res["verified"], res)
        self.assertEqual(res["unverified_names"], [])
        self.assertTrue(res["summary"] and res["changes"])
        self.assertIn("calc.py", {c["file"] for ch in res["changes"] for c in ch["citations"]})
        self.assertNotRegex(res["summary"].lower(), r"\b(likely|probably|presumably)\b")
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(CACHE_DIR, ignore_errors=True)
