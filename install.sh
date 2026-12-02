#!/usr/bin/env bash
# Set up Company OS on macOS, Linux or WSL2. Run it with --help for the flags,
# or --dry-run to see every change first.
#
# This file only finds a new enough python3; tools/install/setup.py does the
# rest: choose an engine, check prerequisites, make the private Python venv
# (PyYAML, Textual), accept the terms, set up the provider, add `company` to
# PATH, wire the engine and check the result.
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

# The private venv's python (tools/install/pyvenv.py) once setup has made it:
# it may be newer than the system python3, which can be a fresh Mac's 3.9.
venv="${COMPANY_HOME:-${HOME:-}/.company}/venv"
python=python3
if [[ -x "$venv/bin/python" && -f "$venv/.company-ready" ]]; then
  python="$venv/bin/python"
fi

if ! "$python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
  echo "Company OS needs python3 3.11 or newer (this one is $("$python" -V 2>&1 || echo missing))." >&2
  echo "Install it, then run this again:" >&2
  if [[ "$(uname -s)" == Darwin ]]; then
    echo "  brew install python@3.12   (then open a new shell)" >&2
    echo "  or the installer from https://www.python.org/downloads/macos/" >&2
  elif command -v dnf >/dev/null 2>&1; then
    echo "  sudo dnf install python3" >&2
  else
    echo "  sudo apt install python3   (Ubuntu 24.04 and Debian 12 ship 3.11 or newer)" >&2
  fi
  exit 1
fi

exec "$python" "$ROOT/tools/install/setup.py" "$@"
