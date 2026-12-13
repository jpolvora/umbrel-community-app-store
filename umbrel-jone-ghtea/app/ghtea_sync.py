"""Sync engine: bare-clone from GitHub, create-or-update target on Gitea.

Credentials reach git through a credential-helper shell function reading
environment variables, so tokens never appear in argv, URLs, or logs.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import threading
import time

from ghtea_clients import GitHubClient, GiteaClient, redact

_HELPER = (
    "!f() { "
    'if [ -n "$GHTEA_GIT_USERNAME" ]; then echo "username=$GHTEA_GIT_USERNAME"; fi; '
    'if [ -n "$GHTEA_GIT_PASSWORD" ]; then echo "password=$GHTEA_GIT_PASSWORD"; fi; '
    "}; f"
)


class SyncConfigError(Exception):
    """Raised when required configuration is missing."""


class GitError(Exception):
    pass


def _safe_dir_name(name):
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return cleaned or "repo"


def refs_digest(ls_remote_output):
    """Fingerprint a `git ls-remote` listing.

    Returns (digest, head_sha). The digest covers every advertised ref
    except `HEAD` (which is symbolic and may point at a different default
    branch on the target), so identical digests mean identical branch, tag,
    and other refs.
    """
    refs = []
    head = ""
    for line in (ls_remote_output or "").splitlines():
        sha, _, ref = line.partition("\t")
        sha, ref = sha.strip(), ref.strip()
        if not sha or not ref:
            continue
        if ref == "HEAD":
            head = sha
            continue
        refs.append(f"{ref} {sha}")
    refs.sort()
    digest = hashlib.sha256("\n".join(refs).encode("utf-8")).hexdigest()
    return digest, head


class SyncEngine:
    def __init__(
        self,
        store,
        *,
        git_bin="git",
        tmp_root,
        github_api_base="https://api.github.com",
        op_timeout=900,
    ):
        self.store = store
        self.git_bin = git_bin
        self.tmp_root = tmp_root
        self.github_api_base = github_api_base
        self.op_timeout = op_timeout
        # Test hook: replace with a callable (owner, name) -> push URL.
        self.push_url_override = None
        self._lock = threading.Lock()
        self._running = False
        self.current_repo = None

    # -- state ------------------------------------------------------------
    def is_running(self):
        return self._running

    # -- clients ------------------------------------------------------------
    def _gitea_client(self):
        base_url = self.store.get_config("gitea_base_url")
        token = self.store.get_config("gitea_token")
        owner = self.store.get_config("gitea_owner")
        if not base_url or not owner:
            raise SyncConfigError(
                "Configure the Gitea target (URL and owner) before syncing."
            )
        if not token:
            raise SyncConfigError("Save a Gitea API token before syncing.")
        return GiteaClient(base_url, token=token, owner=owner), owner, token

    def _github_token(self):
        token = self.store.get_config("github_token")
        if not token:
            raise SyncConfigError("Save a GitHub token before syncing.")
        return token

    def _secrets(self):
        return [
            self.store.get_config("github_token"),
            self.store.get_config("gitea_token"),
        ]

    # -- public entry points ------------------------------------------------
    def try_start(self, repos, trigger, force=False):
        """Start a background sync; return False when one is already running."""
        if not self._lock.acquire(blocking=False):
            return False
        self._running = True
        thread = threading.Thread(
            target=self._run_background,
            args=(list(repos), trigger, force),
            daemon=True,
        )
        thread.start()
        return True

    def run_all(self, repos, trigger, force=False):
        """Blocking sync (used by tests). Returns a summary dict."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("sync already running")
        self._running = True
        try:
            return self._run_all_locked(list(repos), trigger, force)
        finally:
            self._running = False
            self._lock.release()

    def try_start_dry_run(self):
        """Start a background dry-run; return False when work is already running."""
        if not self._lock.acquire(blocking=False):
            return False
        self._running = True
        thread = threading.Thread(target=self._run_dry_run_background, daemon=True)
        thread.start()
        return True

    def run_dry_run(self):
        """Blocking dry-run (used by tests). Returns a summary dict."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("sync already running")
        self._running = True
        try:
            return self._dry_run_locked()
        finally:
            self._running = False
            self.current_repo = None
            self._lock.release()

    def _run_dry_run_background(self):
        try:
            self._dry_run_locked()
        except Exception as exc:  # never let the worker thread die silently
            print(f"[ghtea] dry-run aborted: {redact(str(exc), self._secrets())}", flush=True)
        finally:
            self._running = False
            self.current_repo = None
            self._lock.release()

    def _run_background(self, repos, trigger, force=False):
        try:
            self._run_all_locked(repos, trigger, force)
        except Exception as exc:  # preflight failures land here too
            print(f"[ghtea] sync aborted: {redact(str(exc), self._secrets())}", flush=True)
        finally:
            self._running = False
            self.current_repo = None
            self._lock.release()

    # -- core -----------------------------------------------------------------
    def _run_all_locked(self, repos, trigger, force=False):
        gitea, owner, _ = self._gitea_client()
        github_token = self._github_token()
        # Resolve the Gitea login once: it is the git username for pushes.
        gitea_username = gitea.test_connection() or owner
        secrets = self._secrets()
        results = []
        for repo in repos:
            self.current_repo = repo["full_name"]
            run_id = self.store.start_run(repo["full_name"], trigger)
            started = time.monotonic()
            clone_dir = os.path.join(self.tmp_root, _safe_dir_name(repo["name"]))
            try:
                detail, skipped = self._sync_one(
                    repo,
                    gitea,
                    owner,
                    github_token,
                    gitea_username,
                    clone_dir,
                    secrets,
                    force=force,
                )
                detail += f" ({time.monotonic() - started:.1f}s)"
                self.store.finish_run(run_id, "success", detail)
                results.append(
                    {
                        "repo": repo["full_name"],
                        "status": "success",
                        "skipped": skipped,
                        "detail": detail,
                    }
                )
            except Exception as exc:
                detail = redact(str(exc), secrets)[:1000]
                self.store.finish_run(run_id, "failed", detail)
                results.append(
                    {
                        "repo": repo["full_name"],
                        "status": "failed",
                        "skipped": False,
                        "detail": detail,
                    }
                )
            finally:
                shutil.rmtree(clone_dir, ignore_errors=True)
        self.current_repo = None
        return {"results": results}

    def _dry_run_locked(self):
        """Validate the full source->target path against a disposable probe repo.

        Clones the first selected (or cached) GitHub repository — or a
        synthetic local repo when the cache is empty — pushes it to a
        temporary probe repository on Gitea, verifies it there, then
        deletes the probe. Real target repositories are never touched.
        """
        steps = []
        probe_name = f"ghtea-dryrun-probe-{int(time.time())}"
        probe_full = ""
        run_id = None
        probe_created = False
        probe_deleted = False
        error_text = ""
        gitea = None
        owner = ""
        source_dir = os.path.join(self.tmp_root, "dry-run-source.git")
        try:
            gitea, owner, _ = self._gitea_client()
            github_token = self._github_token()
            secrets = self._secrets()
            gh_login = GitHubClient(
                self.github_api_base, token=github_token
            ).test_connection()
            steps.append(f"github ok ({gh_login})")
            gt_login = gitea.test_connection() or owner
            steps.append(f"gitea ok ({gt_login})")
            probe_full = f"{owner}/{probe_name}"
            self.current_repo = f"dry-run {probe_full}"
            run_id = self.store.start_run(probe_full, "dry-run")
            os.makedirs(self.tmp_root, exist_ok=True)
            shutil.rmtree(source_dir, ignore_errors=True)
            repos = self.store.selected_repos() or self.store.cached_repos()
            if repos:
                src = repos[0]
                steps.append(f"source {src['full_name']}")
                self._git(
                    ["clone", "--mirror", src["clone_url"], source_dir],
                    username="x-access-token",
                    password=github_token,
                    secrets=secrets,
                )
                steps.append("source clone ok")
            else:
                steps.append("source synthetic local repo")
                self._make_synthetic_source(source_dir)
            gitea.create_repo(
                probe_name,
                private=True,
                description="ghtea dry-run probe - automatically deleted",
                owner=owner,
            )
            probe_created = True
            steps.append(f"created probe {probe_full}")
            if self.push_url_override:
                push_url = self.push_url_override(owner, probe_name)
            else:
                push_url = gitea.push_url(owner, probe_name)
            self._git(
                ["-C", source_dir, "push", "--mirror", push_url],
                username=gt_login,
                password=gitea.token,
                secrets=secrets,
            )
            steps.append("push ok")
            if not gitea.repo_exists(owner, probe_name):
                raise GitError("probe repository not found after push")
            steps.append("probe verified on gitea")
        except Exception as exc:
            error_text = redact(str(exc), self._secrets())[:1000]
        finally:
            if probe_created and gitea is not None:
                try:
                    gitea.delete_repo(owner, probe_name)
                    probe_deleted = True
                    steps.append("probe deleted")
                except Exception as exc:
                    steps.append(
                        f"probe NOT deleted ({probe_full}) - delete it manually: "
                        f"{redact(str(exc), self._secrets())[:200]}"
                    )
            shutil.rmtree(source_dir, ignore_errors=True)
            shutil.rmtree(source_dir + "-work", ignore_errors=True)
        if error_text:
            steps.append(f"failed: {error_text}")
        detail = "; ".join(steps)
        if run_id is not None:
            self.store.finish_run(
                run_id, "success" if not error_text else "failed", detail[:1000]
            )
        else:
            print(f"[ghtea] dry-run aborted: {detail}", flush=True)
        self.current_repo = None
        return {
            "ok": not error_text,
            "probe": probe_full,
            "probe_deleted": probe_deleted,
            "steps": steps,
            "error": error_text or None,
        }

    def _make_synthetic_source(self, bare_dir):
        work = bare_dir + "-work"
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(bare_dir, ignore_errors=True)
        os.makedirs(work)
        env = dict(os.environ)
        env.update(
            {
                "GIT_AUTHOR_NAME": "ghtea dry-run",
                "GIT_AUTHOR_EMAIL": "ghtea@localhost",
                "GIT_COMMITTER_NAME": "ghtea dry-run",
                "GIT_COMMITTER_EMAIL": "ghtea@localhost",
            }
        )

        def run(args, cwd=None):
            try:
                subprocess.run(
                    [self.git_bin, "-c", "protocol.file.allow=always", *args],
                    cwd=cwd,
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=self.op_timeout,
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
                raise GitError(f"could not create synthetic source repo ({exc})") from None

        run(["init", "-b", "main"], cwd=work)
        with open(os.path.join(work, "README.md"), "w") as fh:
            fh.write("# ghtea dry-run probe source\n")
        run(["add", "."], cwd=work)
        run(["commit", "-m", "ghtea dry-run probe source"], cwd=work)
        run(["clone", "--bare", work, bare_dir])
        shutil.rmtree(work, ignore_errors=True)

    def _sync_one(
        self,
        repo,
        gitea,
        owner,
        github_token,
        gitea_username,
        clone_dir,
        secrets,
        *,
        force=False,
    ):
        name = repo["name"]
        full_name = repo["full_name"]
        exists = gitea.repo_exists(owner, name)
        created = False
        if not exists:
            gitea.create_repo(
                name,
                private=bool(repo.get("private")),
                description=f"Mirrored from GitHub by ghtea: {repo['full_name']}",
                owner=owner,
            )
            created = True
        if self.push_url_override:
            push_url = self.push_url_override(owner, name)
        else:
            push_url = gitea.push_url(owner, name)

        # Fingerprint the source refs first: one cheap ls-remote instead of a
        # full mirror clone. When the fingerprint matches the last successful
        # sync and the target still carries the same refs, there is nothing
        # to transfer.
        source_hash, source_head = self._refs_fingerprint(
            repo["clone_url"],
            username="x-access-token",
            password=github_token,
            secrets=secrets,
        )
        if not force and not created:
            state = self.store.get_sync_state(full_name)
            if (
                state
                and state.get("target_owner") == owner
                and state.get("source_refs_hash") == source_hash
            ):
                target_hash, _ = self._refs_fingerprint(
                    push_url,
                    username=gitea_username,
                    password=gitea.token,
                    secrets=secrets,
                )
                if target_hash == source_hash:
                    self.store.touch_sync_state(full_name)
                    short = (source_head or state.get("source_head") or "")[:7]
                    suffix = f" at {short}" if short else ""
                    return (
                        f"already up to date{suffix} - skipped {owner}/{name}",
                        True,
                    )

        os.makedirs(self.tmp_root, exist_ok=True)
        self._git(
            ["clone", "--mirror", repo["clone_url"], clone_dir],
            username="x-access-token",
            password=github_token,
            secrets=secrets,
        )
        self._git(
            ["-C", clone_dir, "push", "--mirror", push_url],
            username=gitea_username,
            password=gitea.token,
            secrets=secrets,
        )
        # Record only after a successful push, so a failed transfer is retried
        # on the next run instead of being skipped as unchanged.
        self.store.record_sync_state(
            full_name,
            owner=owner,
            refs_hash=source_hash,
            head_sha=source_head,
            source_pushed_at=repo.get("pushed_at", ""),
        )
        action = "created and synced" if created else "updated"
        return f"{action} {owner}/{name}", False

    def _refs_fingerprint(self, url, *, username, password, secrets):
        output = self._git(
            ["ls-remote", url],
            username=username,
            password=password,
            secrets=secrets,
        )
        return refs_digest(output)

    def _git(self, args, *, username, password, secrets):
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GHTEA_GIT_USERNAME"] = username
        env["GHTEA_GIT_PASSWORD"] = password
        cmd = [
            self.git_bin,
            "-c", f"credential.helper={_HELPER}",
            "-c", "protocol.file.allow=always",
            *args,
        ]
        verb = "push" if "push" in args else args[0]
        try:
            proc = subprocess.run(
                cmd,
                env=env,
                capture_output=True,
                text=True,
                timeout=self.op_timeout,
            )
        except subprocess.TimeoutExpired:
            raise GitError(f"git {verb} timed out after {self.op_timeout}s") from None
        except OSError as exc:
            raise GitError(f"could not run git ({exc})") from None
        if proc.returncode != 0:
            tail = redact((proc.stderr or proc.stdout or "").strip(), secrets)
            raise GitError(f"git {verb} failed: {tail[-800:]}")
        return proc.stdout
