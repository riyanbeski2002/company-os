# config: policy tables

YAML the CLI and hooks read. A project may override a file in `.company/config/`
(see each file's header for whether it can only add). This file routes; it holds no rules.

Job: tell you which table to change and who reads it. Inputs: the YAML file and its
reader in the table. Check: the reader's `tests/test_<module>.py`, then `tools/test.sh`.

| File | Read by | Kind |
|---|---|---|
| `quality-gates.yaml` | `tools/company/taskstate.py`, `tools/company/cli.py` | Hand-edited. Gate events and who may author them. |
| `risk-triggers.yaml` | `tools/company/staffing.py`, `hooks/policy.py` | Hand-edited. Table-driven mandatory gates. |
| `staffing.yaml` | `tools/company/staffing.py`, `tools/company/worker.py` | Hand-edited. Model and effort by tier. |
| `budgets.yaml` | `tools/company/cli.py`, `tools/company/slots.py` | Hand-edited. Concurrency cap and kill switch. |
| `authority.yaml` | `tools/company/authority.py` | Hand-edited. What an agent may do alone. A project can add, never remove. |
| `harness.yaml` | `tools/company/harness.py`, `tools/company/adapters/__init__.py` | Hand-edited. Engine registry per role. |
| `providers.yaml` | `tools/company/providers.py` | Hand-edited. Bring-your-own-key providers; never put a key in it. |
| `playbooks.yaml` | `tools/capability_router.py` | Hand-edited. How a kind of goal becomes a route. |
| `capability-map.yaml` | `tools/capability_router.py` | Hand-curated. When to use a capability, and when not. |
| `capability-registry.yaml` | `tools/capability.py`, `tools/company/teams.py` | Hand-edited. What has been vetted. |
| `capability-index.yaml` | `tools/capability.py`, `tools/company/staffing.py` | **Generated** by `tools/build_capability_index.py`. Do not hand-edit. |
