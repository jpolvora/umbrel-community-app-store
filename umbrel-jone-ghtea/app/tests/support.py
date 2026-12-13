"""Shared test helpers: fake HTTP servers and local bare git repositories."""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def run_git(args, cwd=None):
    env = dict(os.environ)
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
    )
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


def make_source_repo(parent, repo_name="demo"):
    """Create a work repo with a commit, a second branch, and a tag.

    Returns (work_dir, bare_path) where bare_path is a bare clone suitable
    as a fake GitHub clone URL.
    """
    work = os.path.join(parent, repo_name + "-work")
    bare = os.path.join(parent, repo_name + ".git")
    os.makedirs(work)
    run_git(["init", "-b", "main"], cwd=work)
    with open(os.path.join(work, "README.md"), "w") as fh:
        fh.write(f"# {repo_name}\n")
    run_git(["add", "."], cwd=work)
    run_git(["commit", "-m", "initial"], cwd=work)
    run_git(["branch", "feature-x"], cwd=work)
    run_git(["tag", "v1.0.0"], cwd=work)
    run_git(["clone", "--bare", work, bare])
    return work, bare


def commit_all(work, filename, content, message="change"):
    with open(os.path.join(work, filename), "w") as fh:
        fh.write(content)
    run_git(["add", "."], cwd=work)
    run_git(["commit", "-m", message], cwd=work)


def ref_map(path):
    out = subprocess.run(
        ["git", "-C", path, "show-ref"], capture_output=True, text=True, check=True
    ).stdout
    refs = {}
    for line in out.splitlines():
        sha, _, ref = line.partition(" ")
        refs[ref.strip()] = sha.strip()
    return refs


class FakeServer:
    """Tiny HTTP fake. routes: {(method, path): callable(record) -> (status, obj)}."""

    def __init__(self, routes):
        self.requests = []
        self._routes = routes
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _dispatch(self):
                parsed = urllib.parse.urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except ValueError:
                    body = None
                record = {
                    "method": self.command,
                    "path": parsed.path,
                    "query": urllib.parse.parse_qs(parsed.query),
                    "headers": dict(self.headers.items()),
                    "body": body,
                }
                outer.requests.append(record)
                route = outer._routes.get((self.command, parsed.path))
                if route is None:
                    # Wildcard fallback: keys like ("GET", "/api/v1/repos/jone/*").
                    for (method, pattern), handler in outer._routes.items():
                        if (
                            method == self.command
                            and pattern.endswith("/*")
                            and parsed.path.startswith(pattern[:-1])
                        ):
                            route = handler
                            break
                if route is None:
                    status, payload = 404, {"message": "not found"}
                else:
                    status, payload = route(record)
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = _dispatch
            do_POST = _dispatch
            do_PUT = _dispatch
            do_DELETE = _dispatch

            def log_message(self, *args):
                pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self):
        self._httpd.shutdown()
        self._httpd.server_close()


def wait_for(predicate, timeout=30, interval=0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()
