"""`company amend`: a PM-signed TASK_AMENDED that changes a staffed task's
definition (globs, criteria, deps, group, origin) in place, so a scope change
is one signed, attributable event instead of a reset or a raw log edit."""

from __future__ import annotations

import json
from pathlib import Path

from cliutil import company_root, die, emit, refuse_inside_worker
from eventlog import EventLog, make_event
import gatesig
import staffing
import taskstate


def _csv(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def _criteria(path: str) -> list:
    try:
        criteria = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        die(f"cannot read acceptance criteria from {path}: {exc}", 1)
    if not isinstance(criteria, list):
        die(f"{path} must hold a JSON list of acceptance criteria", 1)
    return criteria


def cmd_amend(args):
    refuse_inside_worker(verb="", group="amend", why=
                         "a task's scope is changed by the PM, never by the work it bounds")
    root = company_root(args)
    reason = (args.reason or "").strip()
    if not reason:
        die("usage: company amend <task> --reason \"...\" — say why the task changes", 1)
    tasks = taskstate.load(root)
    task = tasks.get(args.task) or die(f"no such task {args.task!r} in the event log")
    if task.get("status") == "DONE":
        die(f"{args.task} is DONE: its definition is what was reviewed and merged, "
            f"so it is not amended", 1)

    changes = {}
    if args.owned_globs is not None:
        changes["owned_globs"] = _csv(args.owned_globs)
    if args.forbidden_globs is not None:
        changes["forbidden_globs"] = _csv(args.forbidden_globs)
    if args.acceptance_criteria_file is not None:
        changes["acceptance_criteria"] = _criteria(args.acceptance_criteria_file)
    if args.depends_on is not None:
        changes["depends_on"] = _csv(args.depends_on)
    if args.gate_group is not None:
        changes["gate_group"] = args.gate_group
    if args.origin is not None:
        changes["origin"] = args.origin
    if not changes:
        die("nothing to amend: give at least one of --owned-globs, --forbidden-globs, "
            "--acceptance-criteria-file, --depends-on, --gate-group, --origin", 1)

    sign = gatesig.pm_signer(root)
    if not sign:
        die("cannot sign an amendment here (no signing key): an unsigned one never counts", 2)

    if "owned_globs" in changes and not args.allow_overlap:
        others = [t for t in tasks.values()
                  if t["id"] != args.task and t.get("status") not in taskstate.TERMINAL_STATUSES]
        clashes = [c for c in staffing.predict_overlap(
            [{"id": args.task, "owned_globs": changes["owned_globs"]}, *others])
            if args.task in c["tasks"]]
        if clashes:
            die(f"the new owned globs of {args.task} overlap another open task's: "
                + "; ".join(f"{' / '.join(c['tasks'])}: {', '.join(c['overlapping_globs'])}"
                            for c in clashes)
                + ". Sequence the tasks, or pass --allow-overlap.", 1)

    ev = EventLog(root).append(make_event(
        event="TASK_AMENDED", actor=args.actor or "company-pm", project=task["project"],
        task=args.task, data={"reason": reason, "changes": changes}), finalize=sign)
    taskstate.rebuild(root)
    emit({"ok": True, "task": args.task, "changes": changes, "seq": ev["seq"]})


def register(subparsers):
    p = subparsers.add_parser(
        "amend", help="change a staffed task's globs, criteria, deps, group or origin "
                      "in place (PM-signed TASK_AMENDED)")
    p.add_argument("task")
    p.add_argument("--reason", required=True, help="why the task changes")
    p.add_argument("--owned-globs", help="comma-separated; replaces the task's owned globs")
    p.add_argument("--forbidden-globs", help="comma-separated; replaces the forbidden globs")
    p.add_argument("--acceptance-criteria-file", metavar="F.JSON",
                   help="JSON list; replaces the acceptance criteria")
    p.add_argument("--depends-on", help="comma-separated task ids; replaces the dependencies")
    p.add_argument("--gate-group")
    p.add_argument("--origin", help="the ESC/decision id this task came from")
    p.add_argument("--allow-overlap", action="store_true",
                   help="accept new owned globs that overlap another open task's")
    p.add_argument("--actor")
    p.set_defaults(fn=cmd_amend)
