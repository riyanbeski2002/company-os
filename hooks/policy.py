"""Harness-neutral guard policy (docs/HARNESS-AGNOSTIC-MIGRATION.md §4.6, M2).

The three guards — ownership (writes), secrets (reads), commands (shell) —
used to live inside Claude Code PreToolUse scripts, entangled with Claude's
payload (`tool_name`/`tool_input`) and deny shape (`permissionDecision`). A
worker on any other harness ran with none of them. The policy itself never
depended on Claude: it is a path checked against globs and a command checked
against rules. It lives here now; each harness gets a thin shim that
translates its own hook payload into one of three calls and the returned
reason into its own deny format (guard_paths.py / guard_secrets.py /
protect_branches.py for Claude, guard.py for the others).

Each check returns None to allow, or the deny reason — after recording the
block in the event log (a block nobody can see is not enforcement). Moved
verbatim from the original scripts; their docstrings keep the history.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "company"))


# --- ownership (from guard_paths.py) ------------------------------------------

def check_write(target: str | None) -> str | None:
    """Per-task file ownership (D5). Worker-scoped: inert with $COMPANY_TASK
    unset. Fails closed — an unreadable task view denies, never guesses."""
    task_id = os.environ.get("COMPANY_TASK")
    if not task_id or not target:
        return None

    company_root = Path(os.environ.get("COMPANY_ROOT", ""))
    repo_root = os.environ.get("COMPANY_REPO") or str(company_root.parent)
    if not company_root.is_dir():
        return (f"Company OS ownership guard: COMPANY_ROOT is not readable "
                f"({company_root!r}), so ownership cannot be verified.")

    task_file = company_root / "tasks" / f"{task_id}.json"
    try:
        task = json.loads(task_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return (f"Company OS ownership guard: cannot read the task view for "
                f"{task_id} ({exc}). Denying rather than guessing.")

    import pathrules

    rel = pathrules.relative_to_repo(target, repo_root)
    if rel is None:
        _record_ownership(company_root, task, task_id, target, "outside the repository")
        return (f"Company OS ownership guard: {target} is outside the repository "
                f"({repo_root}). Task {task_id} may only write inside its own worktree.")

    ok, reason = pathrules.check(rel, task.get("owned_globs"), task.get("forbidden_globs"))
    if ok:
        return None

    _record_ownership(company_root, task, task_id, rel, reason)
    return (
        f"Company OS ownership guard: {reason}. "
        f"Task {task_id} owns {task.get('owned_globs')} and is forbidden "
        f"{task.get('forbidden_globs')}. This block is recorded in the event log. "
        f"If this file genuinely needs to change, stop and raise an escalation "
        f"rather than working around the guard."
    )


def _record_ownership(company_root: Path, task: dict, task_id: str, path: str,
                      reason: str) -> None:
    try:
        from eventlog import EventLog, make_event
        EventLog(company_root).append(make_event(
            event="OWNERSHIP_BLOCKED",
            actor=os.environ.get("COMPANY_ACTOR", task.get("owner", "unknown")),
            project=task.get("project", "unknown"),
            task=task_id,
            data={"path": path, "reason": reason,
                  "owned_globs": task.get("owned_globs"),
                  "forbidden_globs": task.get("forbidden_globs")},
        ))
    except Exception:
        # Never let a logging failure convert a denial into an allow.
        pass


# --- secrets (from guard_secrets.py) ------------------------------------------

# Deliberately independent of risk-triggers.yaml's "secrets" trigger: that
# table decides which GATES a task needs, not which physical files an agent
# may look inside regardless of task. Mirrors protect_branches.py's own
# commit-time pattern for the same file classes, so both guards agree on what
# counts as a secret.
SECRET_GLOBS = (
    "**/.env", "**/.env.*", "**/secrets/**", "**/keys/**",
    "**/id_rsa*", "**/*.pem", "**/credentials.json",
    "**/secrets.json", "**/secrets.yaml", "**/secrets.yml",
)




def check_read(target: str | None) -> str | None:
    """No session reads a secret file's contents. Fires in every session,
    not just workers; allows outside any repo (nothing to protect)."""
    if not target:
        return None
    task_id = os.environ.get("COMPANY_TASK")

    import pathrules

    if os.environ.get("COMPANY_ROOT"):
        company_root = Path(os.environ["COMPANY_ROOT"])
        repo_root = os.environ.get("COMPANY_REPO") or str(company_root.parent)
    else:
        repo = pathrules.resolve_repo_context()
        if repo is None:
            return None  # not inside any repo — nothing to protect
        company_root = repo / ".company"
        repo_root = str(repo)

    rel = pathrules.relative_to_repo(target, repo_root)
    if rel is None:
        return None  # reads outside the repo are not a secrets-exposure question

    hit = pathrules.matches_any(rel, SECRET_GLOBS)
    if not hit:
        return None

    _record_secret(company_root, task_id, rel, hit)
    return (
        f"Company OS secrets guard: {rel} matches {hit!r}. Workers may not "
        f"read secret or environment files directly — your test suite and "
        f"application can still consume them at runtime via Bash, but you may "
        f"not view their contents. This block is recorded in the event log. "
        f"If you genuinely need a value from it, raise an escalation."
    )


def _record_secret(company_root: Path, task_id: str | None, path: str, glob: str) -> None:
    try:
        from eventlog import EventLog, make_event
        actor, project = os.environ.get("COMPANY_ACTOR", "unknown"), "unknown"
        if task_id:
            task = json.loads((company_root / "tasks" / f"{task_id}.json").read_text(encoding="utf-8"))
            actor = os.environ.get("COMPANY_ACTOR", task.get("owner", "unknown"))
            project = task.get("project", "unknown")
        EventLog(company_root).append(make_event(
            event="SECRET_READ_BLOCKED",
            actor=actor,
            project=project,
            task=task_id,  # None for a non-worker (PM/advisor) session
            data={"path": path, "glob": glob},
        ))
    except Exception:
        pass


# --- commands (from protect_branches.py) ----------------------------------------

PROTECTED_BRANCHES = ("main", "master", "develop", "integration")

# `guard_secrets.py` blocks the Read/Grep tools; a worker can trivially read
# the same file's contents via Bash instead (`cat .env`, `head secrets.yaml`).
# Deliberately not exhaustive — obfuscated reads (`python3 -c "print(open(...))"`,
# base64 pipelines) are not caught, same pattern-matching caveat as
# ESCAPE_PATTERNS below. This catches the common, unobfuscated shapes.
SECRET_READ_TOOLS = r"(?:cat|less|more|head|tail|od|xxd|strings|bat)"
SECRET_FILE_PATTERN = (
    r"(\.env\b|\.env\.\S*|secrets?\S*\.(?:json|ya?ml)|"
    r"\bsecrets/\S+|\bkeys/\S+\.(?:json|pem|key)|id_rsa\S*|\.pem\b|credentials\.json)"
)

RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bgit\s+push\b.*(--force\b|--force-with-lease\b|\s-f\b)"),
     "force-push"),
    (re.compile(r"\bgit\s+push\b.*\s(?::|\+)"),
     "branch deletion or forced ref update via push refspec"),
    # The refspec spelling (":branch") was caught above but the flag spelling
    # wasn't (verification batch-2, T-160): same irreversible remote deletion.
    (re.compile(r"\bgit\s+push\b.*\s(?:--delete\b|-d\b)"),
     "remote branch or tag deletion via push --delete"),
    (re.compile(r"\bgit\s+push\b[^;&|]*\s(?:--mirror|--prune)\b"),
     "push --mirror/--prune can delete remote branches"),
    # pen_test authorization is enforced in code against this file; an agent
    # must not be able to rewrite the list it is checked against.
    (re.compile(r"(?:>|\btee\b|\bsed\s+-i|(?:^|[;&|]\s*)(?:cp|mv|ln|rm)\s)[^|;&]*authorized-targets\.yaml"),
     "writing config/authorized-targets.yaml (pen_test authorization list) needs Riyan"),
    (re.compile(r"\bPEN_TEST_(?:AUTHORIZED_TARGETS|UNDER_UNITTEST)\s*="),
     "overriding the pen_test authorization list"),
    (re.compile(r"\bgit\s+branch\b.*\s-D\b"),
     "forced branch deletion"),
    (re.compile(r"\bgit\s+reset\b.*--hard\b.*\borigin/(?:%s)\b" % "|".join(PROTECTED_BRANCHES)),
     "hard reset onto a protected branch"),
    (re.compile(r"\bgit\s+checkout\b\s+(?:%s)\b" % "|".join(PROTECTED_BRANCHES)),
     "checking out a protected branch (a task worker stays on its own branch)"),
    # Only root-ish targets. `rm -rf /tmp/scratch` is ordinary work — an earlier
    # version of this rule blocked a reviewer's mutation-testing scratch dir.
    (re.compile(r"\brm\s+(?:-[a-zA-Z]*[rf][a-zA-Z]*\s+)+"
                r"(?:/|~|\$HOME|\.\.?|/[A-Za-z0-9_.-]+)/?\*?(?:\s|$)"),
     "recursive delete of a root, home, or top-level path"),
    (re.compile(r"\b%s\b[^;|&\n]*%s" % (SECRET_READ_TOOLS, SECRET_FILE_PATTERN)),
     "reading a secret or environment file's contents via shell "
     "(the Read/Grep tools are already blocked for this — see guard_secrets.py)"),
    (re.compile(r"\bgit\s+worktree\s+remove\b"),
     "raw worktree removal — use `company cleanup`, which removes only finished "
     "worktrees, checkpoints uncommitted work first, and preserves failed ones"),
]

# D-9: destroying a database is never routine work. There is no "ask"
# outcome in this policy (every rule denies) and, deliberately, no project
# or autonomy setting that can relax these: nothing here reads config, so a
# repo cannot opt itself out. A reset that is genuinely needed is an
# escalation for a human to run.
_DB_CLIENT = (r"\b(?:psql|pgcli|mysql|mariadb|mycli|sqlite3|sqlcmd|clickhouse-client|"
              r"cockroach\s+sql|prisma\s+db\s+execute|supabase\s+db\s+(?:query|execute)|"
              r"mongosh?|redis-cli)\b")
_DB_DESTROY_SQL = (r"\b(?:drop\s+(?:database|schema|table)\b|"
                   r"truncate\s+(?:table\s+)?[\w\"`]|(?:dropDatabase|flush(?:all|db))\b)")
# A volume name with a database word as one of its -/_/. separated parts:
# `myapp_postgres_data`, `db-data`; not `pgadmin_cache`.
_DB_VOLUME = (r"(?:^|[\s_.-])(?:postgres(?:ql)?|pg(?:data)?|mysql|mariadb|mongo(?:db)?|"
              r"supabase|db|database)(?=[\s_.-]|$)")


def _segments(command: str) -> list[str]:
    """The command split into the parts the shell runs separately — on
    unquoted `;`, `&&`, `||`, `&` and newlines — so a client in one part and
    a DROP in another (`rg 'drop schema' && psql -l`) is not one statement.
    A pipeline stays whole: `echo 'TRUNCATE t' | psql` feeds the client. A
    heredoc's body stays with the command that reads it."""
    segs, cur, quote, i, heredocs = [], [], None, 0, []
    n = len(command)
    while i < n:
        ch = command[i]
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            elif ch == "\\" and quote == '"' and i + 1 < n:
                cur.append(command[i + 1])
                i += 1
        elif ch in "'\"":
            quote = ch
            cur.append(ch)
        elif ch == "\\" and i + 1 < n:
            cur.append(command[i:i + 2])
            i += 1
        elif command.startswith("<<", i) and not command.startswith("<<<", i):
            m = re.match(r"<<-?\s*(['\"]?)([\w.-]+)\1", command[i:])
            if m:
                heredocs.append(m.group(2))
                cur.append(m.group(0))
                i += len(m.group(0))
                continue
            cur.append(ch)
        elif ch == "\n" and heredocs:
            # The body runs to each delimiter line in turn, all one segment.
            rest = command[i + 1:].split("\n")
            used = 0
            for line in rest:
                used += 1
                cur.append("\n" + line)
                if heredocs and line.strip() == heredocs[0]:
                    heredocs.pop(0)
                    if not heredocs:
                        break
            i += 1 + sum(len(x) + 1 for x in rest[:used]) - 1
            heredocs = []
            continue
        elif ch in ";\n" or command.startswith(("&&", "||"), i) or \
                (ch == "&" and not command.startswith("&>", i)
                 and (i == 0 or command[i - 1] not in "<>&")):
            segs.append("".join(cur))
            cur = []
            if command.startswith(("&&", "||"), i):
                i += 1
        else:
            cur.append(ch)
        i += 1
    segs.append("".join(cur))
    return [x for x in segs if x.strip()]


class _PerSegment:
    """A RULES pattern that must match within one segment (_segments)."""

    def __init__(self, pattern: str):
        self.pattern = re.compile(pattern)

    def search(self, command: str):
        # Match the command, not text it carries: a quoted grep pattern or a
        # commit message naming a DB command is not a database operation
        # (finos, 2026-11-20). Quoted text only counts where the segment
        # really invokes a database client: `psql -c 'DROP TABLE x'`.
        for seg in _segments(command):
            bare = _QUOTED.sub(" ", seg)
            m = self.pattern.search(bare)
            if m is None and _DB_CLIENT_RE.search(bare):
                m = self.pattern.search(seg)
            if m:
                return m
        return None


_QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
_DB_CLIENT_RE = re.compile(_DB_CLIENT, re.I)


class _GitCommitSecret:
    """A RULES entry for `git add` / `git commit` naming a secret file. It
    judges the git command's own arguments, segment by segment: a commit
    message or -F file that mentions `.env`, or a `.env` written by another
    command on the same line (`git commit -m wip; echo X > .env`), is not a
    secret being committed."""

    _GIT = re.compile(
        r"^\s*(?:[(){]\s*|(?:then|do|else|if|while|until|time|!)\s+)*"
        r"(?:\w+=(?:\"(?:\\.|[^\"\\])*\"|'[^']*'|\S*)\s+)*"
        r"git\s+(?:commit|add)\b")
    # -m/--message/-F/--file and its value, also inside a cluster (`-am wip`).
    _MESSAGE = re.compile(
        r"(?<!\S)(?:--(?:message|file)(?:=|\s+)|-[a-zA-Z]*[mF]\s*)"
        r"(?:\"(?:\\.|[^\"\\])*\"|'[^']*'|\S+)")
    _SECRET = re.compile(
        r"\.env\b|\.env\.|id_rsa|\.pem\b|credentials\.json|secrets?\.(?:json|ya?ml)")

    def search(self, command: str):
        for seg in _segments(command):
            if self._GIT.match(seg):
                m = self._SECRET.search(self._MESSAGE.sub(" ", seg))
                if m:
                    return m
        return None


class _HookSkip:
    """A RULES entry, worker sessions only: a git command that skips the
    repo's hooks (`commit --no-verify`/`-n`, `-c core.hooksPath=...`,
    `git config core.hooksPath`). The pre-commit hook runs the suite; TA-02
    (26 Nov) committed with --no-verify when it failed. Judged on the git
    command's own words, so a message that mentions -n is not a skip."""

    _SKIPS_HOOKS = {"commit", "merge", "am", "rebase", "cherry-pick", "revert"}
    _COMMIT_VALUE_FLAGS = set("mFCct")

    def search(self, command: str):
        if not os.environ.get("COMPANY_TASK"):
            return None  # the PM and advisors are not restricted
        for seg in _segments(command):
            try:
                lex = shlex.shlex(seg, posix=True, punctuation_chars=True)
                lex.whitespace_split = True
                words = list(lex)
            except ValueError:  # unbalanced quote: judge the raw words
                words = seg.split()
            hit = self._judge(words)
            if hit:
                return hit
        return None

    def _judge(self, words: list[str]):
        starts = [i for i, w in enumerate(words) if w == "git" or w.endswith("/git")]
        for i in starts:
            j = i + 1
            while j < len(words) and words[j].startswith("-"):
                opt = words[j]
                if opt in ("-c", "-C") and j + 1 < len(words):
                    if opt == "-c" and words[j + 1].lower().startswith("core.hookspath"):
                        return opt
                    j += 2
                    continue
                if opt.startswith("-c") and opt[2:].lower().startswith("core.hookspath"):
                    return opt
                j += 1
            if j >= len(words):
                continue
            sub, args = words[j], words[j + 1:]
            if sub == "config" and any(a.lower() == "core.hookspath" for a in args):
                return sub
            if sub not in self._SKIPS_HOOKS:
                continue
            skip_next = False
            for a in args:
                if skip_next:
                    skip_next = False
                    continue
                if a in ("--message", "--file", "--reuse-message", "--reedit-message",
                         "--template", "--author", "--date", "--cleanup"):
                    skip_next = True
                    continue
                if a == "--no-verify":
                    return a
                if sub == "commit" and re.fullmatch(r"-[A-Za-z]+", a):
                    for k, ch in enumerate(a[1:]):
                        if ch == "n":
                            return a
                        if ch in self._COMMIT_VALUE_FLAGS:
                            skip_next = k == len(a) - 2  # value is the next word
                            break
                if a in ("&&", "||", "|", ";"):
                    break
        return None


class _SymlinkEscape:
    """A RULES entry, worker sessions only: a symlink whose target is outside
    the worktree. Incident: a sandboxed worker that could not `pnpm install`
    linked the worktree's node_modules to the main checkout's; a later install
    in the worktree would have purged the MAIN checkout's packages. Judges each
    command's own tokens (so `grep 'ln -s /x'` or a commit message naming one
    is not a command) and, like the rest of this file, is a pattern check, not
    a sandbox: a link made by a script file is not seen."""

    _OPERATOR = re.compile(r"^[;&|()<>]+$")
    _PREFIX = frozenset(("then", "do", "else", "if", "while", "until", "time", "!",
                         "{", "}", "sudo", "command", "env", "exec", "nohup"))
    _SHELL = re.compile(r"^(?:ba|z|da)?sh$")
    _PYTHON = re.compile(r"^python[\d.]*$")
    # os.symlink / Path.symlink_to / fs.symlinkSync whose first argument — the
    # link's target — is an absolute or ~ path.
    _SYMLINK_CALL = re.compile(r"symlink(?:_to|Sync)?\(\s*[rbfu]*[\"'](?:/|~)")

    def search(self, command: str):
        if not os.environ.get("COMPANY_TASK"):
            return None  # the PM and advisors are not restricted
        for seg in _segments(command):
            try:
                lex = shlex.shlex(seg, posix=True, punctuation_chars=True)
                lex.whitespace_split = True
                tokens = list(lex)
            except ValueError:  # unbalanced quote: judge the raw words
                tokens = seg.split()
            words: list[str] = []
            for tok in tokens + [";"]:
                if not self._OPERATOR.match(tok):
                    words.append(tok)
                    continue
                if self._escapes(words):
                    return True
                words = []
        return None

    def _escapes(self, words: list[str]) -> bool:
        while words and (words[0] in self._PREFIX or re.match(r"\w+=", words[0])):
            words = words[1:]
        if not words:
            return False
        name, args = os.path.basename(words[0]), words[1:]
        flags = [a for a in args if a.startswith("-") and a != "--"]
        if name == "ln":
            if not any(f == "--symbolic" or re.match(r"-[a-zA-Z]*s", f) for f in flags):
                return False
            operands = [a for a in args if not a.startswith("-")]
            # `ln -s TARGET... LINK` (or `-t DIR`); a lone operand is the target.
            targets = operands if len(operands) < 2 or any(
                f.startswith("--target-directory") or re.match(r"-[a-zA-Z]*t", f)
                for f in flags) else operands[:-1]
            return any(t.startswith(("/", "~")) or ".." in t.split("/") for t in targets)
        if name == "cp":
            return any(f == "--symbolic-link" or re.match(r"-[a-zA-Z]*s", f) for f in flags)
        if self._PYTHON.match(name) or name in ("node", "nodejs"):
            return (any(f in ("-c", "-e", "-p", "--eval", "--print") for f in flags)
                    and any(self._SYMLINK_CALL.search(a) for a in args))
        if self._SHELL.match(name):  # bash -c 'ln -s /x y'
            return any(re.match(r"-[a-zA-Z]*c$", a) and bool(self.search(args[i + 1]))
                       for i, a in enumerate(args[:-1]))
        return False


DB_RULES: list[tuple] = [
    (_PerSegment(r"\bsupabase\s+db\s+reset\b"),
     "destructive database operation (supabase db reset)"),
    (_PerSegment(r"\bsupabase\s+stop\b.*--no-backup\b"),
     "destructive database operation (supabase stop --no-backup)"),
    (_PerSegment(r"\bdropdb\b"), "destructive database operation (dropdb)"),
    # Client and statement in the same segment, either order, across a
    # pipe or a heredoc: `psql -c "DROP TABLE x"`, `echo 'truncate t' | psql`.
    (_PerSegment(r"(?is)^(?=.*%s)(?=.*%s)" % (_DB_CLIENT, _DB_DESTROY_SQL)),
     "destructive database operation (DROP/TRUNCATE/dropDatabase/FLUSHALL "
     "sent to a database client)"),
    # A script's statements are invisible to this guard, so running one is
    # refused outright: `psql -f x.sql`, `mysql app < dump.sql`.
    (_PerSegment(r"\bpsql\b.*\s(?:-f\s*\S|--file[=\s])"),
     "destructive database operation (psql -f runs a script this guard can't see)"),
    (_PerSegment(r"(?s)%s.*(?<!<)<(?!<)\s*\S+\.sql\b" % _DB_CLIENT),
     "destructive database operation (a .sql file redirected into a database client)"),
    (_PerSegment(r"\bprisma\s+migrate\s+reset\b"),
     "destructive database operation (prisma migrate reset)"),
    (_PerSegment(r"\bprisma\s+db\s+push\b.*\s--(?:force-reset|accept-data-loss)\b"),
     "destructive database operation (prisma db push --force-reset/--accept-data-loss)"),
    (_PerSegment(r"\b(?:rails|rake)\b.*\bdb:(?:drop|reset|purge|schema:load|truncate_all)\b"),
     "destructive database operation (rails db:drop/reset/schema:load/truncate_all)"),
    (_PerSegment(r"\b(?:manage\.py|django-admin)\s+(?:\S+\s+)*?flush\b"),
     "destructive database operation (django manage.py flush)"),
    (_PerSegment(r"(?i)\bdocker\s+volume\s+rm\b.*%s" % _DB_VOLUME),
     "destructive database operation (removing a database's docker volume)"),
    (_PerSegment(r"\bdocker\s+volume\s+prune\b"),
     "destructive database operation (docker volume prune deletes database volumes)"),
    (_PerSegment(r"\bdocker(?:\s+|-)compose\b.*\sdown\b.*\s(?:-v|--volumes)\b"),
     "destructive database operation (docker compose down -v deletes database volumes)"),
]
RULES += DB_RULES


class _OutsideQuotedArg:
    """A RULES pattern that does not fire on text quoted as an argument to a
    command that won't execute it: a commit message naming a forbidden
    command, or a `company run --why "..."` describing what a probe tried
    (27 Nov: three launches and three worker commands blocked this way). A
    match inside quotes still counts where the segment's command runs its
    arguments as code (sh -c, eval, python -c, ssh, ...)."""

    _EXECUTES = re.compile(
        r"^(?:sudo|env|nohup|time|xargs|eval|exec|ssh|watch|timeout|"
        r"(?:ba|z|da|k)?sh|python[\d.]*|node|perl|ruby|deno|bun|npx|pnpm|yarn)$")
    _ASSIGN = re.compile(r"^\w+=")

    def __init__(self, pattern: re.Pattern[str]):
        self.pattern = pattern

    def _command_word(self, seg: str) -> str:
        for word in seg.replace("(", " ").replace("{", " ").split():
            if self._ASSIGN.match(word) or word in ("!", "then", "do", "else", "if"):
                continue
            return word.rsplit("/", 1)[-1]
        return ""

    # Quoted text piped into an interpreter runs: `echo "..." | sh`.
    _PIPED_INTO = re.compile(
        r"\|\s*(?:\S*/)?(?:(?:ba|z|da|k)?sh|eval|xargs|python[\d.]*|node|perl|ruby)\b")

    def _inert_spans(self, seg: str) -> list[tuple[int, int]]:
        """Quoted spans the shell passes on as plain text: single quotes, and
        double quotes with no command substitution inside."""
        return [m.span() for m in _QUOTED.finditer(seg)
                if m.group(0)[0] == "'" or not ("$(" in m.group(0) or "`" in m.group(0))]

    def search(self, command: str):
        for seg in _segments(command):
            executes = bool(self._EXECUTES.match(self._command_word(seg))) or \
                bool(self._PIPED_INTO.search(_QUOTED.sub(" ", seg)))
            spans = [] if executes else self._inert_spans(seg)
            for m in self.pattern.finditer(seg):
                if not any(a <= m.start() and m.end() <= b for a, b in spans):
                    return m
        return None


# Rules whose command is a plain git/read-tool invocation: judged outside
# quoted arguments. The rest keep matching the raw command line.
RULES[:] = [
    (_OutsideQuotedArg(p) if isinstance(p, re.Pattern) and (
        "push" in lbl or lbl.startswith("reading a secret")) else p, lbl)
    for p, lbl in RULES]
RULES.append((_GitCommitSecret(), "committing a secret or environment file"))
RULES.append((_HookSkip(), "skipping the repo's git hooks (--no-verify / core.hooksPath): "
               "the pre-commit hook is the suite; if it fails, report blocked"))
RULES.append((_SymlinkEscape(),
              "symlink leaving the worktree: a later install or cleanup in the worktree "
              "would act on the target (install the dependency in the worktree, or stop "
              "and report blocked)"))


# Absolute-path write targets. The ownership hook only sees Write/Edit/
# NotebookEdit, so without this a worker could write anywhere via a shell
# redirect. This catches the common shapes; it is NOT a complete sandbox —
# see the "residual gap" note in the README.
#
# `cd` is deliberately NOT a write pattern: it's pure navigation, and the
# capability-registry workflow (external/<id>/, skills/<id>/) requires every
# worker to be able to `cd` into the MAIN checkout to read vetted capabilities
# there — that's the whole point of COMPANY_MAIN_REPO always pointing at it
# regardless of which worktree launched the worker. $CLAUDE_PLUGIN_ROOT is the
# main checkout too, except on self-hosted launches where it is a committed
# snapshot outside the repo (worker.launch_plugin_root), so COMPANY_PLUGIN_ROOT
# gets the same cd allowance. A worker's writes are still fully blocked outside its
# worktree by the ownership hook (Write/Edit/NotebookEdit) and by the write
# patterns below for the shell-redirect escape those tools don't see — cd
# alone changes no bytes, so it gets its own, more permissive allowlist.
WRITE_ESCAPE_PATTERNS = [
    re.compile(r">>?\s*(/[^\s;|&>]+)"),                 # > /abs  and  >> /abs
    re.compile(r"\btee\s+(?:-a\s+)?(/[^\s;|&]+)"),      # tee /abs
    re.compile(r"\b(?:cp|mv|install)\s+[^;|&]*?\s(/[^\s;|&]+)\s*(?:$|[;|&])"),
]
CD_PATTERN = re.compile(r"\bcd\s+(/[^\s;|&]+)")

# Writable-anyway locations: scratch space a reviewer or test run legitimately
# uses, and the event log the worker is required to append to.
ESCAPE_ALLOW_PREFIXES = ("/tmp/", "/private/tmp/", "/var/folders/", "/dev/")


def find_escape(command: str, worktree: str, company_root: str, main_repo: str = "",
                plugin_root: str = "") -> str | None:
    for pattern in WRITE_ESCAPE_PATTERNS:
        for target in pattern.findall(command):
            path = os.path.normpath(target)
            if path.startswith(ESCAPE_ALLOW_PREFIXES) or path in ("/dev/null",):
                continue
            if worktree and (path == worktree or path.startswith(worktree + "/")):
                continue
            if company_root and (path == company_root or path.startswith(company_root + "/")):
                continue
            return path
    for target in CD_PATTERN.findall(command):
        path = os.path.normpath(target)
        if path.startswith(ESCAPE_ALLOW_PREFIXES) or path in ("/dev/null",):
            continue
        if worktree and (path == worktree or path.startswith(worktree + "/")):
            continue
        if company_root and (path == company_root or path.startswith(company_root + "/")):
            continue
        if main_repo and (path == main_repo or path.startswith(main_repo + "/")):
            continue
        # the launch's --plugin-dir: a snapshot outside the repo on self-hosted
        # launches, read via $CLAUDE_PLUGIN_ROOT exactly like the main repo
        if plugin_root and (path == plugin_root or path.startswith(plugin_root + "/")):
            continue
        return path
    return None



def check_command(command: str | None) -> str | None:
    """Deterministic shell guardrails. RULES fire in every session; the
    worktree-escape check only where there IS a worktree (a spawned worker)."""
    command = command or ""
    task_id = os.environ.get("COMPANY_TASK")

    if task_id:
        worktree = os.path.normpath(os.environ.get("COMPANY_REPO", "")) if os.environ.get("COMPANY_REPO") else ""
        croot = os.path.normpath(os.environ.get("COMPANY_ROOT", "")) if os.environ.get("COMPANY_ROOT") else ""
        main_repo = os.path.normpath(os.environ.get("COMPANY_MAIN_REPO", "")) if os.environ.get("COMPANY_MAIN_REPO") else ""
        plugin_root = os.path.normpath(os.environ["COMPANY_PLUGIN_ROOT"]) if os.environ.get("COMPANY_PLUGIN_ROOT") else ""
        escaped = find_escape(command, worktree, croot, main_repo, plugin_root)
        if escaped:
            _record_command(task_id, command, "shell write outside the worktree")
            return (
                f"Company OS worktree guard: this command writes to {escaped}, which is "
                f"outside your worktree ({worktree}). Your entire working copy is the "
                f"worktree; use a path inside it, or /tmp for scratch. This block is "
                f"recorded in the event log."
            )

    for pattern, label in RULES:
        if pattern.search(command):
            _record_command(task_id, command, label)
            return (
                f"Company OS branch guard: blocked {label}. "
                f"This is a hard guardrail, not a preference — it is recorded in "
                f"the event log. If this action is genuinely required, raise an "
                f"escalation instead of rephrasing the command."
            )
    return None


def _record_command(task_id: str | None, command: str, label: str) -> None:
    try:
        from eventlog import EventLog, make_event
        import pathrules
        if os.environ.get("COMPANY_ROOT"):
            root = Path(os.environ["COMPANY_ROOT"])
        else:
            repo = pathrules.resolve_repo_context()
            if repo is None:
                return
            root = repo / ".company"
        actor, project = os.environ.get("COMPANY_ACTOR", "unknown"), "unknown"
        if task_id:
            task = json.loads((root / "tasks" / f"{task_id}.json").read_text(encoding="utf-8"))
            actor = os.environ.get("COMPANY_ACTOR", task.get("owner", "unknown"))
            project = task.get("project", "unknown")
        EventLog(root).append(make_event(
            event="BRANCH_GUARD_BLOCKED",
            actor=actor,
            project=project,
            task=task_id,  # None for a non-worker (PM/advisor) session
            data={"rule": label, "command": command[:500]},
        ))
    except Exception:
        pass
