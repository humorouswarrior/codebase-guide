"""A fictional repository for testing codeguide: "lumen-ledger", a shared household-accounts app.

Python backend (5 sub-packages), a JavaScript frontend, a shell script, a Makefile, docs and tests. Every fact in
it is invented (port 8423, MAX_SYNC_RETRIES = 7, the X-Lumen-Session header…), so a right answer proves the model
read the code rather than guessing from general knowledge. build_repo(dir) writes it and returns its path.
"""
import os, subprocess, textwrap

FILES = {
    "README.md": """
        # Lumen Ledger

        Lumen Ledger keeps shared household accounts: who paid what, and who owes whom.

        ```bash
        make run      # start the API server
        make test     # run the tests
        ```

        The web frontend lives in `web/` (`npm run dev` inside it).
        """,
    "Makefile": """
        .PHONY: run test lint

        run:
        \tpython -m ledger.server

        test:
        \tpython -m pytest -q tests

        lint:
        \truff check ledger
        """,
    "pyproject.toml": """
        [project]
        name = "lumen-ledger"
        version = "3.4.1"
        requires-python = ">=3.11"

        [project.scripts]
        lumen = "ledger.cli:main"
        """,
    "ledger/__init__.py": """
        \"\"\"Lumen Ledger: shared household accounts.\"\"\"
        VERSION = "3.4.1"
        """,
    "ledger/config.py": """
        \"\"\"Settings, read once at start-up from environment variables.\"\"\"
        import os

        DB_PATH = os.path.expanduser(os.environ.get("LEDGER_DB_PATH", "~/.lumen/ledger.db"))
        SYNC_INTERVAL_S = 90
        DEFAULT_CURRENCY = "NOK"


        def load_settings():
            \"\"\"Return the settings as a dict (for the /v2/settings endpoint and the CLI).\"\"\"
            return {"db_path": DB_PATH, "sync_interval_s": SYNC_INTERVAL_S, "currency": DEFAULT_CURRENCY}
        """,
    "ledger/server.py": """
        \"\"\"The HTTP API server.\"\"\"
        from http.server import ThreadingHTTPServer

        from ledger.api.routes import build_router
        from ledger.storage.db import connect

        DEFAULT_PORT = 8423


        def main(port=DEFAULT_PORT):
            db = connect()
            handler = build_router(db)
            print(f"Lumen Ledger API on http://127.0.0.1:{port}")
            ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()


        if __name__ == "__main__":
            main()
        """,
    "ledger/cli.py": """
        \"\"\"The `lumen` command: add entries, show balances, export to CSV.\"\"\"
        import argparse, csv, sys

        from ledger.billing.splits import split_evenly
        from ledger.storage.db import connect
        from ledger.storage.entries import insert_entry, list_entries_since


        def main(argv=None):
            p = argparse.ArgumentParser(prog="lumen")
            sub = p.add_subparsers(dest="cmd", required=True)
            add = sub.add_parser("add")
            add.add_argument("amount")
            add.add_argument("members", nargs="+")
            sub.add_parser("balance")
            sub.add_parser("export")
            a = p.parse_args(argv)
            db = connect()
            if a.cmd == "add":
                for member, share in split_evenly(a.amount, a.members).items():
                    insert_entry(db, member, share)
            elif a.cmd == "export":
                w = csv.writer(sys.stdout)
                for row in list_entries_since(db, 0):
                    w.writerow(row)
        """,
    "ledger/api/__init__.py": "",
    "ledger/api/routes.py": """
        \"\"\"URL routing for the API. Every route except /v2/health needs a session.\"\"\"
        from http.server import BaseHTTPRequestHandler

        from ledger.api.schemas import EntryIn
        from ledger.auth.sessions import require_session
        from ledger.billing.splits import split_evenly
        from ledger.storage.entries import insert_entry, list_entries_since


        def build_router(db):
            routes = {
                ("GET", "/v2/health"): health,
                ("GET", "/v2/entries"): require_session(list_entries),
                ("POST", "/v2/entries"): require_session(add_entry),
                ("POST", "/v2/settle"): require_session(settle_up),
            }

            class Handler(BaseHTTPRequestHandler):
                def do_GET(self):
                    routes[("GET", self.path)](self, db)

                def do_POST(self):
                    routes[("POST", self.path)](self, db)
            return Handler


        def health(req, db):
            req.send_response(200)


        def list_entries(req, db):
            \"\"\"All entries of the last 90 days, newest first.\"\"\"
            return list_entries_since(db, days=90)


        def add_entry(req, db):
            entry = EntryIn.parse(req.rfile.read())
            insert_entry(db, entry.member, entry.amount)


        def settle_up(req, db):
            \"\"\"Compute who pays whom so that every balance becomes zero.\"\"\"
            balances = {}
            for member, amount in list_entries_since(db, days=3650):
                balances[member] = balances.get(member, 0) + amount
            return split_evenly(sum(balances.values()), sorted(balances))
        """,
    "ledger/api/schemas.py": """
        \"\"\"Validation of incoming JSON.\"\"\"
        import json
        from dataclasses import dataclass
        from decimal import Decimal

        MAX_ENTRY_AMOUNT = Decimal("250000")


        @dataclass
        class EntryIn:
            member: str
            amount: Decimal

            @classmethod
            def parse(cls, raw):
                data = json.loads(raw)
                amount = Decimal(str(data["amount"]))
                if amount <= 0 or amount > MAX_ENTRY_AMOUNT:
                    raise ValueError("amount must be between 0 and 250000")
                return cls(member=data["member"].strip(), amount=amount)
        """,
    "ledger/auth/__init__.py": "",
    "ledger/auth/passwords.py": """
        \"\"\"Password storage. Secrets are never stored, only salted scrypt hashes.\"\"\"
        import hashlib, hmac, os


        def hash_secret(secret, salt=None):
            salt = salt or os.urandom(16)
            digest = hashlib.scrypt(secret.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32)
            return salt + digest


        def verify_secret(secret, stored):
            salt, digest = stored[:16], stored[16:]
            return hmac.compare_digest(hash_secret(secret, salt)[16:], digest)
        """,
    "ledger/auth/sessions.py": """
        \"\"\"Session tokens: issued at login, checked on every request.\"\"\"
        import secrets
        from datetime import datetime, timedelta

        SESSION_TTL = timedelta(hours=12)
        SESSION_HEADER = "X-Lumen-Session"
        _sessions = {}


        def create_session(member):
            token = secrets.token_urlsafe(24)
            _sessions[token] = (member, datetime.now() + SESSION_TTL)
            return token


        def require_session(handler):
            \"\"\"Wrap a route so it answers 401 unless the request carries a valid session token.\"\"\"
            def wrapped(req, db):
                token = req.headers.get(SESSION_HEADER, "")
                member, expires = _sessions.get(token, (None, datetime.min))
                if not member or expires < datetime.now():
                    req.send_response(401)
                    return None
                return handler(req, db)
            return wrapped
        """,
    "ledger/billing/__init__.py": "",
    "ledger/billing/rounding.py": """
        \"\"\"Money rounding. Banker's rounding, so splitting many bills does not drift upwards.\"\"\"
        from decimal import ROUND_HALF_EVEN, Decimal


        def round_half_even(amount):
            return Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        """,
    "ledger/billing/splits.py": """
        \"\"\"Splitting a bill between household members.\"\"\"
        from decimal import Decimal

        from ledger.billing.rounding import round_half_even


        def split_evenly(total, members):
            \"\"\"Equal shares. The leftover cent goes to the member whose name sorts first.\"\"\"
            total = round_half_even(total)
            members = sorted(members)
            share = round_half_even(total / len(members))
            shares = {m: share for m in members}
            shares[members[0]] += total - share * len(members)
            return shares
        """,
    "ledger/storage/__init__.py": "",
    "ledger/storage/db.py": """
        \"\"\"The SQLite database.\"\"\"
        import os, sqlite3

        from ledger.config import DB_PATH


        def connect(path=DB_PATH):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            con = sqlite3.connect(path, check_same_thread=False)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE IF NOT EXISTS entries (member TEXT, amount TEXT, at REAL, synced INTEGER DEFAULT 0)")
            return con
        """,
    "ledger/storage/entries.py": """
        \"\"\"Reading and writing ledger entries.\"\"\"
        import time


        def insert_entry(db, member, amount):
            db.execute("INSERT INTO entries (member, amount, at) VALUES (?, ?, ?)", (member, str(amount), time.time()))
            db.commit()


        def list_entries_since(db, days):
            since = time.time() - days * 86400
            return db.execute("SELECT member, amount FROM entries WHERE at >= ? ORDER BY at DESC", (since,)).fetchall()


        def unsynced(db):
            return db.execute("SELECT rowid, member, amount FROM entries WHERE synced = 0").fetchall()
        """,
    "ledger/sync/__init__.py": "",
    "ledger/sync/worker.py": """
        \"\"\"Background sync: pushes new entries to the household's other devices.\"\"\"
        import json, time, urllib.request

        from ledger.config import SYNC_INTERVAL_S
        from ledger.storage.entries import unsynced

        MAX_SYNC_RETRIES = 7
        BACKOFF_SECONDS = 45
        PUSH_URL = "https://sync.lumen.example/v1/push"


        def push(rows):
            req = urllib.request.Request(PUSH_URL, json.dumps(rows).encode(), {"Content-Type": "application/json"})
            for attempt in range(MAX_SYNC_RETRIES):
                try:
                    return urllib.request.urlopen(req, timeout=10).status
                except OSError:
                    time.sleep(BACKOFF_SECONDS)
            raise RuntimeError("sync failed")


        def run_sync_loop(db):
            while True:
                rows = unsynced(db)
                if rows:
                    push(rows)
                time.sleep(SYNC_INTERVAL_S)
        """,
    "web/package.json": """
        {
          "name": "lumen-web",
          "private": true,
          "scripts": {"dev": "vite", "build": "vite build"},
          "devDependencies": {"vite": "^5.0.0"}
        }
        """,
    "web/src/api.js": """
        // Talks to the Lumen Ledger API.
        const SESSION_KEY = "lumen.session";

        export async function fetchEntries() {
          const res = await fetch("/v2/entries", {
            headers: { "X-Lumen-Session": localStorage.getItem(SESSION_KEY) || "" },
          });
          if (res.status === 401) throw new Error("not logged in");
          return res.json();
        }
        """,
    "web/src/format.js": """
        // Display helpers.
        export function formatCurrency(amount) {
          return new Intl.NumberFormat("nb-NO", { style: "currency", currency: "NOK" }).format(amount);
        }
        """,
    "web/src/app.js": """
        import { fetchEntries } from "./api.js";
        import { formatCurrency } from "./format.js";

        export async function renderEntries(table) {
          const entries = await fetchEntries();
          for (const [member, amount] of entries) {
            const row = table.insertRow();
            row.insertCell().textContent = member;
            row.insertCell().textContent = formatCurrency(amount);
          }
        }
        """,
    "scripts/backup.sh": """
        #!/usr/bin/env bash
        # Copies the ledger database to the vault disk. Runs nightly at 02:30 from cron.
        set -euo pipefail
        rsync -a ~/.lumen/ "/mnt/vault/lumen-$(date +%F)/"
        """,
    "tests/test_rounding.py": """
        from decimal import Decimal

        from ledger.billing.rounding import round_half_even


        def test_half_even():
            assert round_half_even("0.125") == Decimal("0.12")
            assert round_half_even("0.135") == Decimal("0.14")
        """,
    "tests/test_splits.py": """
        from decimal import Decimal

        from ledger.billing.splits import split_evenly


        def test_leftover_cent_goes_to_first_name():
            shares = split_evenly("10.00", ["Ola", "Kari", "Nils"])
            assert shares["Kari"] == Decimal("3.34")
        """,
    "docs/DECISIONS.md": """
        # Design decisions

        ## SQLite in WAL mode

        We chose SQLite's write-ahead log (WAL) mode so the sync worker can read entries while the API writes new ones,
        without "database is locked" errors.

        ## No ORM

        The schema is one table; plain SQL in `ledger/storage/entries.py` is easier to read than an ORM layer.
        """,
}

# module dependencies the diagram must show (from the imports above)
EXPECTED_EDGES = {("ledger", "ledger/api"), ("ledger", "ledger/storage"), ("ledger", "ledger/billing"),
                  ("ledger/api", "ledger/auth"), ("ledger/api", "ledger/billing"), ("ledger/api", "ledger/storage"),
                  ("ledger/storage", "ledger"), ("ledger/sync", "ledger"), ("ledger/sync", "ledger/storage"),
                  ("tests", "ledger/billing")}


def build_repo(directory, git=True):
    root = os.path.join(directory, "lumen-ledger")
    for rel, text in FILES.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(textwrap.dedent(text).lstrip("\n"))
    os.chmod(os.path.join(root, "scripts/backup.sh"), 0o755)
    if git:
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q", root], check=True)
        with open(os.path.join(root, ".gitignore"), "w") as f:
            f.write("node_modules/\n*.db\n")
        subprocess.run(["git", "-C", root, "add", "-A"], check=True)
        subprocess.run(["git", "-C", root, "commit", "-qm", "initial"], check=True, env=env)
    return root
