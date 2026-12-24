---
id: "1"
slug: 00002-us-1-add-spec-memo-app-to-umbrel-jone-c
title: "Add spec-memo app to umbrel-jone community store (image + Umbrel package plan)"
source: github
sourceIssue: 1
sourceRepo: jpolvora/umbrel-community-app-store
sourceUrl: https://github.com/jpolvora/umbrel-community-app-store/issues/1
type: feature
priority: medium
status: draft
specDate: 2026-12-24
---

# Add spec-memo app to umbrel-jone community store (image + Umbrel package plan)

Goal: add `jpolvora/spec-memo` to the `umbrel-jone` community app store as a thin Umbrel package backed by a public multi-arch image published from the upstream `jpolvora/spec-memo` repository, so the app opens its status monitor through Umbrel at port `3563` and exposes its MCP SSE endpoint on host port `3123`.

Why: spec-memo currently runs as native systemd user services on this Umbrel host. Installing it through the custom store gives Umbrel-managed lifecycle, consistent app data persistence under `${APP_DATA_DIR}`, and an installable package for the maintainer's custom store while keeping the upstream source and container image release in the upstream repository.

User-visible change: the `umbrel-jone` custom store gains an app named `spec-memo` with package ID `umbrel-jone-spec-memo`. Opening the app from Umbrel loads the status monitor through `app_proxy` on port `3563`; Umbrel's per-install deterministic password is wired to `SPEC_MEMO_AUTH_TOKEN` for status login and MCP bearer authentication; external MCP clients keep using `http://<umbrel-host>:3123/sse`; vault data lives under `${APP_DATA_DIR}/data/spec-memo`.

Scope: publish the multi-arch image and workflow from `jpolvora/spec-memo` at version `0.38.1`, add the thin Umbrel package in this repository, document it in `README.md` and `CHANGELOG.md`, validate it against a copied vault, and perform a separately confirmed cutover from the native systemd services with a rollback path.

Out of scope: Canvas in the Umbrel package, preserving the old host bearer token, changes to the spec-memo data model or source behavior beyond containerization, edits to existing store apps, and unrelated host services or devices.

Human-owned decisions: the maintainer confirmed preserving host port `3123` for MCP SSE, deferring Canvas, using Umbrel's built-in per-install `APP_PASSWORD` token feature, and keeping Umbrel `app_proxy` authentication at its defaults. Cutover away from the native systemd services requires separate explicit confirmation after validation.

Current state: the store ID is `umbrel-jone` so every app ID must start with `umbrel-jone-`; existing app ports are `3560` (Terminal), `3561` (Portainer Agent), and `3562` (ghtea), leaving `3563` free. Existing packages use a manifest, `docker-compose.yml` with a pinned `tag@sha256:<digest>` image, and a `${APP_DATA_DIR}/data/...` bind mount. `jpolvora/spec-memo` is at version `0.38.1` commit `a8b2208`, requires Node `>=22` with native `better-sqlite3`, and currently has no Dockerfile, no image publish workflow, and no git tags. The host runs native `spec-memo.service` on `3123`/`3124` and `spec-memo-canvas.service` on `4100`, with vault `/home/umbrel/.spec-memo`, token env file `/home/umbrel/.config/spec-memo/sse-token.env`, and Umbrel app data root `/home/umbrel/umbrel/app-data`.

## Implementation Plan

### Prior Work Sweep

Reviewed GitHub issue #1, the existing `umbrel-jone-ghtea` package and image workflow pattern, the local `spec-memo` checkout at `/home/umbrel/source/spec-memo`, and the native systemd units. No existing specification or package covers `umbrel-jone-spec-memo`.

### Steps

1. In `jpolvora/spec-memo`, add a multi-stage `Dockerfile` and `.dockerignore` that build `dist/` and native `better-sqlite3` per architecture, include runtime `git` and CA certificates, run as UID/GID `1000:1000`, expect the vault at `/data`, and default to `node /app/dist/cli.js serve --sse --host 0.0.0.0 --port 3123 --status-port 3124`; do not vendor upstream source into this store.
   Done when: the image builds for both platforms and the default container command starts both services with no baked-in secret.
2. In `jpolvora/spec-memo`, add `.github/workflows/publish-image.yml` triggered by `v*.*.*` tags and manual version input, validate the tag against `package.json`, and publish public `ghcr.io/jpolvora/spec-memo:<version>` for `linux/amd64` and `linux/arm64` while printing the multi-arch index digest; do not use a per-architecture digest.
   Done when: the workflow publishes `0.38.1`, `docker buildx imagetools inspect` shows both architectures, and anonymous pull succeeds.
3. In this repository, create `umbrel-jone-spec-memo/umbrel-app.yml`, `umbrel-jone-spec-memo/docker-compose.yml`, `umbrel-jone-spec-memo/icon.svg`, and `umbrel-jone-spec-memo/data/spec-memo/.gitkeep`; do not add a Canvas service, compose `build:`, port `4100` exposure, or `PROXY_AUTH_ADD: "false"`.
   Done when: the manifest and compose match the exact files and pinned image digest and package checks pass.
4. Update `README.md` and `CHANGELOG.md` with the app entry, install behavior, token usage, MCP endpoint, and Canvas deferral; do not modify existing app packages.
   Done when: documentation lists `umbrel-jone-spec-memo` and the new changelog entry is present.
5. Validate upstream with `npm ci`, `npm run build`, and tests; validate the package for pinned tag/digest, public pullability, no privileged mode or host socket, data mount under `${APP_DATA_DIR}/data/...`, and unique host ports `3563` and `3123`; do not cut over native services yet.
   Done when: all static checks pass and the app is tested through Umbrel with a copied vault using a temporary staging MCP port or stopped native services.
6. After explicit cutover confirmation, stop and disable native `spec-memo.service` and `spec-memo-canvas.service`, back up `/home/umbrel/.spec-memo` and `/home/umbrel/.config/spec-memo/sse-token.env`, install/start the app with final `3123:3123`, and copy a consistent stopped-writer vault snapshot into `/home/umbrel/umbrel/app-data/umbrel-jone-spec-memo/data/spec-memo` owned/writable by UID `1000`; do not delete original source, vault, or systemd unit files.
   Done when: status UI, token login, MCP SSE bearer auth, SQLite integrity, projects/records, logs, and resource usage are verified.
7. Update MCP client configs with the Umbrel-generated bearer token while keeping the endpoint `http://<umbrel-host>:3123/sse`; do not remove rollback artifacts until verification passes.
   Done when: clients authenticate to `3123` with the new token and the old originals remain preserved for rollback.
8. Document and verify rollback: stop/uninstall the app, copy app-data vault back to `/home/umbrel/.spec-memo` if new writes occurred, re-enable/start native services, and reuse the original token env; do not leave the host with both native and app deployments active.
   Done when: rollback procedure is documented and native service files remain intact and disabled during the app deployment.

Exact files and symbols: upstream `jpolvora/spec-memo` files `Dockerfile`, `.dockerignore`, `.github/workflows/publish-image.yml`; this repository files `umbrel-jone-spec-memo/umbrel-app.yml`, `umbrel-jone-spec-memo/docker-compose.yml`, `umbrel-jone-spec-memo/icon.svg`, `umbrel-jone-spec-memo/data/spec-memo/.gitkeep`, `README.md`, `CHANGELOG.md`; compose services `app_proxy` and `server`; env vars `SPEC_MEMO_ROOT`, `SPEC_MEMO_AUTH_TOKEN`, `APP_PASSWORD`, `APP_HOST`, `APP_PORT`.

### Acceptance Criteria

- AC1: The upstream `jpolvora/spec-memo` repository shall include a multi-stage Dockerfile that builds `dist` and the native `better-sqlite3` binding per target platform and runs as UID/GID `1000` with vault data at `/data`.
- AC2: The runtime image shall include `git` and CA certificates and start the MCP SSE server on port `3123` with the status monitor companion on port `3124` without baked-in secrets.
- AC3: When the publish workflow runs for a version tag or manual version input, the system shall publish the public multi-arch image `ghcr.io/jpolvora/spec-memo:<version>` for `linux/amd64` and `linux/arm64` and emit its index digest.
- AC4: When the publish workflow is triggered, the system shall verify that the requested image version matches `package.json` before pushing the image.
- AC5: The `umbrel-jone-spec-memo` package shall define `app_proxy` with `APP_HOST` `umbrel-jone-spec-memo_server_1` and `APP_PORT` `3124` and a `server` service using the pinned image `ghcr.io/jpolvora/spec-memo:0.38.1@sha256:<multi-arch-digest>`.
- AC6: The `server` service shall map host port `3123` to container port `3123`, mount `${APP_DATA_DIR}/data/spec-memo` at `/data`, and set `SPEC_MEMO_ROOT` to `/data` and `SPEC_MEMO_AUTH_TOKEN` to `${APP_PASSWORD}`.
- AC7: The `server` service shall define a healthcheck against the unauthenticated status monitor `/health` endpoint on internal port `3124`.
- AC8: The package shall omit a Canvas service and compose `build:` blocks, leave port `4100` unpublished, and keep Umbrel `app_proxy` authentication enabled by default.
- AC9: The `umbrel-app.yml` manifest shall declare `manifestVersion: 1`, `id: umbrel-jone-spec-memo`, `storage.dataRoot: data`, `category: developer`, `name: spec-memo`, `version: "0.38.1"`, `port: 3563`, `path: ""`, `gallery: []`, `deterministicPassword: true`, and empty `defaultUsername` and `defaultPassword`.
- AC10: The manifest shall set upstream metadata `developer: jpolvora`, `website: https://jpolvora.github.io/spec-memo`, `repo: https://github.com/jpolvora/spec-memo`, `support: https://github.com/jpolvora/spec-memo/issues`, and the store icon URL for `umbrel-jone-spec-memo`.
- AC11: The package shall include `data/spec-memo/.gitkeep` and document the app in `README.md` and `CHANGELOG.md`.
- AC12: When the Umbrel app is opened, the `app_proxy` shall serve the status monitor on port `3563` and accept the Umbrel-generated `APP_PASSWORD` token at the status login page.
- AC13: When an MCP client connects to host port `3123`, the MCP SSE service shall require the `SPEC_MEMO_AUTH_TOKEN` bearer token and reject missing or invalid credentials with HTTP `401`.
- AC14: While the app container is restarted, the system shall preserve vault projects, records, SQLite data, and configuration files under `${APP_DATA_DIR}/data/spec-memo` writable by UID `1000`.
- AC15: When cutover is authorized, the system shall stop and disable native `spec-memo.service` and `spec-memo-canvas.service`, back up the existing vault and token env file, copy a consistent vault snapshot into app data, and preserve originals for rollback.
- AC16: If a health check or cutover verification fails, then the system shall support rollback by stopping the app, restoring new writes to `/home/umbrel/.spec-memo` when present, and re-enabling native services with the original token env.

## Invariants & Edge Cases

- Producers: the upstream `jpolvora/spec-memo` repository produces the multi-arch image and digest; this repository produces `umbrel-jone-spec-memo/umbrel-app.yml`, `umbrel-jone-spec-memo/docker-compose.yml`, `umbrel-jone-spec-memo/icon.svg`, and `umbrel-jone-spec-memo/data/spec-memo/.gitkeep`, which own metadata, proxy routing, ports, and the vault bind mount.
- Consumers: Umbrel's app manager reads the manifest and compose, `app_proxy` routes browser traffic to internal port `3124`, external MCP clients use host port `3123` with bearer auth, and the container writes vault state under `/data`.
- Ordering keys: n/a because no ordered selection keys or sequence fields are introduced; host ports `3563` and `3123` must remain unique and healthchecks must wait on internal `/health`.
- Legacy data: `/home/umbrel/.spec-memo` contains legacy on-disk state including `config.json`, `memo.sqlite`, WAL/SHM files, `projects/`, and `telemetry/`; snapshot it only after writers stop, preserve UID `1000` ownership, and retain untouched rollback copy plus `/home/umbrel/.config/spec-memo/sse-token.env`.
- Multi-attempt and failure-after-success sequences: retries for a failed side-by-side test, port conflict on `3123`, interrupted copy, or partial cutover require checking container state, freeing host ports, and re-copying from a stopped-writer backup without overwriting the original backup or creating duplicate installs.

### Negative scenarios

- Missing or invalid bearer token on host port `3123` returns HTTP `401` and logs sanitized auth failures without exposing secrets.
- A GHCR image missing either architecture, a private package, or a digest mismatch fails image inspection or Umbrel pull.
- A running native `spec-memo.service` causing a `3123` bind conflict fails the app start until native services stop or staging uses `3564:3123`.
- Copying `/home/umbrel/.spec-memo` while SQLite writers are active yields a partial or inconsistent WAL snapshot and is rejected by the stopped-writer backup gate.
- An Umbrel UI that does not display `APP_PASSWORD` with empty `defaultUsername` fails status login verification and requires the documented minimal manifest workaround before release.
- Rollback invoked after new app writes without copying app-data vault back loses post-cutover changes and must be prevented by the documented rollback procedure.

### Validation commands

- `node .agents/skills/sdw-spec/scripts/validate_spec.cjs --mode=authoring .sdw/specs/00002-us-1-add-spec-memo-app-to-umbrel-jone-c.md`
- `node .agents/skills/sdw-spec/scripts/sdw_spec.cjs sync`
- `node .agents/skills/sdw-config/scripts/sdw_config.cjs check`
- `cd /home/umbrel/source/spec-memo && npm ci && npm run build && npm test`
- `docker buildx imagetools inspect ghcr.io/jpolvora/spec-memo:0.38.1`
- `curl -fsS http://127.0.0.1:3124/health`
- `curl -s -o /dev/null -w "%{http_code}" -H "Authorization: Bearer $SPEC_MEMO_AUTH_TOKEN" http://127.0.0.1:3123/health`

## Out of Scope

| Feature | Reason |
|---------|--------|
| Canvas service and port `4100` exposure | Deferred by maintainer decision |
| Preserving the old host bearer token | Umbrel `APP_PASSWORD` chosen as native per-install token |
| spec-memo data model/schema or source behavior changes beyond containerization | Outside packaging scope |
| Modifying existing store packages | Unrelated to spec-memo |
| Unrelated host services or devices | Outside this host app migration |

## Assumptions & Open Questions

| Assumption | Chosen default | Rationale | Confirmed |
|------------|----------------|-----------|-----------|
| Image build location | Upstream `jpolvora/spec-memo` repo publishes GHCR image | Keep source of truth upstream and package only in store | Yes |
| MCP host port | Preserve `3123:3123` | Existing clients keep a stable endpoint | Yes |
| Canvas | Deferred with no service or `4100` mapping | Maintainer decision | Yes |
| Token | Wire Umbrel `APP_PASSWORD` to `SPEC_MEMO_AUTH_TOKEN` | Use Umbrel native per-install token display | Yes |
| App proxy auth | Keep Umbrel defaults | Preserve platform authentication baseline | Yes |
| First image release | Version `0.38.1` with tag `v0.38.1` | Matches upstream `package.json` version | Yes |
| Cutover timing | Separate explicit confirmation after validation | Avoid replacing running native services prematurely | Yes |

## Definition of Ready (DoR)

| Readiness Item | Requirement | Verification Method |
|----------------|-------------|---------------------|
| Specification schema | YAML frontmatter, dual-layer sections, and EARS acceptance criteria validate | Run `node .agents/skills/sdw-spec/scripts/validate_spec.cjs --mode=authoring .sdw/specs/00002-us-1-add-spec-memo-app-to-umbrel-jone-c.md` |
| Existing conventions reviewed | Store manifest/compose conventions and upstream spec-memo build/runtime constraints inspected | Inspect `umbrel-jone-ghtea` package and `/home/umbrel/source/spec-memo` |
| Image publish path | Upstream repo can build and publish public multi-arch GHCR image | GitHub Actions run and `docker buildx imagetools inspect` |
| Host cutover and rollback | Native services, vault path, token env, backup, and rollback steps documented | Host inspection and explicit maintainer confirmation before cutover |

## Validation & Observation Notes

### Telemetry & Observable Signals

- container healthcheck status from internal `http://127.0.0.1:3124/health`
- status monitor login and MCP SSE responses with bearer token on host port `3123`
- GHCR multi-arch image inspection and anonymous pull result
- container logs, port bindings, UID `1000` file ownership, and SQLite integrity after restart

### Negative & Failing Test Scenarios

- unauthenticated `GET /sse` or `/message` returns `401`
- invalid image digest, missing architecture, or private GHCR package fails install
- host port `3123` conflict with native service fails container start
- vault copy with active SQLite writer is rejected until services stop
- missing Umbrel app password display blocks status login verification

## Memory Reconciliation

- Consulted: `node .agents/skills/sdw-memory/scripts/sdw_memory.cjs query "spec-memo Umbrel community app package manifest compose image publish" --backend auto` returned 0 hints with memory backends consult-skipped/empty; reviewed issue #1, `umbrel-jone-ghtea` conventions, and upstream `/home/umbrel/source/spec-memo`.
- Fixed by this spec: n/a because this specification records planning and packaging requirements rather than fixing an implementation defect.
- Not fixed: n/a because no prior defect is being repaired and implementation is not authorized by this specification.
