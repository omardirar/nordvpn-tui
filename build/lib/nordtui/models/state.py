from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class NordStatus:
    connected: bool = False
    status_text: str = "Disconnected"
    server: str = "-"
    country: str = "-"
    city: str = "-"
    ip: str = "-"
    technology: str = "-"
    protocol: str = "-"
    uptime: str = "-"
    transfer: str = "-"
    raw: str = ""


@dataclass
class RecentsEntry:
    target: str
    kind: str
    timestamp: datetime


@dataclass
class SystemChecks:
    nordvpn_exists: bool
    daemon_reachable: bool
    logged_in: bool
    user_can_access: bool
    notes: list[str] = field(default_factory=list)
