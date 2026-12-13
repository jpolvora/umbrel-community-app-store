"""GitHub and Gitea REST API clients (standard-library urllib only)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "ghtea/1.2.0"


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def redact(text, secrets):
    """Strip every non-empty secret (and its URL-quoted form) from text."""
    if not text:
        return text
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
            quoted = urllib.parse.quote(secret, safe="")
            if quoted != secret:
                text = text.replace(quoted, "***")
    return text


def _request(method, url, *, token=None, auth="bearer", body=None, timeout=30):
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = (
            f"Bearer {token}" if auth == "bearer" else f"token {token}"
        )
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    path = urllib.parse.urlsplit(url).path
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        try:
            snippet = exc.read(2000).decode("utf-8", "replace").strip()
        finally:
            exc.close()
        message = f"{method} {path} failed: HTTP {exc.code}"
        if snippet:
            message += f" — {snippet[:300]}"
        raise ApiError(exc.code, redact(message, [token])) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ApiError(
            0, redact(f"{method} {path} failed: connection error ({reason})", [token])
        ) from None
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ApiError(0, f"{method} {path} returned a non-JSON response") from None


class GitHubClient:
    def __init__(self, base_url="https://api.github.com", token="", timeout=30):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def test_connection(self):
        data = _request(
            "GET", f"{self.base_url}/user",
            token=self.token, auth="bearer", timeout=self.timeout,
        )
        return (data or {}).get("login", "")

    def list_repos(self):
        repos = []
        page = 1
        while page <= 200:
            query = urllib.parse.urlencode(
                {
                    "per_page": 100,
                    "page": page,
                    "affiliation": "owner,collaborator,organization_member",
                }
            )
            data = _request(
                "GET", f"{self.base_url}/user/repos?{query}",
                token=self.token, auth="bearer", timeout=self.timeout,
            ) or []
            for item in data:
                repos.append(
                    {
                        "full_name": item.get("full_name", ""),
                        "name": item.get("name", ""),
                        "private": bool(item.get("private", False)),
                        "clone_url": item.get("clone_url", ""),
                        "html_url": item.get("html_url", ""),
                        "pushed_at": item.get("pushed_at", "") or "",
                        "description": item.get("description", "") or "",
                        "language": item.get("language", "") or "",
                    }
                )
            if len(data) < 100:
                break
            page += 1
        return repos


class GiteaClient:
    def __init__(self, base_url, token="", owner="", timeout=30):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.owner = owner
        self.timeout = timeout
        self._login = ""

    @property
    def api_base(self):
        return f"{self.base_url}/api/v1"

    def push_url(self, owner, name):
        return f"{self.base_url}/{owner}/{name}.git"

    def test_connection(self):
        data = _request(
            "GET", f"{self.api_base}/user",
            token=self.token, auth="token", timeout=self.timeout,
        )
        self._login = (data or {}).get("login", "")
        return self._login

    def repo_exists(self, owner, name):
        owner_q = urllib.parse.quote(owner, safe="")
        name_q = urllib.parse.quote(name, safe="")
        try:
            _request(
                "GET", f"{self.api_base}/repos/{owner_q}/{name_q}",
                token=self.token, auth="token", timeout=self.timeout,
            )
            return True
        except ApiError as exc:
            if exc.status == 404:
                return False
            raise

    def create_repo(self, name, private=False, description="", owner=None):
        body = {"name": name, "private": bool(private)}
        if description:
            body["description"] = description
        # Real Gitea has no POST /api/v1/repos: repositories are created
        # under the authenticated user, an organization, or (admins) any user.
        path = "/user/repos"
        if owner:
            login = self._login or self.test_connection()
            if owner != login:
                quoted = urllib.parse.quote(owner, safe="")
                try:
                    _request(
                        "GET", f"{self.api_base}/orgs/{quoted}",
                        token=self.token, auth="token", timeout=self.timeout,
                    )
                    path = f"/orgs/{quoted}/repos"
                except ApiError as exc:
                    if exc.status != 404:
                        raise
                    path = f"/admin/users/{quoted}/repos"
        return _request(
            "POST", f"{self.api_base}{path}",
            token=self.token, auth="token", body=body, timeout=self.timeout,
        )

    def delete_repo(self, owner, name):
        owner_q = urllib.parse.quote(owner, safe="")
        name_q = urllib.parse.quote(name, safe="")
        return _request(
            "DELETE", f"{self.api_base}/repos/{owner_q}/{name_q}",
            token=self.token, auth="token", timeout=self.timeout,
        )
