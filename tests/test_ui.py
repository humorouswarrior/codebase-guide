#!/usr/bin/env python3
"""Tests for codeguide-ui (the web interface).

  python3 tests/test_ui.py              all (model tests need `llm start`; browser tests need Brave/Chromium)
  python3 tests/test_ui.py Api          only the API tests that don't need the model
  SHOTS=dir python3 tests/test_ui.py    also save browser screenshots to dir

Browser tests drive a real headless Chromium-family browser over the DevTools protocol (a small websocket
client below, standard library only): the repository is opened through the real dialog, questions go through
the real form, and every JavaScript error on the page fails the test.
"""
import base64, importlib.machinery, importlib.util, json, os, re, shutil, socket, struct, subprocess, sys, tempfile
import threading, time, unittest, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402

DATA = tempfile.mkdtemp(prefix="codeguide-ui-test-")
os.environ["CODEGUIDE_UI_DATA"] = os.path.join(DATA, "data")
os.environ["CODEGUIDE_CACHE"] = os.path.join(DATA, "cache")
loader = importlib.machinery.SourceFileLoader("codeguide_ui", os.path.join(ROOT, "codeguide-ui"))
spec = importlib.util.spec_from_loader("codeguide_ui", loader)
ui = importlib.util.module_from_spec(spec)
loader.exec_module(ui)
REPO = fixtures.build_repo(os.path.join(DATA, "repos"))

BROWSER = next((shutil.which(b) for b in ("chromium", "google-chrome", "brave", "brave-browser", "microsoft-edge")
                if shutil.which(b)), None)


def llm_up():
    try:
        urllib.request.urlopen(ui.cg.URL + "/health", timeout=3)
        return True
    except OSError:
        return False


def tiny_repo():
    """A 3-file repository: quick enough to generate docs for in a test."""
    root = os.path.join(DATA, "repos", "tiny-notes")
    files = {
        "README.md": "# tiny-notes\n\nKeeps short notes in a JSON file. Run it with `python -m notes.main add hello`.\n",
        "notes/__init__.py": "",
        "notes/store.py": 'import json, os\n\nNOTES_FILE = os.path.expanduser("~/.tiny-notes.json")\n\n\n'
                          'def load():\n    """All notes, oldest first."""\n    if not os.path.exists(NOTES_FILE):\n        return []\n'
                          '    with open(NOTES_FILE) as f:\n        return json.load(f)\n\n\n'
                          'def save(notes):\n    with open(NOTES_FILE, "w") as f:\n        json.dump(notes[-500:], f)\n',
        "notes/main.py": 'import sys\n\nfrom notes import store\n\n\ndef add(text):\n    notes = store.load()\n    notes.append(text)\n'
                         '    store.save(notes)\n\n\ndef main(argv):\n    if argv[:1] == ["add"]:\n        add(" ".join(argv[1:]))\n'
                         '    else:\n        for n in store.load():\n            print("-", n)\n\n\n'
                         'if __name__ == "__main__":\n    main(sys.argv[1:])\n',
    }
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), "w") as f:
            f.write(text)
    return root


class Server:
    """codeguide-ui in a background thread on a free port, with its own empty data folder."""

    def __init__(self):
        ui.DATA = tempfile.mkdtemp(dir=DATA, prefix="data-")
        self.srv = ui.make_server(0)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.token = ui.Handler.app.token
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, path, body=None, headers=None, token=True):
        h = {"Content-Type": "application/json", **({"X-Codeguide-Token": self.token} if token else {}), **(headers or {})}
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, headers=h, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(r, timeout=600) as resp:
                ctype, out = resp.headers.get("Content-Type", ""), resp.read()
                return resp.status, json.loads(out) if "json" in ctype else out
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"{}")

    def events(self, job):
        with urllib.request.urlopen(f"{self.base}/api/events?job={job}&token={self.token}", timeout=900) as r:
            msgs = []
            for line in r:
                if line.startswith(b"data: "):
                    ev = json.loads(line[6:])
                    if ev["type"] == "progress":
                        msgs.append(ev["msg"])
                    else:
                        return msgs, ev
        raise AssertionError("event stream ended without a result")

    def open(self, path, **kw):
        code, j = self.req("/api/open", {"path": path, **kw})
        assert code == 200, j
        return j["id"]


class Api(unittest.TestCase):
    """The HTTP API, without the model."""

    @classmethod
    def setUpClass(cls):
        cls.s = Server()
        cls.rid = cls.s.open(REPO)

    @classmethod
    def tearDownClass(cls):
        cls.s.stop()

    def test_page_and_token(self):
        code, html = self.s.req("/", token=False)
        self.assertEqual(code, 200)
        self.assertIn(self.s.token.encode(), html)
        self.assertNotIn(b"__CODEGUIDE_TOKEN__", html)

    def test_security_headers_on_every_response(self):
        for path, token in (("/", False), ("/api/repos", True), ("/api/repos", False)):
            req = urllib.request.Request(self.s.base + path, headers={"X-Codeguide-Token": self.s.token} if token else {})
            try:
                r = urllib.request.urlopen(req, timeout=10)
            except urllib.error.HTTPError as e:  # refused responses carry them too
                r = e
            with r:
                h = r.headers
                self.assertEqual((h["X-Content-Type-Options"], h["X-Frame-Options"]), ("nosniff", "DENY"), path)
                if path == "/":
                    self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])

    def test_api_needs_token_and_local_host(self):
        self.assertEqual(self.s.req("/api/status", token=False)[0], 403)
        self.assertEqual(self.s.req("/api/status", headers={"X-Codeguide-Token": "0" * 32})[0], 403)
        self.assertEqual(self.s.req("/api/status", headers={"Host": "attacker.example"})[0], 403)  # DNS rebinding
        self.assertEqual(self.s.req("/", headers={"Host": "attacker.example:8766"}, token=False)[0], 403)
        self.assertEqual(self.s.req(f"/api/status?token={self.s.token}", token=False)[0], 200)

    def test_open_lists_and_reopens_the_same_repository(self):
        code, st = self.s.req("/api/status")
        self.assertEqual(code, 200)
        r = next(x for x in st["repos"] if x["id"] == self.rid)
        self.assertEqual((r["name"], r["files"]), ("lumen-ledger", len(fixtures.FILES)))
        self.assertEqual(self.s.open(REPO + "/"), self.rid)  # same folder → same entry, not a duplicate
        self.assertEqual(sum(x["path"] == REPO for x in self.s.req("/api/status")[1]["repos"]), 1)

    def test_open_errors(self):
        self.assertEqual(self.s.req("/api/open", {"path": "/no/such/folder"})[0], 404)
        self.assertEqual(self.s.req("/api/open", {"path": os.path.join(REPO, "README.md")})[0], 400)
        self.assertEqual(self.s.req("/api/open", {"path": " "})[0], 400)
        empty = tempfile.mkdtemp(dir=DATA)
        code, j = self.s.req("/api/open", {"path": empty})
        self.assertEqual(code, 400)
        self.assertIn("no source files", j["error"])

    def test_overview_comes_from_the_code(self):
        code, o = self.s.req(f"/api/overview?repo={self.rid}")
        self.assertEqual(code, 200)
        self.assertEqual(o["files"], len(fixtures.FILES))
        self.assertEqual({(e["from"], e["to"]) for e in o["edges"]}, fixtures.EXPECTED_EDGES)
        mods = {m["name"]: m for m in o["modules"]}
        self.assertIn("ledger/billing", mods)
        self.assertIn("ledger", mods["ledger/api"]["used_by"])
        self.assertIn("make run", [c["command"] for c in o["commands"]])
        self.assertIn("ledger/server.py", [e["path"] for e in o["entry_points"]])
        self.assertEqual(o["languages"][0][0], "Python")
        self.assertFalse(o["docs"]["exists"])
        self.assertIsNone(o["about"])

    def test_tree_and_file(self):
        tree = self.s.req(f"/api/tree?repo={self.rid}")[1]
        self.assertEqual(sorted(f["path"] for f in tree), sorted(fixtures.FILES))
        code, f = self.s.req(f"/api/file?repo={self.rid}&path=ledger/billing/splits.py")
        self.assertEqual(code, 200)
        with open(os.path.join(REPO, "ledger/billing/splits.py")) as fh:
            self.assertEqual(f["text"], fh.read())
        self.assertIn("split_evenly", [s["name"] for s in f["symbols"]])
        self.assertIn("ledger/billing/rounding.py", f["uses"])
        self.assertIn("tests/test_splits.py", f["used_by"])

    def test_files_outside_the_repository_are_refused(self):
        for p in ("../../../../etc/passwd", "/etc/passwd", "ledger/../../escape.py", ".git/config"):
            self.assertEqual(self.s.req(f"/api/file?repo={self.rid}&path={urllib.request.quote(p)}")[0], 404, p)
        self.assertEqual(self.s.req("/api/editor", {"repo": self.rid, "path": "/etc/passwd"})[0], 404)
        self.assertEqual(self.s.req("/api/file?repo=nope&path=README.md")[0], 404)

    def test_exclude_patterns(self):
        rid = self.s.open(REPO, exclude="web/*, docs/*")
        paths = [f["path"] for f in self.s.req(f"/api/tree?repo={rid}")[1]]
        self.assertFalse([p for p in paths if p.startswith(("web/", "docs/"))])
        self.assertIn("ledger/server.py", paths)
        self.s.open(REPO)  # back to everything (other tests use this entry)
        self.assertEqual(len(self.s.req(f"/api/tree?repo={rid}")[1]), len(fixtures.FILES))

    def test_bad_requests(self):
        self.assertEqual(self.s.req("/api/ask", {"repo": self.rid, "question": "  "})[0], 400)
        self.assertEqual(self.s.req("/api/ask", {"repo": self.rid, "question": "x" * 2001})[0], 400)
        self.assertEqual(self.s.req("/api/explain", {"repo": self.rid, "path": "nope.py"})[0], 404)
        self.assertEqual(self.s.req("/api/explain", {"repo": self.rid, "path": "ledger/billing/splits.py", "symbol": "nope"})[0], 404)
        self.assertEqual(self.s.req("/api/docs", {"repo": self.rid, "max_files": "many"})[0], 400)
        self.assertEqual(self.s.req("/api/docs", {"repo": self.rid, "out": os.path.join(REPO, "README.md")})[0], 400)
        self.assertEqual(self.s.req("/api/reveal", {"repo": self.rid})[0], 404)  # no docs yet
        self.assertEqual(self.s.req("/api/nothing", {"repo": self.rid})[0], 404)
        code, j = self.s.req("/api/cancel", {"job": "nope"})
        self.assertEqual(code, 404)

    def test_folder_completion(self):
        hits = self.s.req(f"/api/complete?path={urllib.request.quote(os.path.join(REPO, 'led'))}")[1]
        self.assertEqual(hits, [os.path.join(REPO, "ledger").replace(os.path.expanduser("~"), "~", 1) + "/"])
        self.assertEqual(self.s.req("/api/complete?path=/no/such/dir/")[1], [])

    def test_repositories_survive_a_restart_and_can_be_removed(self):
        rid = self.s.open(tiny_repo())
        fresh = ui.Store()  # what a restarted server loads from disk
        self.assertEqual(fresh.get(rid).meta["name"], "tiny-notes")
        self.assertEqual(self.s.req("/api/remove", {"repo": rid})[0], 200)
        self.assertNotIn(rid, [r["id"] for r in self.s.req("/api/status")[1]["repos"]])
        self.assertEqual(self.s.req(f"/api/overview?repo={rid}")[0], 404)
        self.assertTrue(os.path.exists(os.path.join(DATA, "repos", "tiny-notes", "notes", "main.py")))  # code untouched

    def test_rescan_sees_new_files(self):
        root = tempfile.mkdtemp(dir=DATA, prefix="grow-")
        with open(os.path.join(root, "a.py"), "w") as f:
            f.write("def a():\n    return 1\n")
        rid = self.s.open(root)
        self.assertEqual(self.s.req(f"/api/overview?repo={rid}")[1]["files"], 1)
        with open(os.path.join(root, "b.py"), "w") as f:
            f.write("from a import a\n\ndef b():\n    return a()\n")
        self.assertEqual(self.s.req("/api/rescan", {"repo": rid})[1]["files"], 2)
        self.assertEqual(self.s.req(f"/api/overview?repo={rid}")[1]["files"], 2)

    def test_jobs_queue_and_cancel(self):
        """One worker: a second job waits; a queued job can be cancelled; a running one stops at its next progress step."""
        w, gate = ui.Handler.app.worker, threading.Event()

        def slow(job):
            gate.wait(10)
            for k in range(50):
                ui.cg.progress(f"step {k}")
                time.sleep(0.05)
            return {"ok": True}
        j1 = w.submit("docs", "x", slow)
        j2 = w.submit("ask", "x", lambda job: {"never": True})
        self.assertIn("waiting for 1 earlier request", j2.events[0]["msg"])
        w.cancel(j2.id)
        gate.set()
        time.sleep(0.3)
        w.cancel(j1.id)
        _, ev1 = self.s.events(j1.id)
        _, ev2 = self.s.events(j2.id)
        self.assertTrue(ev1.get("cancelled") and ev2.get("cancelled"), (ev1, ev2))
        self.assertLess(len([e for e in j1.events if e["type"] == "progress"]), 50)
        ok = w.submit("ask", "x", lambda job: {"fine": True})  # the worker is still alive
        self.assertEqual(self.s.events(ok.id)[1]["result"], {"fine": True})

    def test_errors_from_codeguide_become_error_events(self):
        w = ui.Handler.app.worker
        job = w.submit("ask", "x", lambda job: sys.exit("codeguide: the model did not return a valid answer; try again"))
        _, ev = self.s.events(job.id)
        self.assertEqual(ev, {"type": "error", "error": "the model did not return a valid answer; try again"})


class Demo(unittest.TestCase):
    """Public-demo mode (CODEGUIDE_UI_DEMO=1): fixed repositories, private per-visitor questions, server-side
    features off, the cloud model, rate limits. The model is replaced by a stub, so no network is used."""

    A, B = {"Cookie": "cgv=" + "a" * 32}, {"Cookie": "cgv=" + "b" * 32}

    class FakeSession:
        def __init__(self, repo, model):
            self.repo, self.model, self.history = repo, model, []

        def ask(self, question):
            self.history.append((question, "stub"))
            return {"answer": f"stub answer to {question!r} after {len(self.history) - 1} earlier", "checks": []}

    @classmethod
    def setUpClass(cls):
        cls.saved = {k: getattr(ui, k) for k in ("DEMO", "DEMO_REPOS", "LIMITER")}
        cls.saved_session, cls.saved_docs = ui.cg.Session, ui.App.docs
        cls.docs_calls = []
        ui.cg.Session = cls.FakeSession
        ui.App.docs = lambda self, ws, model, mf, out: cls.docs_calls.append((ws.meta["name"], model, mf))
        os.environ["LLM_CLOUD_KEY"] = "not-a-real-key"
        ui.DEMO, ui.DEMO_REPOS, ui.LIMITER = True, [tiny_repo()], ui.Limiter(3, 4, 100)
        cls.s = Server()
        cls.repo = cls.s.req("/api/status", headers=cls.A)[1]["repos"][0]["id"]

    @classmethod
    def tearDownClass(cls):
        cls.s.stop()
        for k, v in cls.saved.items():
            setattr(ui, k, v)
        ui.cg.Session, ui.App.docs = cls.saved_session, cls.saved_docs
        del os.environ["LLM_CLOUD_KEY"]

    def ask(self, who, q, xff="203.0.113.1"):
        code, j = self.s.req("/api/ask", {"repo": self.repo, "question": q}, headers={**who, "X-Forwarded-For": xff})
        if code != 200:
            return code, j
        r = urllib.request.Request(f"{self.s.base}/api/events?job={j['job']}&token={self.s.token}", headers=who)
        with urllib.request.urlopen(r, timeout=60) as resp:
            for line in resp:
                if line.startswith(b"data: ") and json.loads(line[6:])["type"] in ("done", "error"):
                    return code, json.loads(line[6:])
        raise AssertionError("no result")

    def test_fixed_repositories_with_docs_from_the_cloud_model(self):
        st = self.s.req("/api/status", headers=self.A)[1]
        self.assertTrue(st["demo"])
        self.assertEqual([r["name"] for r in st["repos"]], ["tiny-notes"])
        self.assertIsNone(st["data"])
        self.assertEqual(st["default"], ui.cg.CLOUD_MODEL)
        self.assertEqual(self.docs_calls, [("tiny-notes", ui.cg.CLOUD_MODEL, ui.DEMO_DOCS_FILES)])

    def test_cookie_needed_and_set(self):
        r = urllib.request.urlopen(self.s.base + "/", timeout=10)
        self.assertRegex(r.headers["Set-Cookie"], r"^cgv=[0-9a-f]{32};.*HttpOnly; Secure; SameSite=Strict")
        self.assertEqual(self.s.req("/api/status")[0], 403)

    def test_server_side_features_are_off(self):
        for path, body in (("open", {"path": ROOT}), ("remove", {"repo": self.repo}), ("rescan", {"repo": self.repo}),
                           ("docs", {"repo": self.repo}), ("editor", {"repo": self.repo}), ("reveal", {"repo": self.repo})):
            self.assertEqual(self.s.req("/api/" + path, body, headers=self.A)[0], 403, path)
        for path in ("suggest", "complete?path=/"):
            self.assertEqual(self.s.req("/api/" + path, headers=self.A)[0], 403, path)

    def test_questions_are_private_and_answered_by_the_cloud_model(self):
        c, d = {"Cookie": "cgv=" + "c" * 32}, {"Cookie": "cgv=" + "d" * 32}
        code, ev = self.ask(c, "where are notes saved?", xff="203.0.113.21")
        self.assertEqual(ev["type"], "done", ev)
        turn = ev["result"]["turn"]
        self.assertEqual((turn["model"], turn["backend"]), (ui.cg.CLOUD_MODEL, "cloud"))
        _, ev = self.ask(c, "and how many are kept?", xff="203.0.113.21")
        self.assertIn("after 1 earlier", ev["result"]["turn"]["result"]["answer"])  # follow-ups keep the context
        self.assertEqual(len(self.s.req(f"/api/turns?repo={self.repo}", headers=c)[1]["turns"]), 2)
        self.assertEqual(self.s.req(f"/api/turns?repo={self.repo}", headers=d)[1]["turns"], [])
        self.assertEqual(ui.Handler.app.store.get(self.repo).meta["turns"], [])  # nothing written to disk
        self.s.req("/api/clear", {"repo": self.repo}, headers=d)  # another visitor's clear doesn't touch c's questions
        self.assertEqual(len(self.s.req(f"/api/turns?repo={self.repo}", headers=c)[1]["turns"]), 2)
        ui.Handler.app.visits[(c["Cookie"][4:], self.repo)]["used"] -= 7200
        ui.Handler.app.expire_visits(3600)
        self.assertEqual(self.s.req(f"/api/turns?repo={self.repo}", headers=c)[1]["turns"], [])

    def test_jobs_of_other_visitors_are_hidden(self):
        e = {"Cookie": "cgv=" + "e" * 32}
        code, j = self.s.req("/api/ask", {"repo": self.repo, "question": "q"}, headers={**e, "X-Forwarded-For": "203.0.113.31"})
        self.assertEqual(code, 200)
        self.assertEqual(self.s.req("/api/cancel", {"job": j["job"]}, headers=self.B)[0], 404)
        r = urllib.request.Request(f"{self.s.base}/api/events?job={j['job']}&token={self.s.token}", headers=self.B)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(r, timeout=30)
        cm.exception.close()
        self.assertEqual(cm.exception.code, 404)

    def test_rate_limit_by_address(self):
        f = {"Cookie": "cgv=" + "f" * 32}
        codes = [self.ask(f, "q", xff="203.0.113.41")[0] for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])
        g = {"Cookie": "cgv=" + "0" * 32}  # a new cookie from the same address: still limited
        self.assertEqual(self.ask(g, "q", xff="198.51.100.9, 203.0.113.41")[0], 429)
        self.assertEqual(self.ask(g, "q", xff="203.0.113.42")[0], 200)


@unittest.skipUnless(llm_up(), "llama-server not running (llm start)")
class WithModel(unittest.TestCase):
    """Questions, explanations and docs through the API, against the real model."""

    @classmethod
    def setUpClass(cls):
        cls.s = Server()
        cls.rid = cls.s.open(REPO)

    @classmethod
    def tearDownClass(cls):
        cls.s.stop()

    def test_question_with_verified_citation_and_follow_up(self):
        msgs, ev = self.s.events(self.s.req("/api/ask", {"repo": self.rid, "question": "Which port does the API server listen on by default?"})[1]["job"])
        self.assertEqual(ev["type"], "done", ev)
        t = ev["result"]["turn"]
        self.assertTrue(any(m.startswith("reading") for m in msgs), msgs)
        self.assertIn("8423", t["result"]["answer"])
        self.assertTrue(t["result"]["verified"])
        c = next(c for c in t["result"]["checks"] if c["status"] == "ok")
        self.assertTrue(c["snippet"] and c["snippet"]["from"] <= c["start_line"])  # the excerpt shown in the page
        self.assertTrue(any("8423" in line for line in c["snippet"]["lines"]))
        _, ev2 = self.s.events(self.s.req("/api/ask", {"repo": self.rid, "question": "Which function takes it as a default argument?"})[1]["job"])
        self.assertIn("main", ev2["result"]["turn"]["result"]["answer"])  # follow-up: "it" is the port
        # a false premise (no environment variable sets the port): said so, nothing invented
        _, ev3 = self.s.events(self.s.req("/api/ask", {"repo": self.rid, "question": "And which environment variable changes it?"})[1]["job"])
        r3 = ev3["result"]["turn"]["result"]
        self.assertTrue(not r3["found"] or re.search(r"\b(not|no)\b", r3["answer"].lower()), r3["answer"])
        self.assertNotIn("LEDGER_DB_PATH", r3["answer"].split("not")[0])
        turns = self.s.req(f"/api/turns?repo={self.rid}")[1]["turns"]
        self.assertEqual([t["question"] for t in turns][-3:], ["Which port does the API server listen on by default?",
                         "Which function takes it as a default argument?", "And which environment variable changes it?"])

    def test_explain_a_function(self):
        _, ev = self.s.events(self.s.req("/api/explain", {"repo": self.rid, "path": "ledger/billing/splits.py",
                                                          "symbol": "split_evenly"})[1]["job"])
        self.assertEqual(ev["type"], "done", ev)
        r = ev["result"]["explain"]["result"]
        self.assertEqual(r["symbol"], "split_evenly")
        self.assertTrue(r["steps"] and all(s["status"] == "ok" for s in r["steps"]), r["steps"])
        f = self.s.req(f"/api/file?repo={self.rid}&path=ledger/billing/splits.py")[1]
        self.assertEqual(f["explains"][-1]["result"]["symbol"], "split_evenly")  # kept for the next visit

    def test_docs_for_a_small_repository(self):
        rid = self.s.open(tiny_repo())
        msgs, ev = self.s.events(self.s.req("/api/docs", {"repo": rid})[1]["job"])
        self.assertEqual(ev["type"], "done", ev)
        self.assertTrue(any("module guides" in m for m in msgs) and any("architecture overview" in m for m in msgs), msgs)
        d = self.s.req(f"/api/docs?repo={rid}")[1]
        self.assertEqual([p["name"] for p in d["pages"]], ui.DOC_ORDER)
        self.assertTrue(d["out"].startswith(ui.DATA))  # not inside the repository
        o = self.s.req(f"/api/overview?repo={rid}")[1]
        self.assertTrue(o["about"]["one_liner"])
        self.assertEqual(o["summarised"], o["summarisable"])
        self.assertEqual(o["summarisable"], o["files"] - 1)  # notes/__init__.py is empty
        tree = {f["path"]: f for f in self.s.req(f"/api/tree?repo={rid}")[1]}
        self.assertTrue(tree["notes/store.py"]["summary"])


# ── a tiny DevTools-protocol client ──────────────────────────────────────────
class CDP:
    def __init__(self, ws_url):
        host, rest = ws_url[len("ws://"):].split("/", 1)
        h, p = host.split(":")
        self.sock = socket.create_connection((h, int(p)), timeout=120)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{rest} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            resp += self.sock.recv(4096)
        assert b" 101 " in resp.split(b"\r\n")[0], resp
        self.buf, self.next_id, self.events = resp.split(b"\r\n\r\n", 1)[1], 0, []

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise ConnectionError("devtools closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _recv(self):
        data = b""
        while True:
            b1, b2 = self._recv_exact(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._recv_exact(8))[0]
            data += self._recv_exact(n)
            if b1 & 0x80:
                return json.loads(data)

    def send(self, method, **params):
        self.next_id += 1
        payload = json.dumps({"id": self.next_id, "method": method, "params": params}).encode()
        n = len(payload)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
                                if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))
        while True:
            msg = self._recv()
            if msg.get("id") == self.next_id:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            self.events.append(msg)

    def js(self, expr):
        if ";" in expr and not expr.lstrip().startswith("("):
            expr = "(() => { " + expr + " })()"
        r = self.send("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", r["exceptionDetails"]))
        return r["result"].get("value")

    def wait(self, expr, timeout=60, what=""):
        end = time.time() + timeout
        while time.time() < end:
            v = self.js(expr)
            if v:
                return v
            time.sleep(0.25)
        raise AssertionError(f"timed out waiting for {what or expr}")

    def errors(self):
        return [e["params"] for e in self.events if e.get("method") == "Runtime.exceptionThrown"] + \
               [e["params"] for e in self.events if e.get("method") == "Runtime.consoleAPICalled"
                and e["params"].get("type") == "error"]

    def shot(self, name):
        d = os.environ.get("SHOTS")
        if d:
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, name + ".png"), "wb") as f:
                f.write(base64.b64decode(self.send("Page.captureScreenshot", format="png")["data"]))


@unittest.skipUnless(BROWSER, "no Chromium-family browser found")
class Browser(unittest.TestCase):
    """The real page in a real (headless) browser."""

    @classmethod
    def setUpClass(cls):
        cls.s = Server()
        cls.tmp = tempfile.mkdtemp(dir=DATA)
        profile = os.path.join(cls.tmp, "profile")
        cls.proc = subprocess.Popen([BROWSER, "--headless=new", "--disable-gpu", "--no-first-run",
                                     "--no-default-browser-check", "--disable-extensions", f"--user-data-dir={profile}",
                                     "--remote-debugging-port=0", "--window-size=1440,900", "about:blank"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = os.path.join(profile, "DevToolsActivePort")

        def read_port():
            try:
                with open(port_file) as f:
                    return f.read().split()[0]
            except (OSError, IndexError):
                return None
        for _ in range(100):
            if read_port():
                break
            time.sleep(0.1)
        port = read_port()
        for _ in range(50):
            try:
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2))
                break
            except OSError:
                time.sleep(0.1)
        page = next(t for t in targets if t["type"] == "page")
        cls.b = CDP(page["webSocketDebuggerUrl"])
        for domain in ("Page", "Runtime", "DOM"):
            cls.b.send(f"{domain}.enable")

    @classmethod
    def tearDownClass(cls):
        cls.b.sock.close()
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.s.stop()

    def load(self, hash_=""):
        self.b.send("Page.navigate", url=self.s.base + "/" + hash_)
        self.b.wait("document.readyState === 'complete' && !!document.querySelector('#repo-list') && "
                    "document.querySelector('#server-pill').innerText !== 'checking…'", what="page load")

    def click(self, selector):
        self.b.js(f"document.querySelector({json.dumps(selector)}).click()")

    def test_1_welcome_then_open_through_the_dialog(self):
        self.load()
        self.b.wait("!document.querySelector('#welcome').classList.contains('hidden')", 10, "the welcome page")
        self.assertIn("Understand a codebase", self.b.js("document.body.innerText"))
        self.b.shot("1-welcome")
        self.click("#welcome-open")
        self.b.wait("document.querySelector('#open-dialog').open", 5, "the open dialog")
        parent = os.path.dirname(REPO)
        self.b.js(f"const i = document.querySelector('#open-path'); i.value = {json.dumps(parent + '/lu')};"
                  "i.dispatchEvent(new Event('input'))")
        self.b.wait("document.querySelectorAll('#complete button').length === 1", 10, "folder completion")
        self.click("#complete button")
        self.assertEqual(self.b.js("document.querySelector('#open-path').value"),
                         REPO.replace(os.path.expanduser("~"), "~", 1) + "/")
        self.b.js("document.querySelector('#open-form').requestSubmit()")
        self.b.wait("document.querySelector('#graph-slot svg.graph') !== null", 30, "the overview with its diagram")
        self.assertEqual(self.b.js("document.querySelector('#repo-name').textContent"), "lumen-ledger")
        self.assertEqual(self.b.js("document.querySelectorAll('#graph-slot .node').length"),
                         self.b.js("document.querySelectorAll('table.mods tbody tr').length"))
        self.assertEqual(self.b.js("document.querySelectorAll('#graph-slot .edge').length"), len(fixtures.EXPECTED_EDGES))
        self.assertIn("make run", self.b.js("document.querySelector('#tab-overview').innerText"))
        self.assertTrue(self.b.js("document.querySelector('.repo-item.active') !== null"))
        self.b.shot("2-overview")
        self.assertEqual(self.b.errors(), [])

    def test_2_module_click_opens_its_files(self):
        self.b.js("document.querySelector('#graph-slot .node[data-n=\"ledger/billing\"]').dispatchEvent(new MouseEvent('click', {bubbles: true}))")
        self.b.wait("!document.querySelector('#tab-files').classList.contains('hidden') && "
                    "document.querySelector('#code pre.src') !== null", 15, "the files tab with code")
        self.assertTrue(self.b.js("document.querySelector('#crumbs').innerText.startsWith('ledger/billing/')"))
        self.assertIn("tab=files", self.b.js("location.hash"))

    def test_3_browse_filter_and_jump_to_a_definition(self):
        self.b.js("const f = document.querySelector('#filter'); f.value = 'splits'; f.dispatchEvent(new Event('input'))")
        self.b.wait("document.querySelectorAll('#tree .tn').length === 2", 5, "filtered tree")  # the module and its test
        self.b.js("[...document.querySelectorAll('#tree .tn')].find(b => b.dataset.path === 'ledger/billing/splits.py').click()")
        self.b.wait("document.querySelector('#crumbs').innerText.endsWith('splits.py') && "
                    "[...document.querySelectorAll('.syms li')].some(l => l.dataset.name === 'split_evenly')", 10, "splits.py")
        self.assertGreater(self.b.js("document.querySelectorAll('#code .tk').length"), 3)  # highlighted
        self.b.js("[...document.querySelectorAll('.syms li')].find(l => l.dataset.name === 'split_evenly').click()")
        line = self.b.js("+[...document.querySelectorAll('.syms li')].find(l => l.dataset.name === 'split_evenly').dataset.start")
        self.b.wait(f"document.querySelector('#code .l.hl')?.dataset.n === '{line}'", 5, "the highlighted definition")
        self.assertIn("def split_evenly", self.b.js("document.querySelector('#code .l.hl').textContent"))
        self.assertIn("ledger/billing/rounding.py", self.b.js("document.querySelector('#insp').innerText"))  # uses
        self.b.js("const f = document.querySelector('#filter'); f.value = ''; f.dispatchEvent(new Event('input'))")
        # file names in answers become links, but only real ones: path, **path:line**, `path`, a unique bare name
        html = self.b.js("inline('See ledger/server.py:7, **ledger/sync/worker.py:7-8**, `splits.py`, nope/x.py and `__init__.py`.', {})")
        for want in ('data-file="ledger/server.py" data-line="7"', 'data-file="ledger/sync/worker.py" data-line="7" data-end="8"',
                     'data-file="ledger/billing/splits.py"'):
            self.assertIn(want, html)
        self.assertEqual(html.count("data-file="), 3, html)  # not the invented path, not the ambiguous __init__.py
        self.b.shot("3-files")
        self.assertEqual(self.b.errors(), [])

    @unittest.skipUnless(llm_up(), "llama-server not running (llm start)")
    def test_4_explain_a_function(self):
        self.b.js("[...document.querySelectorAll('.syms li')].find(l => l.dataset.name === 'split_evenly').querySelector('.ex').click()")
        self.b.wait("document.querySelector('#ex-sec .working') !== null", 10, "the working line")
        self.b.wait("document.querySelectorAll('#ex-sec .steps li').length > 0", 300, "the explanation")
        self.assertIn("split_evenly", self.b.js("document.querySelector('#ex-sec').innerText"))
        self.b.js("[...document.querySelectorAll('#ex-sec .steps li')].at(-1).click()")
        self.b.wait("document.querySelector('#code .l.hl') !== null", 5, "the step's lines")
        self.b.shot("4-explain")
        self.assertEqual(self.b.errors(), [])

    @unittest.skipUnless(llm_up(), "llama-server not running (llm start)")
    def test_5_ask_and_follow_a_citation(self):
        self.click('#tabs [data-tab="ask"]')
        self.b.wait("document.querySelector('.ask-sugg button') !== null", 5, "question suggestions")
        self.b.shot("5-ask-empty")
        self.b.js("const q = document.querySelector('#q'); q.value = 'How many times does the sync worker retry before giving up?';"
                  "document.querySelector('#ask-form').requestSubmit()")
        self.b.wait("document.querySelector('.turn [data-status]') !== null", 10, "the progress line")
        self.b.wait("document.querySelector('.turn .verdict.ok') !== null", 300, "a verified answer")
        self.assertIn("7", self.b.js("document.querySelector('.turn .answer').innerText"))
        self.assertGreaterEqual(self.b.js("document.querySelectorAll('.turn .cite pre .l.hl').length"), 1)  # the excerpt
        self.b.shot("6-answer")
        self.b.js("document.querySelector('.turn .cite').click()")
        self.b.wait("!document.querySelector('#tab-files').classList.contains('hidden') && "
                    "document.querySelector('#crumbs').innerText.endsWith('worker.py') && "
                    "document.querySelector('#code .l.hl') !== null", 15, "the cited line in the file")
        self.assertIn("MAX_SYNC_RETRIES", self.b.js("[...document.querySelectorAll('#code .l.hl')].map(l => l.textContent).join(' ')"))
        self.b.js("history.back()")  # back to the answer
        self.b.wait("!document.querySelector('#tab-ask').classList.contains('hidden')", 5, "back to Ask")
        self.assertEqual(self.b.errors(), [])

    def test_6_reload_keeps_repository_and_history(self):
        n = self.b.js("document.querySelectorAll('.turn').length")
        self.load(f"#repo={self.b.js('S.repo')}&tab=ask")
        self.b.wait("!document.querySelector('#tab-ask').classList.contains('hidden') && S.ov !== null", 15, "the Ask tab after reload")
        self.assertEqual(self.b.js("document.querySelectorAll('.turn').length"), n)

    @unittest.skipUnless(llm_up(), "llama-server not running (llm start)")
    def test_7_generate_and_read_docs(self):
        rid = self.s.open(tiny_repo())
        self.load(f"#repo={rid}&tab=docs")
        self.b.wait("document.querySelector('#gen-form') !== null", 15, "the generate form")
        self.b.shot("7-docs-empty")
        self.b.js("document.querySelector('#gen-form').requestSubmit()")
        self.b.wait("document.querySelector('.progress') !== null", 10, "the progress bar")
        time.sleep(4)
        self.b.shot("8-docs-progress")
        self.b.wait("document.querySelector('article.doc') !== null", 400, "the generated docs")
        self.assertIn("tiny-notes", self.b.js("document.querySelector('article.doc h1').innerText"))
        self.b.js("[...document.querySelectorAll('.docnav .pg')].find(b => b.dataset.doc === 'ARCHITECTURE.md').click()")
        self.b.wait("document.querySelector('article.doc .md-graph svg.graph') !== null", 5, "the diagram in the docs")
        self.assertFalse(self.b.js("document.querySelector('article.doc').innerText.includes('flowchart')"))
        self.b.shot("9-docs")
        self.b.js("document.querySelector('article.doc [data-file]').click()")  # file links open the code
        self.b.wait("!document.querySelector('#tab-files').classList.contains('hidden') && document.querySelector('#code pre.src') !== null", 10, "the linked file")
        self.click('#tabs [data-tab="overview"]')
        self.b.wait("document.querySelector('.about .one') !== null", 5, "the written overview")
        self.assertEqual(self.b.errors(), [])

    def test_8_errors_are_shown_not_thrown(self):
        self.click("#open-btn")
        self.b.wait("document.querySelector('#open-dialog').open", 5, "the dialog")
        self.b.js("document.querySelector('#open-path').value = '/no/such/folder'; document.querySelector('#open-form').requestSubmit()")
        self.b.wait("!document.querySelector('#open-err').classList.contains('hidden')", 10, "the error line")
        self.assertIn("not found", self.b.js("document.querySelector('#open-err').innerText"))
        self.click("#dlg-close")
        self.assertEqual(self.b.errors(), [])

    def test_9_dark_theme_and_phone_layout(self):
        self.load(f"#repo={self.s.open(REPO)}")
        self.b.wait("document.querySelector('#graph-slot svg.graph') !== null", 15)
        self.b.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}])
        self.assertEqual(self.b.js("getComputedStyle(document.body).backgroundColor"), "rgb(14, 15, 17)")
        self.b.shot("10-dark")
        self.b.js("[...document.querySelectorAll('#tabs button')].find(b => b.dataset.tab === 'files').click()")
        self.b.wait("document.querySelector('#code pre.src') !== null", 10)
        self.b.shot("11-dark-files")
        self.b.send("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
        for tab in ("overview", "files", "ask", "docs"):
            self.b.js(f"document.querySelector('#tabs [data-tab=\"{tab}\"]').click()")
            time.sleep(0.4)
            self.assertTrue(self.b.js("document.documentElement.scrollWidth <= window.innerWidth + 1"), tab)  # no sideways scroll
        self.b.js("document.querySelector('#tabs [data-tab=\"overview\"]').click()")
        self.assertTrue(self.b.js("getComputedStyle(document.querySelector('#menu-btn')).display !== 'none'"))
        self.b.shot("12-phone")
        self.b.send("Emulation.clearDeviceMetricsOverride")
        self.b.send("Emulation.setEmulatedMedia", features=[])
        self.assertEqual(self.b.errors(), [])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(DATA, ignore_errors=True)
