# tools/install: installer and engine wiring

What `./install.sh` runs (via `setup.py`) and the per-engine wiring behind
`company pm` and `company engine`. This file routes; it holds no rules.

Job: find the install step for a change. Inputs: the machine (OS, Node, Python,
engine CLIs). Check: `tests/test_install_setup.py`, `tests/test_deps_manifest.py`,
`tests/test_engines.py`, then `sh tools/test.sh --smoke`.

| Module | Job |
|---|---|
| `setup.py` | The one setup command; sequences the rest. |
| `deps.py` | The one list of what Company OS needs and how setup provides it. |
| `prereqs.py` | What the machine must have before anything changes. |
| `sysdeps.py` | OS-package-manager dependencies. |
| `pyvenv.py` | The private Python environment in the machine home. |
| `nodecheck.py`, `nodeinstall.py` | Company OS's own Node; the gate for FreeLLMAPI. |
| `freellmapi.py` | Installs FreeLLMAPI. |
| `engines/` | One file per engine (`claude`, `codex`, `opencode`, `agy`); `engines/__init__.py` dispatches. Contract: `docs/terminal-app/ENGINES.md`. |

Every step must be idempotent: a second `./install.sh` run changes nothing. Tests:
`tests/test_install_python.py`, `tests/test_install_node.py`, `tests/test_install_system.py`,
`tests/test_install_venv.py`.
