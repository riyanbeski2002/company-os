"""Install Node for Company OS alone: the official nodejs.org build of one
pinned release, checked against that release's SHASUMS256.txt, unpacked into
the machine home (nodecheck.managed_dir). No admin rights, nothing system-wide,
no package manager, no shell profile. Stdlib only: setup runs this before the
private venv, and PyYAML, exist.

`install` downloads into <machine home>/downloads, and removes what it
downloaded whether it succeeds or not: a file that fails its checksum is never
unpacked and never kept.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

import nodecheck

# Node 22 LTS ("Jod"): in nodecheck's range, with npm 10. Bump it here only.
NODE_VERSION = "22.12.0"
DIST = "https://nodejs.org/dist"
_SYSTEMS = {"darwin": "darwin", "linux": "linux"}
_ARCHES = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}
_CHUNK = 1 << 20


class NodeInstallError(RuntimeError):
    pass


def downloads_dir() -> Path:
    return nodecheck.managed_dir().parent / "downloads"


def archive_name(system: str | None = None, machine: str | None = None) -> str:
    """node-v<version>-<os>-<arch>.tar.gz, for this machine unless told."""
    system = _SYSTEMS.get((system or sys.platform).rstrip("0123456789"))
    arch = _ARCHES.get((machine or platform.machine()).lower())
    if not system or not arch:
        raise NodeInstallError(
            f"no official Node build for {sys.platform}/{platform.machine()} "
            f"(macOS and Linux, on arm64 or x64)")
    return f"node-v{NODE_VERSION}-{system}-{arch}.tar.gz"


def release_url() -> str:
    return f"{DIST}/v{NODE_VERSION}"


def steps(name: str) -> list[str]:
    """What `install` will do, for the prompt and --dry-run."""
    return [f"download {release_url()}/{name} into {downloads_dir()}",
            f"verify it against {release_url()}/SHASUMS256.txt (refused and deleted on a mismatch)",
            f"unpack it into {nodecheck.managed_dir()}, and delete the download"]


def download(url: str, dest: Path) -> None:
    """Stream `url` to `dest`. https only; urllib verifies the certificate."""
    if not url.startswith("https://"):
        raise NodeInstallError(f"refusing a non-https download: {url}")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(dest, "wb") as out:
            shutil.copyfileobj(response, out, _CHUNK)
    except OSError as exc:
        raise NodeInstallError(f"cannot download {url}: {exc}") from None


def expected_sha256(shasums: str, name: str) -> str:
    """The digest SHASUMS256.txt ('<hex>  <file>' per line) lists for `name`."""
    for line in shasums.splitlines():
        digest, _, listed = line.strip().partition(" ")
        if listed.strip().lstrip("*") == name:
            return digest.lower()
    raise NodeInstallError(f"SHASUMS256.txt for v{NODE_VERSION} does not list {name}")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _unpack(archive: Path, stage: Path) -> Path:
    """Extract into `stage`; return the release's one top folder."""
    with tarfile.open(archive) as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(stage, filter="data")  # no absolute, escaping or device members
        else:  # Python 3.11 before 3.11.4
            root = stage.resolve()
            for member in tar.getmembers():
                target = (stage / member.name).resolve()
                if root not in (target, *target.parents) or member.isdev():
                    raise NodeInstallError(f"unsafe path in the Node archive: {member.name}")
            tar.extractall(stage)
    tops = [p for p in stage.iterdir() if p.is_dir()]
    if len(tops) != 1:
        raise NodeInstallError("the Node archive does not hold one release folder")
    return tops[0]


def install(fetch=None) -> Path:
    """Download, verify and unpack Node into nodecheck.managed_dir(), replacing
    what is there. `fetch(url, dest)` is the downloader. Returns the directory.
    Raises NodeInstallError, with the download already deleted."""
    fetch = fetch or download
    name = archive_name()
    work = downloads_dir() / f"node-v{NODE_VERSION}"
    stage = work / "unpacked"
    try:
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        archive, sums = work / name, work / "SHASUMS256.txt"
        fetch(f"{release_url()}/SHASUMS256.txt", sums)
        fetch(f"{release_url()}/{name}", archive)
        want = expected_sha256(sums.read_text(encoding="utf-8"), name)
        if _sha256(archive) != want:
            raise NodeInstallError(f"{name} does not match SHASUMS256.txt: refused and deleted")
        top = _unpack(archive, stage)
        if not (top / "bin" / "node").is_file():
            raise NodeInstallError("the Node archive has no bin/node")
        dest = nodecheck.managed_dir()
        shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(top, dest)
    except (OSError, tarfile.TarError) as exc:
        raise NodeInstallError(f"cannot unpack Node: {exc}") from None
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return dest
