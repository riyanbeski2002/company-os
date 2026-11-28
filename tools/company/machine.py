"""The machine layer: what is true of this computer, not of any one repo.

<home>/machine.yaml     engine (str), terms_ack ({date, license_name,
                        text_sha256}, written by the installer),
                        freellmapi ({url})
<home>/credentials.env  KEY=VALUE lines, mode 0600, the fallback for a
                        provider key that isn't exported in the launching shell,
                        for the providers <home>/config/providers.yaml declares
<home>/config/          providers.yaml here sits between a repo's own and the
                        plugin's (providers.load_config)

<home> is $COMPANY_HOME, else ~/.company. Nothing here ever echoes a
credential's value: errors name the path and the variable, never the content.
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

import yaml

_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")


class MachineError(RuntimeError):
    pass


def home() -> Path:
    return Path(os.environ.get("COMPANY_HOME") or Path.home() / ".company")


def _write_private(path: Path, text: str) -> None:
    """Atomic: a temp file born 0600 in the same directory, then os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def load() -> dict:
    path = home() / "machine.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, yaml.YAMLError) as exc:  # ValueError: not UTF-8, bad date
        raise MachineError(f"cannot read {path}: {type(exc).__name__}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise MachineError(f"{path} must hold a mapping")
    return data


def update(**fields) -> dict:
    """Merge `fields` into machine.yaml (top-level keys replaced) and write it
    0600. Returns the merged mapping."""
    merged = {**load(), **fields}
    _write_private(home() / "machine.yaml",
                   yaml.safe_dump(merged, sort_keys=True, default_flow_style=False))
    return merged


def credentials_path() -> Path:
    return home() / "credentials.env"


def _check_mode(path: Path) -> None:
    if os.name != "posix":
        return
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise MachineError(
            f"{path} is readable by other users; run `chmod 600 {path}` "
            f"(its contents were not read)")


def credentials() -> dict[str, str]:
    path = credentials_path()
    try:
        _check_mode(path)
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:  # a decode error quotes the bytes: type only
        raise MachineError(f"cannot read {path}: {type(exc).__name__}") from None
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        out[name.strip()] = value.strip()
    return out


def set_credential(name: str, value: str) -> None:
    """Write NAME=value, replacing only that one line; the file stays 0600."""
    if not _NAME.match(name or ""):
        raise MachineError(f"credential name must match {_NAME.pattern}")
    if "\n" in value or "\r" in value:
        raise MachineError("a credential value is a single line")
    path = credentials_path()
    try:
        _check_mode(path)
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    except (OSError, ValueError) as exc:
        raise MachineError(f"cannot read {path}: {type(exc).__name__}") from None
    new = f"{name}={value}"
    if any(ln.partition("=")[0].strip() == name for ln in lines):
        seen = False
        out = []
        for ln in lines:
            if ln.partition("=")[0].strip() != name:
                out.append(ln)
            elif not seen:  # in place; a duplicate of it goes
                seen = True
                out.append(new)
        lines = out
    else:
        lines.append(new)
    _write_private(path, "\n".join(lines) + "\n")
