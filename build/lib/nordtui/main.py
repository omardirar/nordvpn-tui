from __future__ import annotations

import argparse
import json

from nordtui.config.config import ConfigManager
from nordtui.config.theme import ThemeLoader
from nordtui.core.nordvpn import NordVPNClient
from nordtui.ui.app import NordTUI


def run_tui() -> None:
    cfg_mgr = ConfigManager()
    cfg = cfg_mgr.load()
    theme = ThemeLoader().load_palette()
    theme.update(cfg.colors)
    app = NordTUI(cfg, theme)
    app.run()


def run_waybar_json() -> None:
    icon = "󰖂"
    client = NordVPNClient(timeout_sec=4)
    try:
        status = client.get_status()
        if status.connected:
            cls = "connected"
            tooltip = (
                f"Connected\nServer: {status.server}\nLocation: {status.country}, {status.city}\n"
                f"IP: {status.ip}\nTech: {status.technology}/{status.protocol}"
            )
        else:
            cls = "disconnected"
            tooltip = "Disconnected"
    except Exception as exc:
        cls = "error"
        tooltip = f"NordVPN error: {exc}"

    payload = {
        "text": icon,
        "class": cls,
        "tooltip": tooltip,
    }
    print(json.dumps(payload))


def main() -> None:
    parser = argparse.ArgumentParser(prog="nordtui")
    parser.add_argument("--waybar", action="store_true", help="print waybar JSON status")
    args = parser.parse_args()
    if args.waybar:
        run_waybar_json()
        return
    run_tui()


def waybar_main() -> None:
    run_waybar_json()


if __name__ == "__main__":
    main()
