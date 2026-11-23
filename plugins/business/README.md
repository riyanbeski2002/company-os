# company-os-business

Optional business roles, split out of company-os core so a repo that only ships
software does not load them.

| Role | What it does |
|---|---|
| `finance-analyst` | Deal and finance deliverables: DCF, LBO, comps, 3-statement models, pitch decks. |
| `legal-analyst` | Contract and NDA review against a negotiation playbook. Assists, never replaces, licensed counsel. |

Both are Tier-1 roles (no worktree). The capability map and playbooks still
route to them by role name (`financial_modeling`, `legal_review`,
`compliance_flag`); they only resolve once the plugin is loaded.

## Use

Load the plugin for one session:

```
claude --plugin-dir <repo>/plugins/business
```

Or make the roles available everywhere by symlinking the two files into your
user scope:

```
ln -s <repo>/plugins/business/agents/finance-analyst.md ~/.claude/agents/finance-analyst.md
ln -s <repo>/plugins/business/agents/legal-analyst.md   ~/.claude/agents/legal-analyst.md
```
