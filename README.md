# umbrel-jone Community App Store

A community app store for [umbrelOS](https://umbrel.com). Add this repository as a
community app store to install the apps below.

Store URL: `https://github.com/jpolvora/umbrel-community-app-store`

## Apps

| App | ID | Description |
| --- | --- | --- |
| Terminal | `umbrel-jone-terminal` | Password-protected browser terminal with full access to the Umbrel host as the `umbrel` user. |

## Install

1. Open the App Store on your Umbrel.
2. Choose **Add Community App Store** (under the App Store menu).
3. Paste the store URL above and confirm.
4. Install **Terminal** from the umbrel-jone App Store.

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

## Repository layout

Each top-level directory is one app package and contains an `umbrel-app.yml`
manifest plus a `docker-compose.yml`.

- `umbrel-app-store.yml` — community app store metadata. The store ID is
  `umbrel-jone`, so every app ID starts with `umbrel-jone-`.
- `umbrel-jone-terminal/` — the Terminal app package.

Packages in this store follow Umbrel's app packaging rules: pinned multi-arch
images, `app_proxy` routing, and declared, product-essential host access.
