from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import tomllib


DEFAULT_CONFIG_PATH = Path.home() / ".config" / "nordtui" / "config.toml"
DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "nordtui"


DEFAULT_NORD_PALETTE = {
    "background": "#2E3440",
    "panel": "#3B4252",
    "panel_alt": "#434C5E",
    "text": "#ECEFF4",
    "muted": "#D8DEE9",
    "accent": "#88C0D0",
    "success": "#A3BE8C",
    "warning": "#EBCB8B",
    "error": "#BF616A",
}


@dataclass
class UIConfig:
    refresh_interval_sec: int = 5
    default_view: str = "status"
    key_quick_connect: str = "q"
    key_disconnect: str = "d"
    key_refresh: str = "r"


@dataclass
class Config:
    ui: UIConfig = field(default_factory=UIConfig)
    colors: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_NORD_PALETTE))


class ConfigManager:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or DEFAULT_CONFIG_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> Config:
        cfg = Config()
        if not self.path.exists():
            self.write_default()
            return cfg

        with self.path.open("rb") as f:
            raw: dict[str, Any] = tomllib.load(f)

        ui = raw.get("ui", {})
        cfg.ui.refresh_interval_sec = int(ui.get("refresh_interval_sec", cfg.ui.refresh_interval_sec))
        cfg.ui.default_view = str(ui.get("default_view", cfg.ui.default_view))
        cfg.ui.key_quick_connect = str(ui.get("key_quick_connect", cfg.ui.key_quick_connect))
        cfg.ui.key_disconnect = str(ui.get("key_disconnect", cfg.ui.key_disconnect))
        cfg.ui.key_refresh = str(ui.get("key_refresh", cfg.ui.key_refresh))

        colors = raw.get("colors", {})
        for k, v in colors.items():
            if isinstance(v, str):
                cfg.colors[k] = v
        return cfg

    def write_default(self) -> None:
        if self.path.exists():
            return
        lines = [
            "[ui]",
            "refresh_interval_sec = 5",
            'default_view = "status"',
            'key_quick_connect = "q"',
            'key_disconnect = "d"',
            'key_refresh = "r"',
            "",
            "[colors]",
        ]
        for k, v in DEFAULT_NORD_PALETTE.items():
            lines.append(f'{k} = "{v}"')
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
