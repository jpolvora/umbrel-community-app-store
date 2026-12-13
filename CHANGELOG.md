# Changelog

### [2026-12-12 21:15] Agent: opencode
- **Prompt**: Publish ghtea image and pin digest so umbrel-jone-ghtea installs from the community store like the other apps (code + service in repo)
- **Done**: Pushed master and tag ghtea-v1.0.0 to GitHub and Gitea; ghtea-image workflow published multi-arch ghcr.io/jpolvora/ghtea:1.0.0 (amd64+arm64); GHCR package made public (anonymous pull verified); digest sha256:79fde141 pinned in umbrel-jone-ghtea/docker-compose.yml; ARM64 smoke container reached healthy on tvbox via Portainer then was fully removed
- **Result**: umbrel-jone-ghtea installable from the umbrel-jone community store like Terminal/Portainer Agent; spec 00001 marked implemented. Remaining on-device step: Install in Umbrel UI, then enter GitHub/Gitea tokens in the app UI

### [2026-12-12 21:06] Agent: opencode
- **Prompt**: Create ghtea GitHub-to-Gitea synchronizer Umbrel app with scheduler; install SDW skills from jpolvora/spec-driven-workflow into this store for spec-driven development
- **Done**: Installed 15 sdw-* skills + ws-memo project-locally, initialized .sdw, authored spec 00001 (14 EARS ACs, validated), implemented Python-stdlib ghtea app (GitHub/Gitea config UI, repo selection, push --mirror sync with create-if-missing, cron scheduler, health/widget endpoints), 32 unit/integration tests passing, packaged umbrel-jone-ghtea (port 3562) with GHCR multi-arch workflow
- **Result**: App + package staged in repo; AC1-AC13 verified by tests, AC14 pending GHCR publish (placeholder digest in compose until first CI run). Nothing pushed.
