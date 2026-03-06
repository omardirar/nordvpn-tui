from __future__ import annotations

from pathlib import Path
from typing import Any
import json
import tomllib

from nordtui.config.config import DEFAULT_NORD_PALETTE

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None


class ThemeLoader:
    def __init__(self) -> None:
        self.candidates = [
            Path.home() / ".config" / "omarchy" / "theme.toml",
            Path.home() / ".config" / "omarchy" / "theme.json",
            Path.home() / ".config" / "omarchy" / "theme.yaml",
            Path.home() / ".config" / "omarchy" / "theme.yml",
            Path.home() / ".cache" / "omarchy" / "theme.json",
            Path.home() / ".config" / "omarchy" / "current-theme.toml",
        ]

    def load_palette(self) -> dict[str, str]:
        palette = dict(DEFAULT_NORD_PALETTE)
        for path in self.candidates:
            if not path.exists():
                continue
            raw = self._read_theme(path)
            if not isinstance(raw, dict):
                continue
            mapped = self._map_theme_to_palette(raw)
            if mapped:
                palette.update(mapped)
                break
        return palette

    def _read_theme(self, path: Path) -> dict[str, Any] | None:
        if path.suffix == ".json":
            return json.loads(path.read_text(encoding="utf-8"))
        if path.suffix == ".toml":
            with path.open("rb") as f:
                return tomllib.load(f)
        if path.suffix in {".yml", ".yaml"} and yaml is not None:
            with path.open("r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        return None

    def _map_theme_to_palette(self, raw: dict[str, Any]) -> dict[str, str]:
        flat = self._flatten(raw)

        def pick(*keys: str) -> str | None:
            for key in keys:
                for candidate_key, value in flat.items():
                    low = candidate_key.lower()
                    if low.endswith(key.lower()) and isinstance(value, str) and value.startswith("#"):
                        return value
            return None

        mapped: dict[str, str] = {}
        candidates = {
            "background": pick("background", "bg", "base", "base00"),
            "panel": pick("surface", "panel", "base01"),
            "panel_alt": pick("surface_alt", "panel_alt", "base02"),
            "text": pick("foreground", "fg", "text", "base05"),
            "muted": pick("muted", "subtext", "base04"),
            "accent": pick("accent", "primary", "blue"),
            "success": pick("success", "green"),
            "warning": pick("warning", "yellow", "orange"),
            "error": pick("error", "red"),
        }
        for k, v in candidates.items():
            if v:
                mapped[k] = v
        return mapped

    def _flatten(self, raw: dict[str, Any], prefix: str = "") -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in raw.items():
            new_key = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                out.update(self._flatten(value, new_key))
            else:
                out[new_key] = value
        return out
