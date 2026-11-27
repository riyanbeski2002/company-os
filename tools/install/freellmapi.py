"""Install FreeLLMAPI (https://github.com/tashfeenahmed/freellmapi), the
free-tier LLM gateway, as a pinned local service reachable on localhost only.

`install` clones, pins, builds and writes a 0600 env file; `service` returns
the unit text that keeps it running; `register` points the machine layer at
it. Nothing here starts the gateway: the caller writes `service()`'s files and
prints its activation line.
"""

from __future__ import annotations

import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "company"))

import machine  # noqa: E402
import providers  # noqa: E402
import services  # noqa: E402

REPO_URL = "https://github.com/tashfeenahmed/freellmapi"
# config/capability-registry.yaml's pinned_commit for tashfeenahmed-freellmapi:
# bump only together with the registry.
PINNED_COMMIT = "53f01e871a817e29531e7cc2d06e7763c69260b8"
LABEL = "com.company-os.freellmapi"
UNIT = "company-os-freellmapi"
KEY_NAME = "FREELLMAPI_API_KEY"
ENV_FILE = ".env"
_LOCAL_HOSTS = ("127.0.0.1", "localhost")

NODE_MIN, NODE_BELOW = (20, 18, 0), (25,)  # >=20.18.0, <25
NPM_MIN = 10
_FIX = {
    "darwin": "brew install node@22 && brew link --overwrite node@22",
    "linux": "install Node 22 LTS with nvm (`nvm install 22`) or your distro's NodeSource package",
}


class InstallError(RuntimeError):
    pass


def _version(text: str) -> tuple[int, ...] | None:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(g) for g in m.groups()) if m else None


def _tool_version(name: str, run) -> tuple[int, ...] | None:
    try:
        out = run([name, "--version"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return _version(out)


def check_node(run=subprocess.run) -> list[str]:
    """Problems with this machine's Node toolchain, each with the fix for this
    OS on the same line. Empty means node >=20.18.0 <25 and npm >=10."""
    fix = _FIX.get(sys.platform, _FIX["linux"])
    node, npm = _tool_version("node", run), _tool_version("npm", run)
    problems = []
    if node is None:
        problems.append(f"node not found; FreeLLMAPI needs >=20.18.0 and <25: {fix}")
    elif not NODE_MIN <= node < NODE_BELOW:
        problems.append(f"node {'.'.join(map(str, node))} is outside >=20.18.0 <25: {fix}")
    if npm is None:
        problems.append(f"npm not found; FreeLLMAPI needs npm >=10 (ships with Node 22): {fix}")
    elif npm[0] < NPM_MIN:
        problems.append(f"npm {'.'.join(map(str, npm))} is older than 10: {fix}")
    return problems


def _env_host(env: Path) -> str | None:
    for line in env.read_text(encoding="utf-8").splitlines():
        name, _, value = line.strip().partition("=")
        if name.strip() == "HOST":
            return value.strip().strip("\"'")
    return None


def _write_new_env(env: Path, port: int) -> None:
    body = (f"ENCRYPTION_KEY={secrets.token_hex(32)}\nHOST=127.0.0.1\n"
            f"PORT={port}\nNODE_ENV=production\n")
    fd = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(body)


def install(dest: Path | None = None, port: int = 3001, run=subprocess.run) -> Path:
    """Clone (if absent), pin, build, and write the env file (if absent). The
    caller gates on `check_node()` first. Returns dest."""
    dest = Path(dest) if dest else machine.home() / "freellmapi"
    env = dest / ENV_FILE
    if env.exists():
        host = _env_host(env)
        if host not in _LOCAL_HOSTS:
            raise InstallError(
                f"{env} binds HOST={host or '(unset)'}, and FreeLLMAPI's default HOST '::' "
                f"exposes the gateway to the network. Set HOST=127.0.0.1 in it (it was not "
                f"changed) and re-run.")
    if not dest.exists():
        run(["git", "clone", REPO_URL, str(dest)], check=True)
    run(["git", "-C", str(dest), "fetch", "origin"], check=True)
    run(["git", "-C", str(dest), "checkout", "--detach", PINNED_COMMIT], check=True)
    run(["npm", "ci"], check=True, cwd=dest)
    run(["npm", "run", "build"], check=True, cwd=dest)
    if not env.exists():
        dest.mkdir(parents=True, exist_ok=True)
        _write_new_env(env, port)
    return dest


def service(dest: Path, port: int = 3001, platform: str | None = None) -> dict:
    """{'kind', 'files': {path: text|bytes}, 'port', 'activation'} for
    `node --env-file=<dest>/.env <dest>/server/dist/index.js`. The foreground
    kind (WSL2 without systemd) has no files: `activation` is the command."""
    platform = platform or sys.platform
    dest = Path(dest)
    argv = [shutil.which("node") or "node", f"--env-file={dest / ENV_FILE}",
            str(dest / "server" / "dist" / "index.js")]
    if platform == "darwin":
        logs = machine.home() / "logs"
        path = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        plist = services.launchd_plist(
            LABEL, argv, keep_alive=True,
            stdout_path=logs / "freellmapi.out.log", stderr_path=logs / "freellmapi.err.log")
        return {"kind": "launchd", "files": {path: plist}, "port": port,
                "activation": services.activation_command("launchd", path)}
    if platform.startswith("linux") and (services.has_systemd() or not services.is_wsl2()):
        path = Path.home() / ".config" / "systemd" / "user" / f"{UNIT}.service"
        unit = services.systemd_user_unit(UNIT, argv)
        return {"kind": "systemd", "files": {path: unit["service"]}, "port": port,
                "activation": services.activation_command("systemd", f"{UNIT}.service")}
    return {"kind": "foreground", "files": {}, "port": port,
            "activation": shlex.join(argv)}


def register(url: str, key: str) -> Path:
    """Point this machine at a running gateway: machine.yaml's url, the key in
    credentials.env, and a free_tier `freellmapi` provider in the machine's
    providers.yaml, which holds the key's NAME only. Returns that path."""
    path = machine.home() / "config" / "providers.yaml"
    cfg = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}
    cfg["providers"] = {**(cfg.get("providers") or {}), "freellmapi": {
        "auth": "env", "key_ref": KEY_NAME, "trust": "third_party",
        "free_tier": True, "base_url": url}}
    if cfg.get("default") in (None, providers.NATIVE):
        cfg["default"] = "freellmapi"
    providers.validate(cfg)
    machine.update(freellmapi={"url": url})
    machine.set_credential(KEY_NAME, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return path
