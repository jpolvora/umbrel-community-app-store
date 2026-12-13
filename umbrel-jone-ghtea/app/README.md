# ghtea — GitHub to Gitea synchronizer

ghtea mirrors selected GitHub repositories into a self-hosted Gitea instance.
The single-page UI walks through: (1) save a GitHub token, (2) configure the
Gitea target (base URL, owner, API token), (3) tick the repositories to sync,
(4) optionally enable a cron schedule (e.g. `0 4 * * *` for daily 04:00).

Each sync checks whether the target repository exists on Gitea, creates it via
the Gitea API when missing, then fingerprints the source refs with
`git ls-remote`. Repositories whose refs match the last successful sync (and
whose target still carries the same refs) are skipped without cloning.
Changed repositories are bare-cloned (`git clone --mirror`) and force-updated
with `git push --mirror`; the successful ref fingerprint is stored per
repository in `<DATA_DIR>/ghtea.sqlite3`.

Use the **Force re-push** checkbox (or `{"force": true}` on `POST /api/sync`)
to ignore the stored fingerprint and re-clone/re-push every selected
repository, for example after repairing a target manually.

> **Safety:** the forced push overwrites commits that exist only on the Gitea
> target. Deselecting a repository stops future syncs; it never deletes the
> target. Git LFS objects are not transferred in v1.

## Run outside Umbrel

```sh
cd umbrel-jone-ghtea/app
docker compose up --build        # http://localhost:8080, data in ./data
```

Or without Docker (needs `git` on PATH):

```sh
DATA_DIR=./data python3 server.py
```

## Configuration

All product configuration happens in the UI and is stored in
`<DATA_DIR>/ghtea.sqlite3` (tokens included; the config API never returns
them). Deployment-time environment variables:

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATA_DIR` | `/data` | SQLite database + temp clones |
| `HOST` / `PORT` | `0.0.0.0` / `8080` | Listen address (Umbrel `app_proxy` uses 8080) |
| `TZ` | container default (UTC) | Scheduler local time |
| `GHTEA_GITHUB_API_BASE` | `https://api.github.com` | GitHub API base (tests / GHES) |
| `GHTEA_OP_TIMEOUT` | `900` | Per-repository git operation timeout (seconds) |
| `GIT_BIN` | `git` | Git executable |

GitHub tokens: fine-grained tokens need repository access plus Contents
read; classic tokens need the `repo` scope. Gitea tokens: user settings →
Applications → Generate New Token.

## Tests

```sh
python3 -m unittest discover -s umbrel-jone-ghtea/app/tests
# from this directory: python3 -m unittest discover -s tests
```

The suite uses mock GitHub/Gitea HTTP servers and local bare git
repositories — no real tokens or network needed.

## Publishing the Umbrel image

The Umbrel package (`../docker-compose.yml`) runs the pinned multi-arch
image `ghcr.io/jpolvora/ghtea:1.2.0`. Publish it with GitHub Actions:

1. Push a tag `ghtea-v1.2.0` (or run the **Publish ghtea image** workflow
   manually with a version input). CI builds `linux/amd64` + `linux/arm64`
   from this directory's `Dockerfile` and pushes to GHCR.
2. On the GHCR package page, set visibility to **Public** so Umbrel devices
   can pull without credentials (first publish may default to private).
3. Copy the multi-arch index digest printed by the workflow run into
   `../docker-compose.yml`, keeping the `:1.2.0` tag in sync with
   `umbrel-app.yml`'s `version`. (Done for 1.2.0: digest
   `sha256:5ead918d…49ec71c`, published from tag `ghtea-v1.2.0`. Previous
   1.1.0 digest was `sha256:32192325…131665`.)
4. Bump `version` here + in `umbrel-app.yml` together for the next release
   and repeat steps 1–3.
