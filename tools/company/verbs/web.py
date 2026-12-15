"""`company web` — the web command center (webcc/): a server on 127.0.0.1 for a
browser on this machine. It prints the URL, whose #t= fragment carries the token
that authorises the one write (resolve); nothing leaves the machine."""

from __future__ import annotations

from pathlib import Path

from cliutil import die
from tui.backend import CompanyCLI
from webcc import server


def cmd_web(args):
    try:
        srv = server.CommandCenter(args.host, args.port, CompanyCLI(Path.cwd()))
    except ValueError as exc:  # a bind other than 127.0.0.1
        die(str(exc), 2)
    except OSError as exc:
        die(f"cannot listen on {args.host}:{args.port}: {exc}", 1)
    print(f"company web: {srv.url}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    raise SystemExit(0)


def register(subparsers):
    p = subparsers.add_parser(
        "web", help="the web command center, on 127.0.0.1: every repo's inbox, board, "
                    "agents and pipeline in a browser; resolving an escalation is its one write")
    p.add_argument("--port", type=int, default=0, help="port to listen on (default: a free one)")
    p.add_argument("--host", default=server.LOOPBACK,
                   help=f"only {server.LOOPBACK} is accepted; anything else is refused")
    p.set_defaults(fn=cmd_web)
