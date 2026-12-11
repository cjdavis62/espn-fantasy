"""The control page: task commands, jobs, the league summary, output files and the HTTP API."""
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from fantasy_report import app as app_module
from fantasy_report.app import App, Handler, Job, _browser_paths, _kind, open_page, serve
from fantasy_report.config import ConfigError
from fantasy_report.espn import EspnError
from tests.fixtures import LEAGUE_ID, SEASON, FakeClient, config


def wait_for(job: Job, timeout: float = 20) -> Job:
    end = time.time() + timeout
    while job.status == "running" and time.time() < end:
        time.sleep(0.02)
    while job.finished is None and time.time() < end:  # stopped jobs finish shortly after
        time.sleep(0.02)
    return job


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.app = App(config(tempfile.mkdtemp()))

    def test_report_options_are_checked(self):
        cmd = self.app.command_for("report", {"week": "6", "skip_positions": True, "simulations": 10**9})
        self.assertEqual(cmd[:4], [sys.executable, "-u", "-m", "fantasy_report"])
        self.assertEqual(cmd[4:], ["report", "--league-id", str(LEAGUE_ID), "--season", str(SEASON),
                                   "--week", "6", "--skip-positions", "--simulations", "200000"])
        self.assertIn("--simulations", self.app.command_for("report", {"week": "latest"}))
        self.assertNotIn("--week", self.app.command_for("report", {"week": "latest"}))
        with self.assertRaises(ValueError):
            self.app.command_for("report", {"week": "6; rm -rf /"})

    def test_other_tasks(self):
        self.assertEqual(self.app.command_for("suggestions", {})[4], "suggestions")
        self.assertEqual(self.app.command_for("league_snapshot", {})[-1], "fetch_league.py")
        self.assertEqual(self.app.command_for("overview", {})[-1], "fetch_overview.py")
        self.assertEqual(self.app.command_for("digest", {})[-1], "digest.py")
        self.assertEqual(self.app.command_for("myteam", {"manager": "  Pat  "})[-2:], ["--manager", "Pat"])
        self.assertEqual(self.app.command_for("myteam", {})[4:6], ["myteam", "--league-id"])
        self.assertNotIn("--manager", self.app.command_for("myteam", {}))
        with self.assertRaisesRegex(ValueError, "Unknown task"):
            self.app.command_for("rm", {})


class JobTest(unittest.TestCase):
    def setUp(self):
        self.app = App(config(tempfile.mkdtemp()))

    def run_script(self, code: str) -> Job:
        with mock.patch.object(self.app, "command_for", return_value=[sys.executable, "-c", code]):
            return self.app.start("report", {})

    def test_job_output_and_saved_folder(self):
        job = wait_for(self.run_script("print('working'); print('Saved to /some/where/report-week3')"))
        self.assertEqual(job.status, "done")
        self.assertIn("working", "".join(job.log))
        self.assertEqual(job.output, "report-week3")
        self.assertEqual(job.as_json()["status"], "done")
        newer = job.as_json(since=1)  # only the lines the page hasn't shown yet
        self.assertEqual((newer["log"], newer["log_from"], newer["log_lines"]),
                         ("Saved to /some/where/report-week3\n", 1, 2))
        self.assertEqual(job.as_json(since=99)["log_from"], 2)

    def test_failed_job(self):
        self.assertEqual(wait_for(self.run_script("raise SystemExit(3)")).status, "failed")

    def test_one_job_at_a_time_and_stop(self):
        job = self.run_script("import time; print('start', flush=True); time.sleep(30)")
        with self.assertRaisesRegex(RuntimeError, "still running"):
            self.run_script("print(1)")
        self.app.stop()
        self.assertEqual(wait_for(job).status, "stopped")
        self.app.stop()  # nothing running: nothing happens
        self.assertEqual(job.status, "stopped")


class LeagueAndOutputsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.app = App(config(self.tmp))

    def test_league_summary_is_cached(self):
        client = FakeClient()
        with mock.patch("fantasy_report.app.EspnClient", client) as made:
            first = self.app.league()
            with mock.patch("fantasy_report.app.EspnClient", side_effect=AssertionError("cached")):
                self.assertIs(self.app.league(), first)
        self.assertEqual(first["name"], "Example League")
        self.assertEqual(first["completed_weeks"], [1, 2, 3])
        self.assertEqual([t["label"] for t in first["teams"]], ["Alex", "Blake", "Casey", "Drew"])
        with mock.patch("fantasy_report.app.EspnClient", FakeClient()):
            self.assertIsNot(self.app.league(refresh=True), first)
        self.assertIsNotNone(made)

    def test_outputs_list_and_safe_file_lookup(self):
        self.assertEqual(self.app.outputs(), [])
        out = self.tmp / "out"
        (out / "report-week3").mkdir(parents=True)
        (out / "report-week3" / "luck.csv").write_bytes(b"a,b\n")
        (out / "empty-folder").mkdir()
        (out / "digest-1.txt").write_text("hello", encoding="utf-8")
        (out / ".cache").mkdir()
        (self.tmp / "secret.txt").write_text("not served", encoding="utf-8")
        items = {i["name"]: i for i in self.app.outputs()}
        self.assertEqual(set(items), {"report-week3", "empty-folder", "digest-1.txt"})
        self.assertEqual(items["report-week3"]["files"], [{"name": "luck.csv", "size": 4}])
        self.assertEqual(items["digest-1.txt"]["kind"], "digest")
        self.assertEqual(self.app.output_file("report-week3/luck.csv").name, "luck.csv")
        self.assertIsNone(self.app.output_file("../secret.txt"))
        self.assertIsNone(self.app.output_file("report-week3"))

    def test_kinds(self):
        self.assertEqual([_kind(n) for n in ("report-week1", "suggestions-week2", "overview-1.json",
                                             "league-1.json", "weekly-1.json", "notes.txt")],
                         ["report", "suggestions", "raw", "raw", "raw", "other"])


class HttpTest(unittest.TestCase):
    """The real HTTP handler on a free local port."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.app = App(config(self.tmp))
        handler = type("TestHandler", (Handler,), {"app": self.app, "port": 0})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    def get_json(self, path: str):
        resp, data = self.request("GET", path)
        return resp.status, json.loads(data)

    def post(self, path: str, payload, content_type: str = "application/json"):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        resp, data = self.request("POST", path, body, {"Content-Type": content_type})
        return resp.status, json.loads(data)

    def test_page_and_headers(self):
        resp, data = self.request("GET", "/")
        self.assertEqual(resp.status, 200)
        self.assertIn(b"<html", data.lower())
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")

    def test_page_files(self):
        resp, data = self.request("GET", "/static/app.js")
        self.assertEqual((resp.status, resp.getheader("Content-Type")), (200, "text/javascript; charset=utf-8"))
        self.assertIn(b"function route()", data)
        resp, data = self.request("GET", "/static/style.css")
        self.assertEqual(resp.getheader("Content-Type"), "text/css; charset=utf-8")
        self.assertIn(b"/static/app.js", self.request("GET", "/")[1])
        for path in ("/static/index.html", "/static/../app.py", "/static/"):
            self.assertEqual(self.request("GET", path)[0].status, 404)

    def test_other_hosts_are_refused(self):
        resp, _ = self.request("GET", "/", headers={"Host": "evil.example"})
        self.assertEqual(resp.status, 403)
        resp, _ = self.request("POST", "/api/stop", b"{}", {"Host": "evil.example", "Content-Type": "application/json"})
        self.assertEqual(resp.status, 403)

    def test_config_outputs_job_and_unknown(self):
        self.assertEqual(self.get_json("/api/config")[1]["league_id"], LEAGUE_ID)
        self.assertEqual(self.get_json("/api/outputs"), (200, []))
        self.assertEqual(self.get_json("/api/job"), (200, None))
        self.assertEqual(self.get_json("/nope")[0], 404)

    def test_league(self):
        with mock.patch("fantasy_report.app.EspnClient", FakeClient()):
            status, data = self.get_json("/api/league?refresh")
        self.assertEqual((status, data["name"]), (200, "Example League"))
        for error in (EspnError("down"), ConfigError("bad")):
            with mock.patch.object(self.app, "league", side_effect=error):
                self.assertEqual(self.get_json("/api/league"), (502, {"error": str(error)}))

    def test_files(self):
        folder = self.tmp / "out" / "report-week3"
        folder.mkdir(parents=True)
        (folder / "summary.txt").write_text("hi", encoding="utf-8")
        (folder / "data.bin.zzz").write_bytes(b"\x00")
        (folder / "x.json").write_text("{}", encoding="utf-8")
        resp, data = self.request("GET", "/files/report-week3/summary.txt")
        self.assertEqual((resp.status, data, resp.getheader("Content-Type")), (200, b"hi", "text/plain; charset=utf-8"))
        resp, _ = self.request("GET", "/files/report-week3/data.bin.zzz")
        self.assertEqual(resp.getheader("Content-Type"), "application/octet-stream")
        resp, _ = self.request("GET", "/files/report-week3/x.json")
        self.assertEqual(resp.getheader("Content-Type"), "application/json; charset=utf-8")
        self.assertEqual(self.request("GET", "/files/../../secret")[0].status, 404)

    def test_run_and_stop(self):
        with mock.patch.object(self.app, "command_for", return_value=[sys.executable, "-c", "print('hi')"]):
            status, job = self.post("/api/run", {"task": "report", "options": {}})
        self.assertEqual((status, job["status"]), (200, "running"))
        wait_for(self.app.job)
        self.assertEqual(self.get_json("/api/job")[1]["status"], "done")
        same = self.get_json(f"/api/job?job={job['id']}&since=1")[1]
        self.assertEqual((same["log_from"], same["log"]), (1, ""))
        other = self.get_json("/api/job?job=999&since=1")[1]  # lines shown were another job's
        self.assertEqual((other["log_from"], other["log"]), (0, "hi\n"))
        self.assertEqual(self.get_json(f"/api/job?job={job['id']}&since=x")[1]["log_from"], 0)
        self.assertEqual(self.post("/api/stop", {}), (200, {"ok": True}))

    def test_run_errors(self):
        self.assertEqual(self.post("/api/run", {"task": "nope"})[0], 400)
        self.assertEqual(self.post("/api/run", b"{not json")[0], 400)
        self.assertEqual(self.post("/api/run", [1, 2])[0], 400)  # JSON, but not an object
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        conn.putrequest("POST", "/api/run")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", "lots")
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 400)
        conn.close()
        self.assertEqual(self.post("/api/run", {"task": "report"}, "text/plain")[0], 415)
        with mock.patch.object(self.app, "start", side_effect=RuntimeError("busy")):
            self.assertEqual(self.post("/api/run", {"task": "report"}), (409, {"error": "busy"}))
        self.assertEqual(self.post("/api/other", {})[0], 404)
        resp, _ = self.request("POST", "/api/stop", None, {"Content-Type": "application/json"})
        self.assertEqual(resp.status, 200)  # an empty body counts as {}


class BrowserTest(unittest.TestCase):
    def test_firefox_is_preferred(self):
        root = Path(tempfile.mkdtemp())
        firefox = root / "Mozilla Firefox" / "firefox.exe"
        chrome = root / "Google" / "Chrome" / "Application" / "chrome.exe"
        for exe in (firefox, chrome):
            exe.parent.mkdir(parents=True)
            exe.write_text("")
        env = {"PROGRAMFILES": str(root), "PROGRAMFILES(X86)": "", "LOCALAPPDATA": ""}
        def which(name):
            return str(chrome) if name == "chrome" else None
        with mock.patch.dict(os.environ, env), mock.patch("shutil.which", which):
            found = _browser_paths()
        self.assertEqual(found[0], firefox)
        self.assertIn(chrome, found)

    def test_open_page_tries_each_browser_then_the_default(self):
        with mock.patch("fantasy_report.app._browser_paths", return_value=[Path("a"), Path("b")]), \
                mock.patch("subprocess.Popen", side_effect=[OSError("broken"), mock.DEFAULT]) as popen, \
                mock.patch("webbrowser.open") as default:
            open_page("http://127.0.0.1:1/")
        self.assertEqual(popen.call_count, 2)
        default.assert_not_called()
        with mock.patch("fantasy_report.app._browser_paths", return_value=[]), mock.patch("webbrowser.open") as default:
            open_page("http://127.0.0.1:1/")
        default.assert_called_once_with("http://127.0.0.1:1/")


class ServeTest(unittest.TestCase):
    def test_serves_until_interrupted_and_opens_the_page(self):
        server = mock.Mock()
        server.serve_forever.side_effect = KeyboardInterrupt
        out = io.StringIO()
        with mock.patch("fantasy_report.app.ThreadingHTTPServer", return_value=server) as make, \
                mock.patch("threading.Timer") as timer, redirect_stdout(out):
            serve(config(tempfile.mkdtemp()), port=8123)
        self.assertEqual(make.call_args.args[0], ("127.0.0.1", 8123))
        timer.assert_called_once()
        self.assertEqual(timer.call_args.kwargs["args"], ("http://127.0.0.1:8123/",))
        server.server_close.assert_called_once()
        self.assertIn("Stopped.", out.getvalue())

    def test_no_browser(self):
        server = mock.Mock()
        server.serve_forever.side_effect = KeyboardInterrupt
        with mock.patch("fantasy_report.app.ThreadingHTTPServer", return_value=server), \
                mock.patch("threading.Timer") as timer, redirect_stdout(io.StringIO()):
            serve(config(tempfile.mkdtemp()), open_browser=False)
        timer.assert_not_called()

    def test_busy_port(self):
        with mock.patch("fantasy_report.app.ThreadingHTTPServer", side_effect=OSError("in use")):
            with self.assertRaisesRegex(ConfigError, "Port 8765 is busy.*--port 8766"):
                serve(config(tempfile.mkdtemp()))

    def test_page_file_exists(self):
        self.assertTrue(app_module.PAGE.is_file())


if __name__ == "__main__":
    unittest.main()
