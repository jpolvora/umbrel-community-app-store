# umbrel-jone Community App Store

A community app store for [umbrelOS](https://umbrel.com). Add this repository as a
community app store to install the apps below.

Store URL: `https://github.com/jpolvora/umbrel-community-app-store`

## Apps

| App | ID | Description |
| --- | --- | --- |
| Terminal | `umbrel-jone-terminal` | Password-protected browser terminal with full access to the Umbrel host as the `umbrel` user. |
| Portainer Agent | `umbrel-jone-portainer-agent` | Connects the Portainer app to the Umbrel host Docker engine over Umbrel's internal Docker network. |
| ghtea | `umbrel-jone-ghtea` | Syncs selected GitHub repositories into a Gitea instance, manually or on a cron schedule. |

## Install

1. Open the App Store on your Umbrel.
2. Choose **Add Community App Store** (under the App Store menu).
3. Paste the store URL above and confirm.
4. Install the app you need (**Terminal**, **Portainer Agent**, or **ghtea**)
   from the umbrel-jone App Store.

**Portainer Agent** requires the **Portainer** app. Install Portainer first, then
install **Portainer Agent** and connect it in Portainer as a Docker Standalone
Agent environment at `portainer-agent:9001`.

## Terminal security warning

Terminal is a host administration tool, not a sandbox. It runs with host access
by design and opens a shell as the `umbrel` user, which can read and change the
live Umbrel install, app data, and Docker configuration.

Terminal requires its own per-install password. Umbrel generates the password
and shows it on the Terminal app page; sign in with username `umbrel` and that
password when the browser prompts. Terminal checks the password itself and does
not use the Umbrel login redirect, so the app also opens cleanly through
Tailscale HTTPS or another reverse proxy.

- Keep Umbrel login and 2FA enabled for the rest of your device.
- Do not expose the app through a public route or port forward.
- Only install it if you need host-level command-line access and trust everyone
  who has the Terminal password.

## Portainer Agent security warning

Portainer Agent gives Portainer full control of the host Docker daemon, which is
effectively root access to your Umbrel. Anyone who can use the Portainer
environment can start, stop, or delete containers and mount host paths.

The agent is attached only to Umbrel's internal Docker network; port 9001 is not
published on your LAN. Connect to it from Portainer at `portainer-agent:9001`.

- Keep Portainer behind Umbrel login and 2FA.
- Do not port-forward Portainer or expose the agent to the internet.
- Only install it if you need host-level Docker management and trust everyone
  who can access Portainer.

## ghtea

ghtea mirrors selected GitHub repositories into a Gitea instance. Open the
app, save a GitHub token, configure the Gitea target (URL, owner, API token),
tick the repositories to sync, then sync manually or enable the built-in
cron schedule (for example daily at 04:00). Missing target repositories are
created on Gitea; existing ones are updated. Repositories whose source refs
did not change since the last successful sync are skipped without cloning,
so scheduled runs only transfer recent updates (use Force re-push to
override).

**Safety warning:** sync force-updates the Gitea target (`git push --mirror`):
commits that exist only on the Gitea side are overwritten. Deselecting a
repository never deletes its target. Git LFS objects are not transferred in
v1. Tokens are stored only in the app's data folder and the UI sits behind
your Umbrel login — keep login and 2FA enabled.

The app image (`ghcr.io/jpolvora/ghtea`) is built multi-arch by the
`ghtea-image` GitHub Actions workflow in this repo; see
`umbrel-jone-ghtea/app/README.md` for the publish steps.

## Repository layout

Each top-level directory is one app package and contains an `umbrel-app.yml`
manifest plus a `docker-compose.yml`.

- `umbrel-app-store.yml` — community app store metadata. The store ID is
  `umbrel-jone`, so every app ID starts with `umbrel-jone-`.
- `umbrel-jone-terminal/` — the Terminal app package.
- `umbrel-jone-portainer-agent/` — the Portainer Agent app package.
- `umbrel-jone-ghtea/` — the ghtea GitHub-to-Gitea synchronizer app package
  (application source in `umbrel-jone-ghtea/app/`).

Packages in this store follow Umbrel's app packaging rules: pinned multi-arch
images, `app_proxy` routing, and declared, product-essential host access.
