# Changelog

### [2026-12-12 21:06] Agent: opencode
- **Prompt**: Create ghtea GitHub-to-Gitea synchronizer Umbrel app with scheduler; install SDW skills from jpolvora/spec-driven-workflow into this store for spec-driven development
- **Done**: Installed 15 sdw-* skills + ws-memo project-locally, initialized .sdw, authored spec 00001 (14 EARS ACs, validated), implemented Python-stdlib ghtea app (GitHub/Gitea config UI, repo selection, push --mirror sync with create-if-missing, cron scheduler, health/widget endpoints), 32 unit/integration tests passing, packaged umbrel-jone-ghtea (port 3562) with GHCR multi-arch workflow
- **Result**: App + package staged in repo; AC1-AC13 verified by tests, AC14 pending GHCR publish (placeholder digest in compose until first CI run). Nothing pushed.
