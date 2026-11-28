"""`company consent free-tier`: a human's typed agreement, recorded as a
PM-signed FREE_TIER_CONSENT, that a free-tier provider may receive this repo's
code. providers.check_eligibility refuses the provider without it."""

from __future__ import annotations

import sys

from cliutil import company_root, die, emit, load_project, refuse_inside_worker
from eventlog import EventLog, make_event
import gatesig
import providers


def _provider(root, name):
    """The named free_tier provider, else the one the project routes to."""
    try:
        cfg = providers.load_config(root)
    except providers.ProviderError as exc:
        die(str(exc), 2)
    free = {n for n, s in (cfg.get("providers") or {}).items() if s.get("free_tier")}
    if name:
        if name not in free:
            die(f"{name!r} is not a free_tier provider in providers.yaml", 1)
        return name
    routed = {n for n in [cfg.get("default"), *(cfg.get("roles") or {}).values()] if n in free}
    if len(routed) != 1:
        die("this project routes to " + (", ".join(sorted(routed)) or "no free_tier provider")
            + ": name one with --provider", 1)
    return routed.pop()


def _at_terminal() -> bool:
    """Both ends on a terminal: a `yes` piped in by a script or an agent's shell
    is not a person's."""
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):  # a stream that is absent or closed
        return False


def cmd_consent_free_tier(args, input_fn=input):
    refuse_inside_worker("free-tier", group="consent",
                         why="consent is a human's own, typed at a terminal, never the "
                             "work's that would benefit from it")
    if not _at_terminal():
        die("`company consent free-tier` needs a person at a terminal: stdin and stdout "
            "must both be a TTY, and piped input is refused. Run it yourself.", 2)
    root = company_root(args)
    provider = _provider(root, args.provider)
    revoke = args.revoke
    print(providers.FREE_TIER_NOTICE.read_text(encoding="utf-8"))
    print(f"Repo:     {root.parent}")
    print(f"Provider: {provider}")
    print(f"\nType `yes` to {'withdraw consent for' if revoke else 'agree for'} this repo "
          f"and provider: ", end="", flush=True)
    try:
        answer = input_fn()
    except EOFError:
        answer = ""
    if answer != "yes":
        die("not recorded: only an exact `yes` counts", 1)
    sign = gatesig.pm_signer(root)
    if not sign:
        die("cannot sign consent here (no signing key): an unsigned one never counts", 2)
    ev = EventLog(root).append(make_event(
        event="FREE_TIER_CONSENT", actor=args.actor or "company-pm",
        project=load_project(root, args.project),
        data={"provider": provider, "granted": not revoke,
              "notice_sha256": providers.notice_sha256()}), finalize=sign)
    emit({"ok": True, "provider": provider, "granted": not revoke, "seq": ev["seq"]})


def register(subparsers):
    consent = subparsers.add_parser(
        "consent", help="record this repo's consent to something a human must agree to")
    sub = consent.add_subparsers(dest="consent_cmd", required=True)
    free = sub.add_parser(
        "free-tier", help="agree (or --revoke) that a free-tier provider may receive this "
                          "repo's code")
    free.add_argument("--provider", help="default: the free_tier provider the project routes to")
    free.add_argument("--revoke", action="store_true", help="withdraw a consent given earlier")
    free.add_argument("--project")
    free.add_argument("--actor")
    free.set_defaults(fn=cmd_consent_free_tier)
