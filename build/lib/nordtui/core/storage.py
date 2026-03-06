from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path

from nordtui.config.config import DEFAULT_DATA_DIR
from nordtui.models.state import RecentsEntry


class RecentsStore:
    def __init__(self, path: Path | None = None, max_items: int = 25) -> None:
        self.path = path or (DEFAULT_DATA_DIR / "recents.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_items = max_items

    def load(self) -> list[RecentsEntry]:
        if not self.path.exists():
            return []
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        entries: list[RecentsEntry] = []
        for item in raw:
            try:
                entries.append(
                    RecentsEntry(
                        target=str(item["target"]),
                        kind=str(item.get("kind", "manual")),
                        timestamp=datetime.fromisoformat(item["timestamp"]),
                    )
                )
            except Exception:
                continue
        return entries

    def add(self, target: str, kind: str = "manual") -> None:
        entries = self.load()
        now = datetime.now()
        entries = [e for e in entries if e.target.lower() != target.lower()]
        entries.insert(0, RecentsEntry(target=target, kind=kind, timestamp=now))
        entries = entries[: self.max_items]
        encoded = [
            {
                **asdict(e),
                "timestamp": e.timestamp.isoformat(timespec="seconds"),
            }
            for e in entries
        ]
        self.path.write_text(json.dumps(encoded, indent=2), encoding="utf-8")
