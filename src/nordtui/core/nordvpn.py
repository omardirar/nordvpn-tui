from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
import shlex
import shutil
import subprocess

from nordtui.models.state import NordStatus, SystemChecks


@dataclass
class CommandResult:
    ok: bool
    code: int
    stdout: str
    stderr: str
    cmd: list[str]


class NordVPNError(RuntimeError):
    pass


class NordVPNClient:
    def __init__(self, timeout_sec: int = 8) -> None:
        self.timeout_sec = timeout_sec

    def _run(self, args: list[str]) -> CommandResult:
        cmd = ["nordvpn", *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_sec,
                check=False,
            )
            return CommandResult(
                ok=proc.returncode == 0,
                code=proc.returncode,
                stdout=proc.stdout.strip(),
                stderr=proc.stderr.strip(),
                cmd=cmd,
            )
        except FileNotFoundError as exc:
            raise NordVPNError("nordvpn binary not found") from exc
        except subprocess.TimeoutExpired:
            return CommandResult(
                ok=False,
                code=124,
                stdout="",
                stderr=f"Command timed out after {self.timeout_sec}s: {' '.join(shlex.quote(x) for x in cmd)}",
                cmd=cmd,
            )

    def check_system(self) -> SystemChecks:
        exists = shutil.which("nordvpn") is not None
        daemon = False
        logged_in = False
        user_can_access = False
        notes: list[str] = []
        if not exists:
            notes.append("Install nordvpn package and ensure it is in PATH.")
            return SystemChecks(False, False, False, False, notes)

        result = self._run(["status"])
        joined = f"{result.stdout}\n{result.stderr}".lower()
        daemon = not any(
            p in joined
            for p in (
                "daemon is not running",
                "nordvpn daemon is not running",
                "cannot reach daemon",
                "failed to connect to daemon",
            )
        )
        user_can_access = not any(
            p in joined
            for p in (
                "permission denied",
                "access denied",
                "not in nordvpn group",
            )
        )
        logged_in = not any(
            p in joined
            for p in (
                "not logged in",
                "you are not logged in",
                "please login",
            )
        )

        if not daemon:
            notes.append("Start daemon: sudo systemctl enable --now nordvpnd")
        if not user_can_access:
            notes.append("Add your user to nordvpn group and re-login: sudo usermod -aG nordvpn $USER")
        if not logged_in:
            notes.append("Authenticate first: nordvpn login")
        return SystemChecks(exists, daemon, logged_in, user_can_access, notes)

    def get_status(self) -> NordStatus:
        result = self._run(["status"])
        if not result.ok and not result.stdout:
            raise NordVPNError(result.stderr or "Failed to get status")

        data = self._parse_key_values(result.stdout)
        status_raw = data.get("status", "disconnected")
        connected = status_raw.lower().startswith("connected")
        status = NordStatus(
            connected=connected,
            status_text=data.get("status", "Disconnected"),
            server=data.get("current server", "-") if connected else "-",
            country=data.get("country", "-") if connected else "-",
            city=data.get("city", "-") if connected else "-",
            ip=data.get("your new ip", data.get("ip", "-")) if connected else "-",
            technology=data.get("technology", "-"),
            protocol=data.get("protocol", "-"),
            uptime=data.get("uptime", "-"),
            transfer=self._extract_transfer(data),
            raw=result.stdout,
        )
        return status

    def get_settings(self) -> dict[str, str]:
        result = self._run(["settings"])
        if not result.ok and not result.stdout:
            raise NordVPNError(result.stderr or "Failed to get settings")
        return self._parse_key_values(result.stdout)

    def list_countries(self) -> list[str]:
        result = self._run(["countries"])
        if self._is_unsupported_or_error(result):
            raise NordVPNError(result.stderr or "Failed to list countries")
        return self._parse_list_output(result.stdout)

    def list_cities(self, country: str) -> list[str]:
        result = self._run(["cities", country])
        if self._is_unsupported_or_error(result):
            return []
        return self._parse_list_output(result.stdout)

    def list_servers(self, country: str | None = None, city: str | None = None) -> list[str]:
        args: list[str] = ["servers"]
        if country:
            args.append(country)
        if city:
            args.append(city)
        result = self._run(args)
        if self._is_unsupported_or_error(result):
            return []
        return self._parse_list_output(result.stdout)

    def list_groups(self) -> list[str]:
        result = self._run(["groups"])
        if self._is_unsupported_or_error(result):
            return []
        return self._parse_list_output(result.stdout)

    def connect(self, target: str | None = None) -> CommandResult:
        args = ["connect"] + ([target] if target else [])
        return self._run(args)

    def connect_with_args(self, args: list[str]) -> CommandResult:
        return self._run(["connect", *args])

    def disconnect(self) -> CommandResult:
        return self._run(["disconnect"])

    def set_setting(self, key: str, value: str) -> CommandResult:
        normalized = key.strip().lower().replace("_", "-")
        if not re.fullmatch(r"[a-z0-9-]+", normalized):
            raise NordVPNError(f"Invalid setting key: {key}")
        return self._run(["set", normalized, value])

    def set_dns(self, value: str) -> CommandResult:
        if not value.strip():
            raise NordVPNError("DNS value cannot be empty")
        return self._run(["set", "dns", value])

    def reset_dns(self) -> CommandResult:
        return self._run(["set", "dns", "off"])

    def _parse_key_values(self, text: str) -> dict[str, str]:
        text = self._strip_ansi(text)
        out: dict[str, str] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            key, value = line.split(":", 1)
            clean_key = re.sub(r"\s+", " ", key.strip().lower())
            clean_value = value.strip()
            out[clean_key] = clean_value
        return out

    def _parse_list_output(self, text: str) -> list[str]:
        text = self._strip_ansi(text)
        items: list[str] = []
        seen: set[str] = set()
        for line in text.splitlines():
            line = line.strip().strip(",")
            if not line:
                continue
            if self._looks_like_diagnostic(line):
                continue
            # Skip section labels from CLI output.
            if line.lower().endswith(":"):
                continue
            line = re.sub(r"^[*-]\s*", "", line)
            parts = [p.strip() for p in line.split(",") if p.strip()]
            if len(parts) <= 1:
                # Many nordvpn list commands print fixed-width columns; split on 2+ spaces/tabs.
                parts = [p.strip() for p in re.split(r"(?:\t+|\s{2,})", line) if p.strip()]
            if not parts:
                parts = [line]
            for part in parts:
                if part and "\t" not in part and part not in seen:
                    seen.add(part)
                    items.append(part)
        return items

    def _strip_ansi(self, text: str) -> str:
        return re.sub(r"\x1B\[[0-?]*[ -/]*[@-~]", "", text)

    def _looks_like_diagnostic(self, line: str) -> bool:
        low = line.lower()
        patterns = [
            "doesn't exist",
            "is not available",
            "not available",
            "unknown command",
            "command ",
            "the specified server does not exist",
            "help:",
            "usage:",
            "error:",
        ]
        return any(p in low for p in patterns)

    def _is_unsupported_or_error(self, result: CommandResult) -> bool:
        if result.ok:
            return False
        blob = f"{result.stdout}\n{result.stderr}".strip().lower()
        if not blob:
            return True
        if any(
            phrase in blob
            for phrase in (
                "doesn't exist",
                "not available",
                "unknown command",
                "usage:",
                "help:",
                "error",
            )
        ):
            return True
        return False

    def _extract_transfer(self, data: dict[str, str]) -> str:
        received = data.get("transfer", "")
        if received:
            return received
        up = data.get("upload", "")
        down = data.get("download", "")
        if up or down:
            return f"↑ {up or '-'} / ↓ {down or '-'}"
        return "-"


def format_result(result: CommandResult) -> str:
    ts = datetime.now().strftime("%H:%M:%S")
    cmd = " ".join(shlex.quote(c) for c in result.cmd)
    body = result.stdout if result.stdout else result.stderr
    return f"[{ts}] $ {cmd}\n{body or '(no output)'}"
