"""Background-service text for a machine: launchd plists, systemd user units
and cron lines, plus the gateway health probe.

Everything here returns text. Nothing is written, loaded or started: the
caller writes the files and PRINTS the `activation_command`, and the operator
runs it. `health` is the one function that touches the network, and only to
GET <url>/models.
"""

from __future__ import annotations

import json
import plistlib
import shlex
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PROC_VERSION = Path("/proc/version")
SYSTEMD_RUNTIME = Path("/run/systemd/system")


def is_wsl2() -> bool:
    try:
        return "microsoft" in PROC_VERSION.read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        return False


def has_systemd() -> bool:
    return SYSTEMD_RUNTIME.exists()


def launchd_plist(label: str, argv: list[str], *, env_file: Path | str | None = None,
                  stdout_path: Path | str, stderr_path: Path | str,
                  keep_alive: bool = False, start_interval_s: int | None = None) -> bytes:
    """launchd has no EnvironmentFile: with `env_file` the argv runs under a
    shell that sources it, so its values stay out of the plist."""
    args = [str(a) for a in argv]
    if env_file:
        args = ["/bin/sh", "-c", 'set -a; . "$0"; exec "$@"', str(env_file), *args]
    plist = {
        "Label": label,
        "ProgramArguments": args,
        "RunAtLoad": keep_alive,
        "StandardOutPath": str(stdout_path),
        "StandardErrorPath": str(stderr_path),
    }
    if start_interval_s is not None:
        plist["StartInterval"] = start_interval_s
    if keep_alive:
        plist["KeepAlive"] = True
    return plistlib.dumps(plist)


def _exec(argv: list[str]) -> str:
    # systemd expands %specifiers and $VARS in ExecStart; a literal one is doubled.
    return shlex.join(str(a) for a in argv).replace("%", "%%").replace("$", "$$")


def systemd_user_unit(name: str, argv: list[str], *, env_file: Path | str | None = None,
                      restart: str = "on-failure",
                      timer_interval_s: int | None = None) -> dict:
    """{'service': text, 'timer': text|None}. With a timer the service is a
    oneshot the timer fires; without one it is a long-running service."""
    service = ["[Unit]", f"Description={name}", "", "[Service]"]
    if timer_interval_s is None:
        service += ["Type=simple", f"Restart={restart}"]
    else:
        service.append("Type=oneshot")
    if env_file:
        service.append(f"EnvironmentFile={env_file}")
    service.append(f"ExecStart={_exec(argv)}")
    if timer_interval_s is None:
        service += ["", "[Install]", "WantedBy=default.target"]
    timer = None
    if timer_interval_s is not None:
        timer = "\n".join([
            "[Unit]", f"Description={name} timer", "",
            "[Timer]", "OnBootSec=1min", f"OnUnitActiveSec={timer_interval_s}s", "",
            "[Install]", "WantedBy=timers.target", ""])
    return {"service": "\n".join(service) + "\n", "timer": timer}


def cron_line(minute_expr: str, argv: list[str], log_path: Path | str,
              hour_expr: str = "*") -> str:
    # In a crontab an unescaped % is a newline.
    cmd = f"{shlex.join(str(a) for a in argv)} >> {shlex.quote(str(log_path))} 2>&1"
    return f"{minute_expr} {hour_expr} * * * {cmd.replace('%', chr(92) + '%')}"


def activation_command(kind: str, target: Path | str, *, uid: int | None = None) -> str:
    """The line an operator runs to turn on what the writers produced. `target`
    is the plist path (launchd), the unit name (systemd: the .timer if there is
    one) or the cron line (cron)."""
    if kind == "launchd":
        return f"launchctl bootstrap gui/{uid if uid is not None else '$(id -u)'} {target}"
    if kind == "systemd":
        return f"systemctl --user daemon-reload && systemctl --user enable --now {target}"
    if kind == "cron":
        return f"(crontab -l 2>/dev/null; echo {shlex.quote(str(target))}) | crontab -"
    raise ValueError(f"unknown service kind {kind!r}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # the bearer header must not follow a redirect elsewhere


def health(url: str, key: str, timeout: float = 5) -> dict:
    """GET <url>/models with a bearer header. Messages are built here from the
    status or the exception class, never from the response or the request."""
    result = {"ok": False, "models": [], "error": None}
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        result["error"] = "url must be http(s)"
        return result
    req = urllib.request.Request(url.rstrip("/") + "/models",
                                 headers={"Authorization": f"Bearer {key}"})
    # {} proxies: a local gateway is reached directly, not via HTTP(S)_PROXY.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        data = body.get("data") if isinstance(body, dict) else None
        result["models"] = [m["id"] for m in data or [] if isinstance(m, dict) and "id" in m]
        result["ok"] = True
    except urllib.error.HTTPError as exc:
        result["error"] = f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        result["error"] = f"cannot connect: {type(exc.reason).__name__}"
    except (OSError, ValueError) as exc:
        result["error"] = f"unreadable response: {type(exc).__name__}"
    return result
