#!/usr/bin/env bash
# Set up Company OS on macOS, Linux or WSL2. Run it with --help for the flags,
# or --dry-run to see every change first.
#
# This file only finds a Python 3.11+, installing one for Company OS alone
# (uv, into the machine home, after one question) when there is none, and
# upgrading the uv and Python it installed earlier when they are older than the
# pins below; tools/install/setup.py does the rest: choose an engine, install
# system packages (one command, asked once), check prerequisites, make the
# private Python venv (PyYAML, Textual), accept the terms, set up the provider,
# add `company` to PATH, wire the engine and check the result. Every dependency
# is listed in tools/install/deps.py (Homebrew is never required).
#
# For the claude engine the wiring (tools/install/engines/claude.py) is what
# makes Company OS visible in every project:
#   $CLAUDE_DIR/agents    symlinked role definitions  -> `claude --agent company-pm`
#   $CLAUDE_DIR/skills    symlinked skills
#   settings.json hooks   guard_paths.py, protect_branches.py, guard_secrets.py,
#                         emit_exit.py (absolute paths)
#   $CLAUDE_DIR/CLAUDE.md a short pointer
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
home="${COMPANY_HOME:-${HOME:-}/.company}"

# The uv release Company OS installs when there is no Python 3.11+. The version
# is in the installer's URL, so a later uv release changes nothing here. These
# two repeat tools/install/deps.py, which is the manifest (a test holds them equal).
UV_VERSION=0.10.8
UV_INSTALLER="https://astral.sh/uv/$UV_VERSION/install.sh"
PY_VERSION=3.12

runs() { "$1" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; }

# The managed Python from an earlier run, if there is one (uv names its folders
# cpython-<version>-<os>-<arch>-<libc>).
managed_python() {
  local all=("$home"/python/cpython-3.1[1-9]*/bin/python3) i
  for (( i = ${#all[@]} - 1; i >= 0; i-- )); do  # the newest first
    [[ -x "${all[i]}" ]] && runs "${all[i]}" && { echo "${all[i]}"; return 0; }
  done
  return 1
}

# 0 when dotted version $1 is older than $2 (missing parts count as 0).
ver_lt() {
  local IFS=. a b i
  read -ra a <<<"$1"
  read -ra b <<<"$2"
  for i in 0 1 2 3; do
    (( ${a[i]:-0} < ${b[i]:-0} )) && return 0
    (( ${a[i]:-0} > ${b[i]:-0} )) && return 1
  done
  return 1
}

# The newest Python version uv installed here (3.12.3), or nothing.
managed_python_version() {
  local d v best=""
  for d in "$home"/python/cpython-3.1[1-9]*/bin/python3; do
    [[ -x "$d" ]] || continue
    v="${d#"$home"/python/cpython-}"; v="${v%%-*}"
    if [[ -z "$best" ]] || ver_lt "$best" "$v"; then best="$v"; fi
  done
  echo "$best"
}

# The first Python 3.11+: the private venv's (tools/install/pyvenv.py, once
# setup has made it: it may be newer than the system python3, which can be a
# fresh Mac's 3.9), the one installed earlier, then the system's.
find_python() {
  local c
  if [[ -x "$home/venv/bin/python" && -f "$home/venv/.company-ready" ]] && runs "$home/venv/bin/python"; then
    echo "$home/venv/bin/python"; return 0
  fi
  managed_python && return 0
  for c in python3 python3.13 python3.12 python3.11; do
    command -v "$c" >/dev/null 2>&1 && runs "$c" && { echo "$c"; return 0; }
  done
  return 1
}

manual_fixes() {
  echo "Install Python 3.11 or newer yourself, then run this again:" >&2
  if [[ "$(uname -s)" == Darwin ]]; then
    echo "  the installer from https://www.python.org/downloads/macos/" >&2
    if command -v brew >/dev/null 2>&1; then
      echo "  or, as you have Homebrew: brew install python@3.12   (then open a new shell)" >&2
    fi
  elif command -v dnf >/dev/null 2>&1; then
    echo "  sudo dnf install python3" >&2
  else
    echo "  sudo apt install python3   (Ubuntu 24.04 and Debian 12 ship 3.11 or newer)" >&2
  fi
}

# What is already on disk from this script, and how to remove it.
downloaded() {
  local found=""
  [[ -e "$home/bin/uv" ]] && found=" $home/bin"
  [[ -e "$home/python" ]] && found="$found $home/python"
  [[ -e "$home/uv-cache" ]] && found="$found $home/uv-cache"
  if [[ -n "$found" ]]; then
    echo "Already downloaded, and kept (remove with: rm -rf$found):" >&2
  else
    echo "Nothing was downloaded; nothing was changed." >&2
  fi
}

give_up() {
  echo "install.sh: $*" >&2
  manual_fixes
  downloaded
  exit 1
}

# No uv-created Python: offer to install one for Company OS only. Never sudo,
# never brew, and no shell profile is touched.
install_python() {
  local yes=0 dry=0 tty=0 ni=0 go=0 a answer=""
  for a in "$@"; do
    case "$a" in
      --yes) yes=1 ;;
      --dry-run) dry=1 ;;
      --non-interactive) ni=1 ;;
    esac
  done
  # --non-interactive never asks, even at a terminal: only --yes says yes.
  [[ -t 0 ]] && (( ! ni )) && tty=1

  echo "Company OS needs Python 3.11+ (found: $(python3 -V 2>&1 || echo none))." >&2
  echo "Setup can install Python $PY_VERSION for Company OS only, with uv:" >&2
  echo "  1. uv $UV_VERSION: the installer from $UV_INSTALLER, which downloads the uv" >&2
  echo "     binary from github.com/astral-sh/uv, into $home/bin (skipped if it is there)" >&2
  echo "  2. Python $PY_VERSION: uv downloads it from github.com/astral-sh/python-build-standalone," >&2
  echo "     into $home/python" >&2
  echo "  3. setup then runs with that Python and builds its private venv from it" >&2
  echo "No admin rights are used and nothing system-wide changes: your shell profiles and PATH are left alone." >&2

  if (( dry )); then
    echo "(dry run: nothing was downloaded; setup runs after this step, once Python is there)" >&2
    exit 0
  fi
  if (( yes )); then
    go=1
  elif (( tty )); then
    printf '%s' "Company OS needs Python 3.11+. Install Python $PY_VERSION for Company OS only (no admin rights; nothing system-wide changes) using uv from astral.sh? [Y/n] " >&2
    read -r answer || answer=n
    case "$answer" in ""|y|Y|yes|YES|Yes) go=1 ;; esac
  else
    echo "Not asking (no terminal, or --non-interactive) and no --yes: not installing Python." >&2
  fi
  (( go )) || give_up "Python $PY_VERSION was not installed"

  mkdir -p "$home/bin" || give_up "could not create $home/bin"
  if ! runs_uv; then
    echo "Step 1: downloading uv $UV_VERSION from $UV_INSTALLER into $home/bin" >&2
    fetch_uv
  else
    echo "Step 1: uv is already in $home/bin; reusing it" >&2
  fi
  echo "Step 2: downloading Python $PY_VERSION with uv into $home/python" >&2
  fetch_python
}

# uv $UV_VERSION into $home/bin, replacing an older one.
fetch_uv() {
  local installer="$home/bin/uv-installer.sh"
  curl -LsSf -o "$installer" "$UV_INSTALLER" || give_up "could not download $UV_INSTALLER"
  UV_UNMANAGED_INSTALL="$home/bin" UV_NO_MODIFY_PATH=1 sh "$installer" >&2 \
    || { rm -f "$installer"; give_up "the uv installer failed"; }
  rm -f "$installer"
  runs_uv || give_up "uv was not installed into $home/bin"
}

fetch_python() {
  UV_PYTHON_INSTALL_DIR="$home/python" UV_CACHE_DIR="$home/uv-cache" \
    "$home/bin/uv" python install --no-bin "$PY_VERSION" >&2 \
    || give_up "uv python install $PY_VERSION failed"
}

runs_uv() { [[ -x "$home/bin/uv" ]] && "$home/bin/uv" --version >/dev/null 2>&1; }

# curl fetches uv, Python, Node and the engine installers: stop at the first
# line of work without it, not half way.
need_curl() {
  command -v curl >/dev/null 2>&1 && return 0
  echo "install.sh: curl is needed to fetch Python and Node, and it is not installed." >&2
  if [[ "$(uname -s)" == Darwin ]]; then
    echo "  curl ships with macOS: check that /usr/bin is on your PATH." >&2
  else
    echo "  Install it (sudo apt install curl | sudo dnf install curl | sudo pacman -S curl |" >&2
    echo "  sudo zypper install curl), then run this again." >&2
  fi
  exit 1
}

# The uv and Python this script installed earlier, compared with the pins above:
# older ones are replaced in place; nothing of ours there means nothing to do.
# A Python or Node already on the machine is never touched.
upgrade_managed() {
  local dry="$1" have="" py
  runs_uv || return 0
  read -r _ have _ < <("$home/bin/uv" --version) || true
  if [[ -z "$have" ]]; then
    echo "uv: cannot tell its version; left as it is" >&2
  elif ver_lt "$have" "$UV_VERSION"; then
    if (( dry )); then
      echo "would upgrade uv $have -> $UV_VERSION" >&2
    else
      fetch_uv
      echo "upgraded uv $have -> $UV_VERSION" >&2
    fi
  else
    echo "uv ok ($have)" >&2
  fi
  py="$(managed_python_version)"
  [[ -n "$py" ]] || return 0
  if ver_lt "$py" "$PY_VERSION"; then
    if (( dry )); then
      echo "would upgrade python $py -> $PY_VERSION" >&2
    else
      fetch_python
      echo "upgraded python $py -> $(managed_python_version)" >&2
      # The venv was built from the old one: setup rebuilds it from the new.
      rm -f "$home/venv/.company-ready"
    fi
  else
    echo "python ok ($py)" >&2
  fi
}

dry=0; check=0; work=1
for a in "$@"; do
  case "$a" in
    --dry-run) dry=1 ;;
    --check) check=1; work=0 ;;
    -h|--help|--release-check|--onboard) work=0 ;;
  esac
done
(( work )) && need_curl
(( work )) && upgrade_managed "$dry"

python="$(find_python)" || {
  if (( check )); then
    echo "python: not found; setup would install Python $PY_VERSION for Company OS with uv, after one question (run without --check)" >&2
    exit 0
  fi
  install_python "$@"
  python="$(managed_python)" || give_up "Python $PY_VERSION is not in $home/python after uv installed it"
  echo "Step 3: running setup with $python" >&2
}

exec "$python" "$ROOT/tools/install/setup.py" "$@"
