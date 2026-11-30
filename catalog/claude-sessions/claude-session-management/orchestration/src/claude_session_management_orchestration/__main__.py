from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import core, install, rebuild, retire


def emit(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, sort_keys=True))


def render(result: dict) -> str:
    """A listing for a person. Decisions use the JSON form."""
    lines = []
    for family in result["families"]:
        state = "ok  " if family["eligible"] else "skip"
        lines.append(f"{state} {len(family['members']):3} sessions {family['turns']:5} turns "
                     f"{family['evidence_bytes'] // 1024:6} KB  {'; '.join(family['not_eligible'])}")
        for member in family["members"]:
            mark = " " if member.get("structurally_clean") else "*"
            lines.append(f"     {member['session'].removeprefix('local_')[:8]} {mark} "
                         f"{member.get('turns', 0):4} turns  {member.get('title') or ''}")
    members = sum(len(f["members"]) for f in result["families"])
    lines.append(f"{len(result['families'])} families, {members} sessions, "
                 f"{sum(f['turns'] for f in result['families'])} turns, "
                 f"{sum(f['evidence_bytes'] for f in result['families']) // 1024} KB of evidence "
                 f"(* spans several files or holds inherited records)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="claude-sessions")
    parser.add_argument("--projects-dir", type=Path)
    parser.add_argument("--app-sessions-dir", type=Path)
    subcommands = parser.add_subparsers(dest="command", required=True)

    inventory = subcommands.add_parser("inventory")
    scope = inventory.add_mutually_exclusive_group(required=True)
    scope.add_argument("--all", action="store_true")
    scope.add_argument("--project", type=Path)
    scope.add_argument("--session")
    inventory.add_argument("--format", choices=["json", "text"], default="json")

    inspect = subcommands.add_parser("inspect")
    inspect.add_argument("session", nargs="?")
    inspect.add_argument("--continue", dest="continuation")
    inspect.add_argument("--window-bytes", type=int, default=262144)
    inspect.add_argument("--assistant", choices=["final", "all"], default="final")
    inspect.add_argument("--max-chars", type=int, default=4000)

    subcommands.add_parser("plan")

    build = subcommands.add_parser("build")
    build.add_argument("--out", type=Path, required=True)

    for name in ("verify", "install", "readback", "sources", "sweep"):
        subcommands.add_parser(name).add_argument("staging", type=Path)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    try:
        if (args.projects_dir is None) != (args.app_sessions_dir is None):
            raise core.InputError("pass both --projects-dir and --app-sessions-dir, or neither")
        store = core.Store.default() if args.projects_dir is None else core.Store(
            projects=args.projects_dir, app_sessions=args.app_sessions_dir)
        if args.command == "inventory":
            result = core.inventory(store, session=args.session, project=args.project,
                                    current_cli_session=os.environ.get("CLAUDE_CODE_SESSION_ID"))
            if args.format == "text":
                print(render(result))
                return 0
        elif args.command == "inspect":
            if (args.session is None) == (args.continuation is None):
                raise core.InputError("name a session or pass --continue, not both")
            result = core.inspect(store, session=args.session, continuation=args.continuation,
                                  window_bytes=args.window_bytes, assistant=args.assistant,
                                  max_chars=args.max_chars)
        elif args.command == "verify":
            result = rebuild.verify(store, args.staging)
        elif args.command == "install":
            result = install.install(store, args.staging)
        elif args.command == "readback":
            result = install.readback(store, args.staging)
        elif args.command == "sources":
            result = retire.sources(store, args.staging)
        elif args.command == "sweep":
            result = retire.sweep(store, args.staging)
        else:
            try:
                request = json.load(sys.stdin)
            except json.JSONDecodeError as exc:
                raise core.InputError("stdin must be one JSON object") from exc
            if args.command == "plan":
                result = core.plan(store, request)
            else:
                manifest = rebuild.build(store, request, args.out,
                                         current_cli_session=os.environ.get("CLAUDE_CODE_SESSION_ID"))
                result = {"schema_version": core.SCHEMA_VERSION, "status": "built",
                          "staging": str(args.out), "family": manifest["family"],
                          "sources": len(manifest["sources"]), "sessions": len(manifest["sessions"]),
                          "dropped_members": manifest["dropped_members"]}
    except core.InputError as exc:
        emit({"schema_version": core.SCHEMA_VERSION, "status": "invalid", "error": str(exc)})
        return 2
    except (OSError, core.SourceError) as exc:
        emit({"schema_version": core.SCHEMA_VERSION, "status": "blocked", "error": str(exc)})
        return 3
    emit(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
