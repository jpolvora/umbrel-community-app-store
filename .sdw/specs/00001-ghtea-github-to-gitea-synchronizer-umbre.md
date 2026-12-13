---
id: null
slug: 00001-ghtea-github-to-gitea-synchronizer-umbre
title: "ghtea GitHub to Gitea synchronizer Umbrel app"
source: local
type: feature
status: implemented
specDate: 2026-12-13
---
# Specification — ghtea GitHub to Gitea synchronizer Umbrel app

## Description

ghtea is a new app in the `umbrel-jone` community app store (package `umbrel-jone-ghtea`) that keeps selected GitHub repositories mirrored into a self-hosted Gitea instance. The administrator opens the app UI (served through Umbrel `app_proxy`), enters a GitHub personal access token for the source account, enters the Gitea target instance URL with its API token and owning username/organization, ticks the GitHub repositories that should be synced, and either presses **Sync now** or lets the built-in scheduler sync on a configurable cron schedule (for example daily at 04:00).

Every sync first checks whether the target repository already exists on Gitea. A missing target is created through the Gitea API; an existing target is updated in place. Sync uses a bare `git clone --mirror` from GitHub followed by a forced `git push --mirror` to Gitea, so branches, tags, and other refs replicate exactly and target repositories remain normal, editable Gitea repositories. A cheap `git ls-remote` ref fingerprint recorded after each successful push lets later runs skip repositories whose source has not changed, and a matching target fingerprint confirms the mirror is still intact.

Boundaries: v1 covers exactly one GitHub account and one Gitea target, code refs only (no issues/PRs/releases/wiki), and no Git LFS object transfer. Tokens are personal access tokens entered in the UI; there is no OAuth flow. Normal setup must never require SSH, compose edits, or log reading.

### Design Intent

Greenfield app; no upstream synchronizer image exists, so the app is developed in this repo under `umbrel-jone-ghtea/app/` and published as a custom multi-arch GHCR image. The `git push --mirror` engine was chosen over the Gitea mirror/migrate API during grilling because it satisfies the "check if the target exists, and update it" requirement for pre-existing normal repositories (the Gitea mirror API can only update repositories that are already mirrors), and because synced repositories stay editable on the target. The trade-off is a forced update: target-only commits are overwritten on sync, which the UI and manifest must warn about.

The runtime is a single Python 3 standard-library container (`http.server`, `sqlite3`, `urllib`) plus the `git` CLI — zero pip dependencies, small enough for Raspberry Pi-class Umbrel devices, testable on a plain dev host without Docker. The Umbrel package follows the store's existing templates (`umbrel-jone-terminal`, `umbrel-jone-portainer-agent`): `app_proxy` routing, `storage.dataRoot: data`, pinned multi-arch image, next free store port (3562).

## Acceptance Criteria

- AC1: The system shall persist the GitHub configuration and the Gitea configuration, including tokens, in a SQLite database under the configured data directory across restarts.
- AC2: If any configuration read response is generated, then the system shall omit full token values from that response.
- AC3: When the administrator tests the GitHub connection, the system shall verify the token against the GitHub `GET /user` endpoint and report the authenticated login or the failure reason.
- AC4: When the administrator tests the Gitea connection, the system shall verify the token against the authenticated Gitea user endpoint and report the authenticated username or the failure reason.
- AC5: When a GitHub token is configured and the repository list is requested, the system shall fetch every accessible repository through paginated `GET /user/repos` responses.
- AC6: When the administrator toggles a repository in the selection checklist, the system shall persist that repository selected state.
- AC7: When a sync runs for a selected repository whose target does not exist, the system shall create the target repository through the Gitea API before pushing.
- AC8: When a sync runs for a selected repository whose target exists and whose refs changed since the last successful sync (or a force sync is requested), the system shall update that target with a forced `git push --mirror` of all refs.
- AC9: If cloning, target creation, or pushing fails for one repository during a multi-repository sync, then the system shall record that repository run as failed with a sanitized error and continue with the remaining repositories.
- AC10: While a sync run is active, the system shall reject additional sync requests with HTTP 409.
- AC11: When the scheduler is enabled, the system shall start a sync of all selected repositories at each time matching the saved cron expression in container local time.
- AC12: The system shall serve a single-page UI at the app root with GitHub source, Gitea target, repository selection, schedule, and sync history sections.
- AC13: The system shall expose `GET /healthz` and a widget status endpoint reporting the selected-repository count, the last sync result, and the next scheduled run.
- AC14: The system shall ship as Umbrel package `umbrel-jone-ghtea` on port 3562 running the pinned multi-arch `ghcr.io/jpolvora/ghtea:1.2.0` image with data persisted under `${APP_DATA_DIR}/data/ghtea`.
- AC15: If a selected repository's source ref fingerprint equals the fingerprint recorded from its last successful sync and the target still advertises the same refs, then the system shall skip the clone and push for that repository and record the run as an up-to-date skip.

## Notes

- **Stack:** Python 3 standard library only (`http.server.ThreadingHTTPServer`, `sqlite3`, `urllib.request`, `subprocess` for `git`). Custom Alpine image installs `git` via `apk`. No pip dependencies. Non-root user (uid 1000) in the image; server binds `0.0.0.0:${PORT}` (default 8080, the `app_proxy` `APP_PORT`).
- **Environment:** `DATA_DIR` (default `/data`), `HOST`/`PORT`, `TZ` (container local time for the scheduler; Umbrel containers default to UTC), `GHTEA_GITHUB_API_BASE` (default `https://api.github.com`; override exists for tests and future GitHub Enterprise use), `GIT_BIN` (default `git`).
- **Storage (`<DATA_DIR>/ghtea.sqlite3`):** `config(key, value)` for `github_token`, `gitea_base_url`, `gitea_token`, `gitea_owner`, `schedule_enabled`, `schedule_cron`; `selected_repos(full_name PRIMARY KEY, name, private, pushed_at, updated_at)`; `sync_runs(id, repo_full_name, trigger, status, started_at, finished_at, detail)`; `repo_sync_state(full_name PRIMARY KEY, target_owner, source_refs_hash, source_head, source_pushed_at, checked_at, synced_at)` records the source ref fingerprint mirrored by the last successful push. Keep at most the latest 200 run rows.
- **HTTP API (all JSON, state-changing requests require header `X-Ghtea: 1`):** `GET /healthz`; `GET /api/config` (tokens masked: `has_token` booleans only); `PUT /api/config/github` `{token}` | `PUT /api/config/gitea` `{base_url, token, owner}` (empty token keeps the stored value); `POST /api/test/github`; `POST /api/test/gitea`; `GET /api/repos` (cached GitHub list with `selected` flags, `?refresh=1` forces refetch); `PUT /api/repos/selection` `{selected: [full_name]}`; `POST /api/sync` `{repo?: full_name, force?: bool}` (one repository or all selected; `trigger=manual`; `force` bypasses the unchanged-skip check); `GET /api/runs?limit=N`; `PUT /api/schedule` `{enabled, cron}`; `GET /api/schedule` (includes computed `next_run`); `GET /api/widget`.
- **GitHub client:** `GET /user/repos?per_page=100&page=N` with `Authorization: Bearer <token>` until a short page arrives; fields used: `full_name`, `name`, `private`, `clone_url`, `pushed_at`, `html_url`. Test connection: `GET /user`.
- **Gitea client:** base URL normalized (trailing slash trimmed, `/api/v1` appended). Auth: `Authorization: token <token>`. Test connection: `GET /api/v1/user`. Existence: `GET /api/v1/repos/{owner}/{repo}` (`200` exists, `404` missing). Create: `POST /api/v1/repos` with `{name, private, description}` where `private` follows the source repository visibility at creation time.
- **Sync algorithm (sequential, single-flight, incremental):** acquire the run lock or return 409; for each repository: record a `running` row; ensure the target exists (create via API on 404); fingerprint the source refs with `git ls-remote` (SHA-256 over all advertised refs except symbolic `HEAD`); if the target existed, the repository was not newly created, force is off, and both the stored `source_refs_hash` and a fresh target fingerprint match the source, record an up-to-date skip without cloning. Otherwise bare-clone `--mirror` into `<DATA_DIR>/tmp/<name>`, `git push --mirror` to the Gitea HTTPS remote, store the source fingerprint in `repo_sync_state`, and delete the temp clone regardless of outcome. State is recorded only after a successful push, so failed or interrupted transfers retry on the next run. Record `success`/`failed` with duration in the detail. A failed repository never aborts the remaining repositories.
- **Credential handling:** git receives credentials through a credential-helper shell function reading `GHTEA_GIT_USERNAME`/`GHTEA_GIT_PASSWORD` from the environment — tokens never appear in argv, clone/push URLs, or logs. Every captured git/API error passes a redactor that strips stored token substrings before storage or display.
- **Safety copy:** docs and UI must state that sync force-updates the target (`push --mirror`): commits that exist only on the Gitea target are overwritten. Deselecting a repository never deletes its target.
- **Scheduler:** 5-field cron (`minute hour day-of-month month day-of-week`) supporting `*`, lists, ranges, and steps; presets fill the expression (Manual = disabled, Daily 04:00 = `0 4 * * *`, Weekly Monday 04:00, Hourly). Invalid expressions are rejected with HTTP 400 at save time. A background thread evaluates every 20 seconds in container local time and fires at most once per matching minute; scheduler runs use the same single-flight lock as manual runs.
- **Umbrel package:** `umbrel-app.yml` (`id: umbrel-jone-ghtea`, `manifestVersion: 1`, `storage.dataRoot: data`, `category: developer`, `port: 3562`, `path: ""`, no dependencies, no `deterministicPassword` — Umbrel `app_proxy` auth is the login; `defaultUsername`/`defaultPassword` empty), `docker-compose.yml` (`app_proxy` → `server` on 8080; `data/ghtea/.gitkeep` for the bind mount), `icon.svg`, plus a `ghtea-image` GitHub Actions workflow building multi-arch `ghcr.io/jpolvora/ghtea` from `umbrel-jone-ghtea/app/Dockerfile` and pushing on `ghtea-v*` tags. The compose image digest is filled in after the first CI publish.
- **Widget:** `widgets:` entry `status` (`three-stats`) backed by `GET /api/widget` (`server:8080/api/widget`): selected count, last sync status/time, next run.

## Out of Scope

| Feature | Reason |
|---------|--------|
| Multiple GitHub accounts or multiple Gitea targets | v1 scope decided in grilling; storage/UI designed so targets can be added later |
| Syncing issues, pull requests, releases, wiki, or labels | Request is repository code synchronization; Gitea cannot receive GitHub issues/PRs via git push |
| Git LFS object transfer | `git push --mirror` moves refs and reachable objects but not LFS storages; documented limitation for v1 |
| Deleting or renaming target repositories on deselect | Destructive and irreversible; deselection only stops future syncs |
| Two-way sync (Gitea back to GitHub) | Request is one-way GitHub → Gitea |
| OAuth/browser login flow for GitHub or Gitea | PAT/token entry in the UI fits LAN self-hosting without public redirect URIs |
| Per-repository target owner or name mapping | Same-name mapping under one configured owner is the v1 contract |

## Assumptions & Open Questions

| Assumption | Chosen default | Rationale | Confirmed |
|------------|----------------|-----------|-----------|
| Sync engine | Bare clone `--mirror` from GitHub, forced `push --mirror` to Gitea, create target via API when missing | Only engine that updates pre-existing normal Gitea repositories and keeps them editable | Yes |
| Account/target scope | One GitHub token account and one Gitea instance for v1 | Matches the request; simplest UI and storage | Yes |
| Target naming | Same repository name under the configured Gitea owner | Predictable mapping; no rename surprises | Yes |
| Target visibility | Follows the source repository `private` flag at creation; existing targets untouched | Avoids silently publishing private code or hiding public code | Yes |
| Scheduler semantics | 5-field cron in container local time; preset daily 04:00; disabled until the administrator enables it | Matches the requested "every day 04AM" example without surprise first runs | Yes |
| Authentication model | Personal access tokens entered in the UI for both services; Umbrel `app_proxy` auth protects the UI | No OAuth callback or public URL needed on a LAN device | Yes |
| Image publishing | GitHub Actions publishes multi-arch `ghcr.io/jpolvora/ghtea`; compose digest filled after first publish | Dev host has no Docker; SSH to the Umbrel (192.168.0.102) is SFTP-only, verified during grilling | No |

## Definition of Ready (DoR)

| Readiness Item | Requirement | Verification Method |
|----------------|-------------|---------------------|
| Specification schema | YAML frontmatter, section hierarchy, and EARS criteria valid | `sdw_spec.cjs validate --mode=authoring` exits 0 |
| External APIs verified | GitHub `/user` and paginated `/user/repos`; Gitea user, repo get/create semantics | Current docs checked via Context7 before authoring |
| Grilling decisions recorded | Engine, scope, naming, visibility, scheduler, and auth defaults settled with the maintainer | Assumptions table above; maintainer selected options in grilling round |
| Store template patterns | Package shape follows `umbrel-jone-terminal` and `umbrel-jone-portainer-agent` | Direct inspection of both packages and the store README |
| Test strategy | Mock GitHub/Gitea HTTP servers plus local bare git repositories; no real tokens needed | `python3 -m unittest discover` suite in `umbrel-jone-ghtea/app/tests` |
| SDW workspace health | Skills installed project-locally and `.sdw` initialized | `sdw_doctor.cjs check` PASS |

## Validation & Observation Notes

### Telemetry & Observable Signals

- `GET /healthz` returns status, version, and scheduler state without secrets.
- Sync history (`sync_runs`) records per-repository status, trigger (manual/schedule), timestamps, and sanitized error detail in the UI.
- Server logs record request outcomes and sync summaries only; tokens and credentialled URLs are never logged.
- The Umbrel home-screen widget shows selected count, last sync result, and next scheduled run at a glance.

### Negative & Failing Test Scenarios

- Invalid or expired GitHub token: repository listing and test-connection return an actionable error; the server stays up and stored configuration is unchanged.
- Gitea unreachable or wrong token: test-connection and sync creation report the failure per repository without crashing or corrupting selection state.
- Invalid cron expression at save time: rejected with HTTP 400 and the previous schedule remains active.
- Concurrent sync requests: the second request receives HTTP 409 while the first run finishes.
- Clone or push failure mid-run: the repository run is recorded as failed with a redacted error, its temp clone is removed, no sync fingerprint is stored, and later repositories still sync.
- Target refs changed directly on Gitea: the next sync detects the target fingerprint mismatch, re-pushes the mirror, and removes the drifted refs instead of skipping.
- Missing configuration: sync and listing requests return an actionable "configure GitHub/Gitea first" error instead of a stack trace.
