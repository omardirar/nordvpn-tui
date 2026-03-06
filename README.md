# NordTUI

A polished, clickable, LazyVPN-like terminal UI for NordVPN on Arch/Omarchy (Hyprland + Waybar), built with Textual.

## Features

- Left-nav layout: `Status`, `Locations`, `Recents`, `Settings`, `Logs`
- Clickable buttons + keyboard shortcuts
- Header card with connection status, server/location, IP, tech/protocol
- Async command execution with timeouts and "Working..." logging (no UI hangs)
- Resilient parsing for `nordvpn status` and `nordvpn settings`
- Search filter for locations
- Recents cache at `~/.local/share/nordtui/recents.json`
- System checks and remediation hints (`nordvpn` binary, daemon, login, permissions)
- Omarchy theme sync with fallback Nord palette
- Waybar JSON producer via `nordtui-waybar`

## Project layout

- `src/nordtui/core/`: nordvpn subprocess backend + storage
- `src/nordtui/ui/`: Textual app and CSS
- `src/nordtui/models/`: state dataclasses
- `src/nordtui/config/`: config and theme loading

## Dependencies (Arch / Omarchy)

```bash
sudo pacman -S --needed nordvpn python python-pipx
sudo systemctl enable --now nordvpnd
sudo usermod -aG nordvpn "$USER"
# log out/in after group change
```

## Install

From this repo:

```bash
pipx install .
```

If your environment has intermittent DNS/network issues while resolving build
dependencies, retry with build isolation disabled:

```bash
pipx install --force --pip-args="--no-build-isolation" .
```

That installs:

- `nordtui`
- `nordtui-waybar`

## Run

```bash
nordtui
```

## Keybind cheatsheet

- `1..5`: switch view (Status, Locations, Recents, Settings, Logs)
- `q`: quick connect
- `d`: disconnect
- `r`: refresh
- `Ctrl+C`: quit

## Config

Config file (auto-created on first launch):

- `~/.config/nordtui/config.toml`

Example:

```toml
[ui]
refresh_interval_sec = 5
default_view = "status"
key_quick_connect = "q"
key_disconnect = "d"
key_refresh = "r"

[colors]
background = "#2E3440"
panel = "#3B4252"
panel_alt = "#434C5E"
text = "#ECEFF4"
muted = "#D8DEE9"
accent = "#88C0D0"
success = "#A3BE8C"
warning = "#EBCB8B"
error = "#BF616A"
```

Theme sync search order:

- `~/.config/omarchy/theme.toml`
- `~/.config/omarchy/theme.json`
- `~/.config/omarchy/theme.yaml`
- `~/.config/omarchy/theme.yml`
- `~/.cache/omarchy/theme.json`
- `~/.config/omarchy/current-theme.toml`

If none found, it falls back to built-in Nord palette.

## Waybar integration (Omarchy-style custom module)

Add module name in your `modules-right` (or desired section):

```json
"custom/nordvpn"
```

Add module definition:

```json
"custom/nordvpn": {
  "format": "{}",
  "return-type": "json",
  "exec": "nordtui-waybar",
  "interval": 5,
  "on-click": "omarchy-launch-floating-terminal-with-presentation nordtui",
  "on-click-middle": "nordvpn connect",
  "on-click-right": "nordvpn disconnect",
  "tooltip": true
}
```

Optional Waybar CSS:

```css
#custom-nordvpn.connected {
  color: #a3be8c;
}

#custom-nordvpn.disconnected {
  color: #ebcb8b;
}

#custom-nordvpn.error {
  color: #bf616a;
}
```

## Notes

- If auth is missing, run `nordvpn login`.
- Some settings differ by NordVPN CLI version; unsupported toggles are skipped.
- DNS reset uses `nordvpn set dns off`.
