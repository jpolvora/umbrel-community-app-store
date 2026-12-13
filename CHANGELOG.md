# Changelog

### [2026-12-13 01:57] Agent: opencode
- **Prompt**: Improve ghtea repo selection UI (search/order, explicit save), add dry-run test sync, fix first-sync Gitea 404; add versioning so Umbrel shows update available; installed ghtea on this host and configured GitHub (gh) + Gitea (admin CLI) tokens without exposing them
- **Done**: Repo picker now searches name/description/language, sorts by last-updated (default newest) or name, filters selected-only, and saves selection only via Save button with Reload to discard; POST /api/test/sync dry-run clones a repo to a temporary Gitea probe repo, verifies, then deletes it; create_repo fixed to real Gitea endpoints (/user/repos, /orgs/{org}/repos, /admin/users/{user}/repos); cut a 1.1.0 release following Terminal/Portainer versioning pattern (manifest version == image tag, folded releaseNotes): bump commit 611a50f, tag ghtea-v1.1.0, ghtea-image workflow published multi-arch ghcr.io/jpolvora/ghtea:1.1.0 (amd64+arm64), digest sha256:32192325 pinned; 40 unit/integration tests passing; on this host the picker update was deployed via a host-local bind mount until 1.1.0, and tea 0.16.0 installed to ~/.local/bin (no login stored)
- **Result**: umbrel-jone-ghtea 1.1.0 available as an update in the umbrel-jone community store on this host (installed 1.0.1 -> updateAvailable); clicking Update replaces the bind-mount deployment with the pinned image. Remaining user step: click Update in Umbrel, Refresh from GitHub in ghtea to populate descriptions/languages, then run Test sync (dry-run) before a real sync

### [2026-12-12 21:15] Agent: opencode
- **Prompt**: Publish ghtea image and pin digest so umbrel-jone-ghtea installs from the community store like the other apps (code + service in repo)
- **Done**: Pushed master and tag ghtea-v1.0.0 to GitHub and Gitea; ghtea-image workflow published multi-arch ghcr.io/jpolvora/ghtea:1.0.0 (amd64+arm64); GHCR package made public (anonymous pull verified); digest sha256:79fde141 pinned in umbrel-jone-ghtea/docker-compose.yml; ARM64 smoke container reached healthy on tvbox via Portainer then was fully removed
- **Result**: umbrel-jone-ghtea installable from the umbrel-jone community store like Terminal/Portainer Agent; spec 00001 marked implemented. Remaining on-device step: Install in Umbrel UI, then enter GitHub/Gitea tokens in the app UI

### [2026-12-12 21:06] Agent: opencode
- **Prompt**: Create ghtea GitHub-to-Gitea synchronizer Umbrel app with scheduler; install SDW skills from jpolvora/spec-driven-workflow into this store for spec-driven development
- **Done**: Installed 15 sdw-* skills + ws-memo project-locally, initialized .sdw, authored spec 00001 (14 EARS ACs, validated), implemented Python-stdlib ghtea app (GitHub/Gitea config UI, repo selection, push --mirror sync with create-if-missing, cron scheduler, health/widget endpoints), 32 unit/integration tests passing, packaged umbrel-jone-ghtea (port 3562) with GHCR multi-arch workflow
- **Result**: App + package staged in repo; AC1-AC13 verified by tests, AC14 pending GHCR publish (placeholder digest in compose until first CI run). Nothing pushed.
