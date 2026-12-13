"""ghtea HTTP server: config UI API, repo selection, sync, scheduler."""

from __future__ import annotations

import json
import os
import re
import threading
import traceback
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ghtea_clients import ApiError, GitHubClient, GiteaClient, redact
from ghtea_cron import CronExpression
from ghtea_store import Store, utcnow_iso
from ghtea_sync import SyncEngine

VERSION = "1.2.0"
DEFAULT_CRON = "0 4 * * *"
OWNER_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
UI_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.html")


class HttpProblem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class Context:
    def __init__(self, store, engine, github_api_base):
        self.store = store
        self.engine = engine
        self.github_api_base = github_api_base
        self.scheduler = None

    def secrets(self):
        return [
            self.store.get_config("github_token"),
            self.store.get_config("gitea_token"),
        ]


class Scheduler:
    def __init__(self, ctx):
        self.ctx = ctx
        self._last_fired_key = None

    def tick(self, now=None):
        """Fire a scheduled sync when due. Returns True when a run started."""
        store = self.ctx.store
        if store.get_config("schedule_enabled") != "1":
            return False
        expr_text = store.get_config("schedule_cron", DEFAULT_CRON)
        try:
            expr = CronExpression(expr_text)
        except ValueError as exc:
            print(f"[ghtea] invalid stored cron expression: {exc}", flush=True)
            return False
        moment = now or datetime.now()
        if not expr.matches(moment):
            return False
        key = moment.strftime("%Y-%m-%dT%H:%M")
        if key == self._last_fired_key:
            return False
        self._last_fired_key = key
        repos = store.selected_repos()
        if not repos:
            print("[ghtea] schedule fired but no repositories are selected", flush=True)
            return False
        started = self.ctx.engine.try_start(repos, "schedule")
        print(
            f"[ghtea] schedule fired ({expr_text}); "
            f"{'started' if started else 'skipped, sync already running'}",
            flush=True,
        )
        return started

    def loop(self):
        while True:
            try:
                self.tick()
            except Exception:  # never let the scheduler thread die
                traceback.print_exc()
            threading.Event().wait(20)


def create_server(
    host,
    port,
    data_dir,
    *,
    github_api_base="https://api.github.com",
    git_bin="git",
    op_timeout=900,
    start_scheduler=True,
):
    os.makedirs(data_dir, exist_ok=True)
    store = Store(os.path.join(data_dir, "ghtea.sqlite3"))
    engine = SyncEngine(
        store,
        git_bin=git_bin,
        tmp_root=os.path.join(data_dir, "tmp"),
        github_api_base=github_api_base,
        op_timeout=op_timeout,
    )
    ctx = Context(store, engine, github_api_base)
    ctx.scheduler = Scheduler(ctx)
    httpd = ThreadingHTTPServer((host, port), _make_handler(ctx))
    if start_scheduler:
        threading.Thread(target=ctx.scheduler.loop, daemon=True).start()
    return httpd, ctx


def _make_handler(ctx):
    store = ctx.store

    def masked_config():
        return {
            "github": {"has_token": bool(store.get_config("github_token"))},
            "gitea": {
                "base_url": store.get_config("gitea_base_url"),
                "owner": store.get_config("gitea_owner"),
                "has_token": bool(store.get_config("gitea_token")),
            },
        }

    def schedule_payload():
        enabled = store.get_config("schedule_enabled") == "1"
        expr_text = store.get_config("schedule_cron", DEFAULT_CRON)
        next_run = None
        if enabled:
            try:
                next_run = CronExpression(expr_text).next_run(datetime.now()).isoformat(
                    timespec="seconds"
                )
            except ValueError:
                next_run = None
        return {
            "enabled": enabled,
            "cron": expr_text,
            "next_run": next_run,
            "server_time": datetime.now().isoformat(timespec="seconds"),
        }

    def refresh_repos():
        token = store.get_config("github_token")
        if not token:
            raise HttpProblem(400, "Save a GitHub token first, then refresh the list.")
        client = GitHubClient(ctx.github_api_base, token=token)
        try:
            repos = client.list_repos()
        except ApiError as exc:
            raise _api_http_problem(exc, ctx) from None
        store.upsert_repos(repos)
        store.set_config("github_repos_fetched_at", utcnow_iso())
        return repos

    def merged_repos(sort_key="pushed_at", order="desc"):
        selected = store.selected_set()
        merged = {}
        for repo in store.selected_repos() + store.cached_repos():
            entry = dict(repo)
            entry["selected"] = entry["full_name"] in selected
            merged[entry["full_name"]] = entry
        items = list(merged.values())
        if sort_key == "name":
            return sorted(
                items,
                key=lambda r: r["full_name"].lower(),
                reverse=(order == "desc"),
            )
        # Default: most recently pushed first. Repositories without a
        # pushed_at always sort last; ties break by name A-Z either way.
        present = [r for r in items if r.get("pushed_at")]
        missing = [r for r in items if not r.get("pushed_at")]
        present.sort(key=lambda r: r["full_name"].lower())
        present.sort(key=lambda r: r["pushed_at"], reverse=(order == "desc"))
        missing.sort(key=lambda r: r["full_name"].lower())
        return present + missing

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        # -- plumbing -----------------------------------------------------
        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def log_message(self, fmt, *args):
            print(f"[ghtea] {self.command} {self.path} -> {fmt % args}", flush=True)

        def _send_json(self, status, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self):
            try:
                with open(UI_PATH, "rb") as fh:
                    body = fh.read()
            except OSError:
                body = b"<h1>ghtea</h1><p>UI file missing.</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1_000_000:
                raise HttpProblem(413, "request body too large")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                raise HttpProblem(400, "request body must be valid JSON") from None
            if not isinstance(data, dict):
                raise HttpProblem(400, "request body must be a JSON object")
            return data

        def _require_mutation_header(self):
            if self.headers.get("X-Ghtea") != "1":
                raise HttpProblem(403, "missing X-Ghtea header")

        # -- routing --------------------------------------------------------
        def _dispatch(self, method):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            try:
                if method == "GET" and path == "/":
                    return self._send_html()
                if method == "GET" and path == "/healthz":
                    return self._send_json(200, {
                        "status": "ok",
                        "version": VERSION,
                        "running": ctx.engine.is_running(),
                        "scheduler_enabled": store.get_config("schedule_enabled") == "1",
                    })
                if method == "GET" and path == "/api/widget":
                    return self._send_json(200, _widget_payload(ctx, schedule_payload))
                if method == "GET" and path == "/api/config":
                    return self._send_json(200, masked_config())
                if method == "GET" and path == "/api/repos":
                    return self._handle_list_repos(query)
                if method == "GET" and path == "/api/runs":
                    limit = (query.get("limit") or ["50"])[0]
                    try:
                        limit = int(limit)
                    except ValueError:
                        limit = 50
                    return self._send_json(200, {"runs": store.list_runs(limit)})
                if method == "GET" and path == "/api/status":
                    return self._send_json(200, {
                        "running": ctx.engine.is_running(),
                        "current_repo": ctx.engine.current_repo,
                        "selected_count": len(store.selected_repos()),
                        "last_run": store.last_finished_run(),
                    })
                if method == "GET" and path == "/api/schedule":
                    return self._send_json(200, schedule_payload())

                if method in ("POST", "PUT"):
                    self._require_mutation_header()
                if method == "PUT" and path == "/api/config/github":
                    return self._handle_put_github()
                if method == "PUT" and path == "/api/config/gitea":
                    return self._handle_put_gitea()
                if method == "POST" and path == "/api/test/github":
                    return self._handle_test_github()
                if method == "POST" and path == "/api/test/gitea":
                    return self._handle_test_gitea()
                if method == "PUT" and path == "/api/repos/selection":
                    return self._handle_selection()
                if method == "POST" and path == "/api/sync":
                    return self._handle_sync()
                if method == "POST" and path == "/api/test/sync":
                    return self._handle_test_sync()
                if method == "PUT" and path == "/api/schedule":
                    return self._handle_put_schedule()
                raise HttpProblem(404, f"no route for {method} {path}")
            except HttpProblem as problem:
                return self._send_json(problem.status, {"error": problem.message})
            except ApiError as exc:
                problem = _api_http_problem(exc, ctx)
                return self._send_json(problem.status, {"error": problem.message})
            except Exception:
                traceback.print_exc()
                return self._send_json(500, {"error": "internal server error"})

        # -- handlers ---------------------------------------------------------
        def _handle_list_repos(self, query):
            refresh = (query.get("refresh") or ["0"])[0] == "1"
            sort_key = (query.get("sort") or ["pushed_at"])[0]
            if sort_key not in ("pushed_at", "name"):
                sort_key = "pushed_at"
            order = (query.get("order") or ["desc"])[0]
            if order not in ("asc", "desc"):
                order = "desc"
            if refresh or not store.cached_repos():
                refresh_repos()
            return self._send_json(200, {
                "repos": merged_repos(sort_key, order),
                "fetched_at": store.get_config("github_repos_fetched_at", ""),
            })

        def _handle_put_github(self):
            body = self._read_json()
            token = str(body.get("token") or "").strip()
            if token:
                store.set_config("github_token", token)
            return self._send_json(200, masked_config())

        def _handle_put_gitea(self):
            body = self._read_json()
            if "base_url" in body:
                base_url = str(body.get("base_url") or "").strip().rstrip("/")
                parsed = urllib.parse.urlparse(base_url)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise HttpProblem(400, "Gitea base URL must start with http:// or https://")
                store.set_config("gitea_base_url", base_url)
            if "owner" in body:
                owner = str(body.get("owner") or "").strip()
                if not OWNER_RE.match(owner):
                    raise HttpProblem(400, "Gitea owner must be a username or organization name.")
                store.set_config("gitea_owner", owner)
            token = str(body.get("token") or "").strip()
            if token:
                store.set_config("gitea_token", token)
            return self._send_json(200, masked_config())

        def _handle_test_github(self):
            body = self._read_json()
            token = str(body.get("token") or "").strip() or store.get_config("github_token")
            if not token:
                return self._send_json(200, {"ok": False, "error": "Save a GitHub token first."})
            try:
                login = GitHubClient(ctx.github_api_base, token=token).test_connection()
            except ApiError as exc:
                return self._send_json(200, {"ok": False, "error": exc.message})
            return self._send_json(200, {"ok": True, "login": login})

        def _handle_test_gitea(self):
            body = self._read_json()
            base_url = str(body.get("base_url") or "").strip() or store.get_config("gitea_base_url")
            token = str(body.get("token") or "").strip() or store.get_config("gitea_token")
            owner = str(body.get("owner") or "").strip() or store.get_config("gitea_owner")
            if not base_url or not token:
                return self._send_json(200, {"ok": False, "error": "Save the Gitea URL and token first."})
            try:
                login = GiteaClient(base_url, token=token, owner=owner).test_connection()
            except ApiError as exc:
                return self._send_json(200, {"ok": False, "error": exc.message})
            return self._send_json(200, {"ok": True, "login": login})

        def _handle_selection(self):
            body = self._read_json()
            selected = body.get("selected")
            if not isinstance(selected, list) or not all(isinstance(s, str) for s in selected):
                raise HttpProblem(400, "selected must be a list of repository full names")
            stored = store.set_selected(selected)
            return self._send_json(200, {"selected": stored, "count": len(stored)})

        def _handle_sync(self):
            body = self._read_json()
            if not store.get_config("github_token"):
                raise HttpProblem(400, "Save a GitHub token before syncing.")
            if not (store.get_config("gitea_base_url") and store.get_config("gitea_owner") and store.get_config("gitea_token")):
                raise HttpProblem(400, "Configure the Gitea target (URL, owner, token) before syncing.")
            repos = store.selected_repos()
            wanted = str(body.get("repo") or "").strip()
            if wanted:
                repos = [r for r in repos if r["full_name"] == wanted]
                if not repos:
                    raise HttpProblem(400, f"Repository {wanted} is not selected.")
            if not repos:
                raise HttpProblem(400, "Select at least one repository to sync.")
            # Re-sync snapshots against the cache so clone URLs stay fresh.
            cache = {r["full_name"]: r for r in store.cached_repos()}
            repos = [cache.get(r["full_name"], r) for r in repos]
            force = bool(body.get("force"))
            if not ctx.engine.try_start(repos, "manual", force=force):
                raise HttpProblem(409, "A sync is already running.")
            return self._send_json(
                202,
                {
                    "started": True,
                    "count": len(repos),
                    "trigger": "manual",
                    "force": force,
                },
            )

        def _handle_test_sync(self):
            if not store.get_config("github_token"):
                raise HttpProblem(400, "Save a GitHub token before running the test sync.")
            if not (store.get_config("gitea_base_url") and store.get_config("gitea_owner") and store.get_config("gitea_token")):
                raise HttpProblem(400, "Configure the Gitea target (URL, owner, token) before running the test sync.")
            if not ctx.engine.try_start_dry_run():
                raise HttpProblem(409, "A sync or dry-run is already running.")
            return self._send_json(202, {"started": True, "dry_run": True})

        def _handle_put_schedule(self):
            body = self._read_json()
            enabled = bool(body.get("enabled"))
            expr_text = str(body.get("cron") or "").strip()
            if expr_text:
                try:
                    CronExpression(expr_text)
                except ValueError as exc:
                    raise HttpProblem(400, f"Invalid cron expression: {exc}") from None
                store.set_config("schedule_cron", expr_text)
            store.set_config("schedule_enabled", "1" if enabled else "0")
            return self._send_json(200, schedule_payload())

    return Handler


def _api_http_problem(exc, ctx):
    status = exc.status if exc.status in (400, 401, 403, 404, 422) else 502
    return HttpProblem(status, redact(exc.message, ctx.secrets()))


def _widget_payload(ctx, schedule_payload):
    store = ctx.store
    selected_count = len(store.selected_repos())
    last = store.last_finished_run()
    if last:
        finished = last.get("finished_at") or last.get("started_at") or ""
        last_text = f"{last['status']} {finished[11:16]}".strip()
    else:
        last_text = "Never"
    schedule = schedule_payload()
    if not schedule["enabled"]:
        next_text = "Manual"
    elif schedule["next_run"]:
        next_dt = datetime.fromisoformat(schedule["next_run"])
        next_text = next_dt.strftime("%a %H:%M")
    else:
        next_text = "—"
    return {
        "type": "three-stats",
        "link": "",
        "refresh": "30s",
        "items": [
            {"subtext": "Repos selected", "text": str(selected_count)},
            {"subtext": "Last sync", "text": last_text},
            {"subtext": "Next run", "text": next_text},
        ],
    }


def main():
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    data_dir = os.environ.get("DATA_DIR", "/data")
    httpd, _ctx = create_server(
        host,
        port,
        data_dir,
        github_api_base=os.environ.get("GHTEA_GITHUB_API_BASE", "https://api.github.com"),
        git_bin=os.environ.get("GIT_BIN", "git"),
        op_timeout=int(os.environ.get("GHTEA_OP_TIMEOUT", "900")),
        start_scheduler=True,
    )
    print(f"ghtea {VERSION} listening on {host}:{port} (data: {data_dir})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
