# ARES Item Giver

> **RU:** Локальный веб-интерфейс (только Python stdlib + HTML/JS/CSS) для выдачи предметов, валют и опыта на тестовом сервере **ARES-Server** через Admin API. Без игровых ассетов, иконок и токенов.

Standalone local web UI built with **Python standard library** and **vanilla HTML/JS/CSS** (zero `pip` installs) for granting items, currencies, and experience on **ARES-Server** during testing.

## Disclaimer

This repository contains **source code only**. **No game assets, extracted icons, gamedata JSON files, tokens, or account data are bundled.** Point the tool to your own local ARES-Server gamedata directory and optional extracted PNG icons.

## Features

- **Direct `ARES-Host` Admin API integration** — sends `POST /admin/command` with a Bearer session-control token (supports both local loopback and remote server mode).
- **Multi-account delivery** — toggle one or more accounts (plus custom account names) to grant items in bulk.
- **Fast catalog browsing & search** — filter by category (Currencies, Weapons, Mods, Augments, Throwables, Consumables, Ammo, Misc, Stations) and search by name, technical ID, or mod stats (`/` shortcut).
- **Stations tab** — browse grouped workshop stations with a level selector.
- **Weapon Tiers I–V & Centered Modal Mod Picker** — select Tiers I–IV plus Tier V (Amplified/Ascended variants with perk chips), pick compatible attachment mods per slot using the centered modal mod picker (tiered and Ascended variants automatically inherit Tier I slots when missing), and pass selected mods via trailing `--mods <mod1,mod2,...>` support (requires ARES-Server `#116`+).
- **Currencies, Level/XP & Skill Reset** — Coins, Raider Tokens, Research Points, Cred, official Level 1–75 → total XP mapping (`experience <acc> set <totalXp>`), and free skill resets (`skills <acc> reset`).
- **Kit Presets & Delivery Log** — queue multiple items into a kit and grant them in one batch, with a live timestamped delivery log and toast notifications.
- **RU / EN Language Toggle** — instant UI language switch persisted in `localStorage`.
- **Clean auto-close** — automatically shuts down the local server when the app window closes using an F5-safe heartbeat and grace timer.
- **Safety exclusions** — Raider Tool (`DA_Item_BasicMeleeWeapon`) and ungrantable iconless items are excluded from the catalog and granting; icon serving enforces strict filename whitelisting and path-traversal protection.

## Requirements

- **Python 3.10+** (standard library only, no external packages required).
- A running **ARES-Host** instance with the admin / session-control API enabled (`admin-port > 0`).
- Your own local ARES-Server gamedata folder (checked automatically at `../gamedata`, `../gamedata-catalog`, or `<ARES_DIR>/gamedata-fresh`).
- Optional extracted PNG icons placed in `./icons_real/`, `./aug_icons_real/`, or `./icons/` (and optional Russian translation JSONs in `./loc/`).

## Quick Start

1. Run `START_ITEM_GIVER.bat` (Windows), or launch directly:
   ```bash
   python item_giver.py
   ```
2. The tool binds to `http://127.0.0.1:18181/` (falling back to an ephemeral port if busy) and opens in an Edge app window (or your default browser).

### CLI Flags

| Flag | Description |
| --- | --- |
| `--port <N>` | Override the local web UI port (default: `18181`). |
| `--no-browser` | Start the local HTTP server without opening a browser window. |
| `--no-auto-close` | Keep the server running after closing the browser window. |
| `--self-test` | Run catalog, icon-matching, XP table, path-traversal, and HTTP smoke tests. |

> Note: The local web UI always binds to `127.0.0.1` (`DEFAULT_BIND_HOST`) for safety.

## Local vs. Remote Mode

- **Local mode (default):** Reads `admin-port` and `session-control-token-file` read-only from `ares-host.conf` (checked at `../host/ares-host.conf` or `<ARES_DIR>/out/host/ares-host.conf`), falling back to `session-control-token.txt`.
- **Remote mode:** Click the connection button in the top bar, switch to **Remote**, enter your ARES-Host Admin API URL (for example, `http://127.0.0.1:18082`) and operator Bearer token (32+ characters). Settings are saved locally to `item_giver_settings.json` (git-ignored).

## Downloading Item Icons

Download and unpack the PNG icon pack straight into `./icons_real/` with a single command (zero third-party Python packages required):

```bash
python download_icons.py
```

By default, this downloads [ares-itemgiver-icons.zip](https://drive.google.com/file/d/1yOXfY-9Gut7udJ6IE7gmUUn6y_STofWI/view?usp=sharing) from Google Drive (`764` PNGs) and safely extracts them into `./icons_real/`. You can also override the source or extract a local zip:

```bash
# Override Google Drive file ID or direct URL
python download_icons.py --file-id <GOOGLE_DRIVE_FILE_ID>
python download_icons.py --url <DIRECT_ZIP_URL>

# From an already-downloaded zip file
python download_icons.py --zip path/to/ares-itemgiver-icons.zip
```

`download_icons.py` flags:

| Flag | Description |
| --- | --- |
| `--file-id <ID>` | Google Drive file ID (or share URL) for `ares-itemgiver-icons.zip`. |
| `--url <URL>` | Direct HTTP(S) URL to the zip archive. |
| `--zip <PATH>` | Extract from a local zip archive instead of downloading. |
| `--out <DIR>` | Destination folder for PNGs (default: `./icons_real`, loaded automatically by `item_giver.py`). |
| `--overwrite` | Overwrite existing PNG files in `--out`. |

## Repository Contents

- `item_giver.py` — local HTTP server, gamedata catalog loader, icon resolver, and `HostAdminApi` client.
- `ui.html` — single-file vanilla HTML/CSS/JS interface with RU/EN localization.
- `ru_loc.py` — built-in Russian item/perk dictionaries and optional `./loc/` JSON loader.
- `download_icons.py` — stdlib-only Google Drive / zip icon downloader & safe extractor.
- `START_ITEM_GIVER.bat` — portable Windows launcher.
- `.gitignore` — excludes local settings, tokens, logs, icons, gamedata, and cache files.
