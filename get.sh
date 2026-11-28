#!/usr/bin/env bash
# Fetch Company OS and run its setup:
#   curl -fsSL https://raw.githubusercontent.com/riyanbeski2002/company-os/main/get.sh | bash
# Arguments go to install.sh (with a pipe: `... | bash -s -- --dry-run`).
set -euo pipefail

fail() { echo "get.sh: $*" >&2; exit 1; }

# One function, called on the last line: a half-downloaded script runs nothing.
main() {
  local repo="${COMPANY_OS_REPO:-https://github.com/riyanbeski2002/company-os.git}"
  local dir="${COMPANY_OS_DIR:-$HOME/.company-os}"

  command -v git >/dev/null 2>&1 \
    || fail "git is not installed (macOS: xcode-select --install; Ubuntu: sudo apt install git; Fedora: sudo dnf install git)"
  command -v python3 >/dev/null 2>&1 \
    || fail "python3 is not installed (macOS: brew install python@3.12; Ubuntu: sudo apt install python3; Fedora: sudo dnf install python3)"

  if [[ -e "$dir" ]]; then
    # .git itself, not `rev-parse`: that also answers yes inside a repo above it.
    [[ -e "$dir/.git" ]] \
      || fail "$dir exists and is not a git checkout. Move it aside, or set COMPANY_OS_DIR."
    git -C "$dir" pull --ff-only || fail "could not fast-forward $dir; resolve it by hand"
  else
    git clone "$repo" "$dir"
  fi

  # A copy whose commercial-licence contact was never filled in is not a
  # release (`install.sh --release-check`): never hand it out silently.
  if grep -qs COMMERCIAL_CONTACT_PLACEHOLDER "$dir/LICENSE"; then
    echo "get.sh: WARNING: this copy is not a release: its LICENSE names no commercial-licence contact yet." >&2
  fi

  # Piped from curl, stdin is this script: give setup the terminal back.
  if [[ ! -t 0 ]] && { : </dev/tty; } 2>/dev/null; then
    exec "$dir/install.sh" "$@" </dev/tty
  fi
  exec "$dir/install.sh" "$@"
}

main "$@"
