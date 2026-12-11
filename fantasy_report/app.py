"""A local control page: run every task with a button and browse what they made.

Start it with `python -m fantasy_report app` (or double-click start.bat on
Windows). It serves http://127.0.0.1:8765 to this computer only and opens it
in your browser. Each button runs the same command you could type yourself,
in a separate process, and the page shows its output as it runs.

Uses only the standard library. Nothing here writes to the ESPN league.
"""
from __future__ import annotations

import json
import mimetypes
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fantasy_report.config import Config, ConfigError, keyring_available
from fantasy_report.espn import EspnClient, EspnError
from fantasy_report.setup import run_setup
from fantasy_report.text import RESULT_MARKER

PROJECT_DIR = Path(__file__).resolve().parent.parent
PAGE = Path(__file__).resolve().parent / "web" / "index.html"
# The page's other files, the only ones served from the web folder.
STATIC = {"style.css": "text/css; charset=utf-8", "app.js": "text/javascript; charset=utf-8"}
LEAGUE_CACHE_SECONDS = 300


@dataclass
class Job:
    id: int
    task: str
    command: list[str]
    started: float = field(default_factory=time.time)
    finished: float | None = None
    status: str = "running"   # running, done, failed, stopped
    log: list[str] = field(default_factory=list)
    output: str | None = None  # output folder or file name, when the task reports one
    process: subprocess.Popen | None = None

    def as_json(self, since: int = 0) -> dict:
        """The job's state, with log lines from line `since` on (the page asks only for new ones)."""
        lines = list(self.log)  # a snapshot: the reader thread may be appending
        return {"id": self.id, "task": self.task, "status": self.status, "log": "".join(lines[since:]),
                "log_from": min(since, len(lines)), "log_lines": len(lines),
                "started": self.started, "finished": self.finished, "output": self.output}


SETUP_NEEDED = "Finish setup first: the page needs your league before it can run anything."


class App:
    """State shared by all requests: the config, the one running job, and a cached league read.

    Without a config (no league.toml or no league_id in it) the app is in setup mode: the page shows
    the setup form, and setup() is the only thing that works until it succeeds."""

    def __init__(self, config: Config | None, config_path: Path | None = None):
        self.config = config
        self.config_path = config_path or PROJECT_DIR / "league.toml"
        self.lock = threading.Lock()
        self.job: Job | None = None
        self.next_id = 1
        self._league: tuple[float, dict] | None = None

    # -- tasks -------------------------------------------------------------

    def command_for(self, task: str, options: dict) -> list[str]:
        """The command line for a task. Options are checked here, never passed through raw."""
        if self.config is None:
            raise RuntimeError(SETUP_NEEDED)
        py = [sys.executable, "-u"]
        base = ["--league-id", str(self.config.league_id), "--season", str(self.config.season)]
        week = options.get("week")
        week_args = ["--week", str(int(week))] if week not in (None, "", "latest") else []
        skip = ["--skip-positions"] if options.get("skip_positions") else []
        if task == "report":
            sims = max(0, min(int(options.get("simulations", 10000)), 200000))
            return py + ["-m", "fantasy_report", "report", *base, *week_args, *skip,
                         "--simulations", str(sims)]
        if task == "suggestions":
            return py + ["-m", "fantasy_report", "suggestions", *base, *week_args, *skip]
        if task == "league_snapshot":
            return py + ["fetch_league.py"]
        if task == "overview":
            return py + ["fetch_overview.py"]
        if task == "digest":
            return py + ["digest.py"]
        if task == "myteam":
            name = str(options.get("manager", "")).strip()[:80]
            return py + ["-m", "fantasy_report", "myteam", *base] + (["--manager", name] if name else [])
        raise ValueError(f"Unknown task {task!r}")

    def start(self, task: str, options: dict) -> Job:
        command = self.command_for(task, options)
        with self.lock:
            if self.job and self.job.status == "running":
                raise RuntimeError("Another task is still running.")
            job = Job(self.next_id, task, command)
            self.next_id += 1
            self.job = job
        job.process = subprocess.Popen(
            command, cwd=PROJECT_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        threading.Thread(target=self._follow, args=(job,), daemon=True).start()
        return job

    def _follow(self, job: Job) -> None:
        assert job.process and job.process.stdout
        for line in job.process.stdout:
            job.log.append(line)
            if line.startswith(RESULT_MARKER):
                job.output = Path(line[len(RESULT_MARKER):].strip()).name
        code = job.process.wait()
        job.process.stdout.close()
        job.finished = time.time()
        if job.status == "running":
            job.status = "done" if code == 0 else "failed"

    def stop(self) -> None:
        job = self.job
        if job and job.status == "running" and job.process:
            job.status = "stopped"
            job.process.terminate()

    # -- league and outputs ----------------------------------------------------

    def setup(self, options: dict) -> dict:
        """Check and save the league and cookies the setup form sent; leave setup mode on success."""
        if self.config is not None:
            raise RuntimeError("Already set up. Edit league.toml to change the league.")
        def field(name: str) -> str:
            return str(options.get(name, ""))[:2000]
        result = run_setup(self.config_path, field("league"), field("manager"), field("espn_s2"), field("swid"))
        self.config = result.config
        return {"ok": True, "league": result.league_name, "cookies_saved_to": result.cookies_saved_to,
                "warning": result.warning}

    def league(self, refresh: bool = False) -> dict:
        if self.config is None:
            raise ConfigError(SETUP_NEEDED)
        if self._league and not refresh and time.time() - self._league[0] < LEAGUE_CACHE_SECONDS:
            return self._league[1]
        season = EspnClient(self.config).season()
        info = {
            "name": season.league_name,
            "season": self.config.season,
            "league_id": self.config.league_id,
            "completed_weeks": season.completed_weeks(),
            "current_period": season.current_period,
            "playoff_teams": season.playoff_teams,
            "teams": sorted(({"label": t.label, "name": t.name} for t in season.teams.values()),
                            key=lambda t: t["label"]),
        }
        self._league = (time.time(), info)
        return info

    def outputs(self) -> list[dict]:
        """Everything in the output folder, newest first."""
        if self.config is None:
            return []
        root = self.config.output_dir
        if not root.exists():
            return []
        items = []
        for path in root.iterdir():
            if path.name.startswith("."):
                continue
            if path.is_dir():
                files = sorted((f for f in path.iterdir() if f.is_file()), key=lambda f: f.name)
                items.append({
                    "name": path.name, "kind": _kind(path.name), "folder": True,
                    "modified": max([f.stat().st_mtime for f in files] or [path.stat().st_mtime]),
                    "files": [{"name": f.name, "size": f.stat().st_size} for f in files],
                })
            else:
                items.append({"name": path.name, "kind": _kind(path.name), "folder": False,
                              "modified": path.stat().st_mtime,
                              "files": [{"name": path.name, "size": path.stat().st_size}]})
        return sorted(items, key=lambda i: -i["modified"])

    def output_file(self, relative: str) -> Path | None:
        """A file inside the output folder, or None (never anything outside it)."""
        if self.config is None:
            return None
        root = self.config.output_dir.resolve()
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file():
            return None
        return path


def _kind(name: str) -> str:
    for prefix, kind in (("report-", "report"), ("suggestions-", "suggestions"), ("myteam-", "myteam"),
                         ("digest-", "digest"), ("overview-", "raw"), ("league-", "raw"),
                         ("weekly-", "raw")):
        if name.startswith(prefix):
            return kind
    return "other"


class Handler(BaseHTTPRequestHandler):
    app: App
    port: int

    def log_message(self, fmt: str, *args) -> None:  # keep the console quiet
        pass

    # Only answer requests addressed to this computer by name, which blocks
    # other websites from reaching the page through DNS tricks.
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, status: int, body: bytes, content_type: str, cache: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=60" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        self._send(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json({"error": message}, status)

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._error(HTTPStatus.FORBIDDEN, "Use http://127.0.0.1 or http://localhost.")
        url = urlparse(self.path)
        path = url.path
        if path in ("/", "/index.html"):
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/static/"):
            name = path[len("/static/"):]
            if name not in STATIC:
                return self._error(HTTPStatus.NOT_FOUND, "Not found.")
            return self._send(200, (PAGE.parent / name).read_bytes(), STATIC[name])
        if path == "/api/config":
            c = self.app.config
            if c is None:
                return self._json({"setup": True, "settings_file": str(self.app.config_path),
                                   "password_store": keyring_available()})
            return self._json({"setup": False, "league_id": c.league_id, "season": c.season,
                               "output_dir": str(c.output_dir)})
        if path == "/api/league":
            try:
                return self._json(self.app.league(refresh="refresh" in url.query))
            except (EspnError, ConfigError) as err:
                return self._error(HTTPStatus.BAD_GATEWAY, str(err))
        if path == "/api/outputs":
            return self._json(self.app.outputs())
        if path == "/api/job":
            job = self.app.job
            if not job:
                return self._json(None)
            query = parse_qs(url.query)
            since = query.get("since", ["0"])[0]
            same_job = query.get("job", [""])[0] == str(job.id)  # lines already shown belong to this job
            return self._json(job.as_json(int(since) if same_job and since.isdigit() else 0))
        if path.startswith("/files/"):
            file = self.app.output_file(unquote(path[len("/files/"):]))
            if not file:
                return self._error(HTTPStatus.NOT_FOUND, "No such file.")
            kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            if kind.startswith("text/") or kind in ("application/json",):
                kind += "; charset=utf-8"
            return self._send(200, file.read_bytes(), kind)
        self._error(HTTPStatus.NOT_FOUND, "Not found.")

    def _read_body(self) -> bytes | None:
        """The request body (at most 10 KB), or None if its length is unreadable.

        Read before any reply, even a refusal: closing a connection with unread
        data can cut the reply off before the browser sees it."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        return self.rfile.read(min(max(length, 0), 10000))

    def do_POST(self) -> None:
        raw = self._read_body()
        if not self._host_ok():
            return self._error(HTTPStatus.FORBIDDEN, "Use http://127.0.0.1 or http://localhost.")
        # JSON-only: a browser won't send this content type from another site without
        # asking first, and this server never says yes.
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send JSON.")
        try:
            body = json.loads(raw or b"{}") if raw is not None else None
        except ValueError:  # includes json.JSONDecodeError
            body = None
        if not isinstance(body, dict):
            return self._error(HTTPStatus.BAD_REQUEST, "Bad JSON.")
        path = urlparse(self.path).path
        if path == "/api/run":
            try:
                job = self.app.start(str(body.get("task")), dict(body.get("options") or {}))
            except (ValueError, TypeError) as err:
                return self._error(HTTPStatus.BAD_REQUEST, str(err))
            except RuntimeError as err:
                return self._error(HTTPStatus.CONFLICT, str(err))
            return self._json(job.as_json())
        if path == "/api/stop":
            self.app.stop()
            return self._json({"ok": True})
        if path == "/api/setup":
            try:
                return self._json(self.app.setup(body))
            except ConfigError as err:
                return self._error(HTTPStatus.BAD_REQUEST, str(err))
            except RuntimeError as err:
                return self._error(HTTPStatus.CONFLICT, str(err))
        self._error(HTTPStatus.NOT_FOUND, "Not found.")


def _browser_paths() -> list[Path]:
    """Firefox first, then Chrome, wherever they're usually installed."""
    found = []
    for name in ("firefox", "google-chrome", "chrome", "chromium"):
        if exe := shutil.which(name):
            found.append(Path(exe))
    roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for root in filter(None, roots):
        found += [Path(root) / "Mozilla Firefox" / "firefox.exe",
                  Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"]
    found += [Path("/Applications/Firefox.app/Contents/MacOS/firefox"),
              Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    firefox_first = sorted(found, key=lambda p: "firefox" not in p.name.lower())
    return [p for p in firefox_first if p.is_file()]


def open_page(url: str) -> None:
    """Open the page in Firefox, else Chrome, else the system's default browser."""
    for exe in _browser_paths():
        try:
            subprocess.Popen([str(exe), url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            continue
    webbrowser.open(url)


def serve(config: Config | None, port: int = 8765, open_browser: bool = True,
          config_path: Path | None = None) -> None:
    """Serve the page. With no config, it opens on the setup form (settings go to `config_path`)."""
    handler = type("BoundHandler", (Handler,), {"app": App(config, config_path), "port": port})
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError as err:
        raise ConfigError(f"Port {port} is busy (is the page already open?). "
                          f"Try --port {port + 1}. ({err})") from err
    url = f"http://127.0.0.1:{port}/"
    print(f"Fantasy report page: {url}\nPress Ctrl+C to stop.", flush=True)
    if open_browser:
        threading.Timer(0.5, open_page, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    from fantasy_report.__main__ import main
    main(["app", *sys.argv[1:]])
