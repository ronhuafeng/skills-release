"""Learn project-scoped lessons from selected native session records."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

# A preview from a read-only installation must not create bytecode files.
sys.dont_write_bytecode = True

import claude_evidence
import codex_evidence
import corpus
import grok_evidence
from lessons import add_commands

ADAPTERS = {"codex": codex_evidence, "claude": claude_evidence, "grok": grok_evidence}


def review_corpus(args):
    names = args.source_harness or list(ADAPTERS)
    return corpus.review(
        args.project, args.output, {name: ADAPTERS[name] for name in names}
    )


def sessions(args):
    adapter = ADAPTERS[args.source_harness]
    options = {key: True for key in ("archived", "titles") if getattr(args, key)}
    for key in options:
        if key not in adapter.LIST_OPTIONS:
            raise ValueError(
                f"--{key} is unavailable for the {args.source_harness} source"
            )
    page = adapter.sessions(args.project, args.limit, cursor=args.cursor, **options)
    return {"source_harness": args.source_harness, **page}


def preview_selected(args):
    report = ADAPTERS[args.source_harness].preview(
        args.project,
        args.rollout,
        sources=tuple(args.base_file),
        start_line=args.start_line,
        end_line=args.end_line,
        max_events=args.max_events,
        max_bytes=args.max_bytes,
    )
    if not args.show_text:
        for event in report["events"]:
            event.pop("text", None)
    return {"source_harness": args.source_harness, **report}


def source_for_event(args, harness, raw, bases):
    path, line, digest = raw
    number = int(line)
    if harness not in ADAPTERS:
        raise ValueError(f"unknown session source {harness}")
    report = ADAPTERS[harness].preview(
        args.project,
        Path(path),
        start_line=number,
        end_line=number,
        max_events=1,
        max_bytes=args.max_bytes,
        sources=tuple(bases),
    )
    for event in report["events"]:
        locator = event["locator"]
        if locator["line"] == number and locator["sha256"] == digest:
            if args.kind == "preference" and not (
                event["role"] == "user" and event["independent"]
            ):
                raise ValueError(
                    "a preference needs an attributable original user instruction"
                )
            source = {
                "harness": harness,
                "id": event["id"],
                "role": event["role"],
                "cli_version": locator.get("cli_version") or report.get("cli_version"),
                "locator": locator,
            }
            if not event["independent"]:
                source["support"] = "context_only"
            if "origin_event" in event:
                source["origin_event"] = event["origin_event"]
            return source
    raise ValueError(
        "the selected original event could not be verified within this scope and budget"
    )


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", type=Path, default=Path.cwd(), help="selected project root"
    )
    default_state = (
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
        / "agent-learn"
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=default_state,
        help="private record directory outside the project",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    full = commands.add_parser(
        "corpus", help="inventory and review every local project session"
    )
    full.add_argument(
        "--source-harness",
        choices=ADAPTERS,
        action="append",
        help="include this source; default: all supported sources",
    )
    full.add_argument(
        "--output",
        type=Path,
        required=True,
        help="new private directory for inventory, session evidence and coverage",
    )
    full.set_defaults(handler=review_corpus)
    listing = commands.add_parser(
        "sessions", help="list a bounded page of sessions from the selected source"
    )
    listing.add_argument("--limit", type=int, default=10)
    listing.add_argument("--cursor")
    listing.add_argument("--archived", action="store_true")
    listing.add_argument(
        "--titles", action="store_true", help="include available private titles"
    )
    listing.set_defaults(handler=sessions)
    reading = commands.add_parser(
        "preview", help="inspect selected native evidence without writing"
    )
    reading.add_argument("rollout", type=Path)
    reading.add_argument("--start-line", type=int, default=1)
    reading.add_argument("--end-line", type=int)
    reading.add_argument("--max-events", type=int, default=80)
    reading.add_argument(
        "--show-text",
        action="store_true",
        help="include visible event text in local stdout",
    )
    reading.set_defaults(handler=preview_selected)
    add_commands(commands)
    proposal = commands.choices["propose"]
    proposal.add_argument(
        "--from-event",
        nargs=3,
        metavar=("ROLLOUT", "LINE", "SHA256"),
        action="append",
        default=[],
        help="verify an original native event and retain its locator",
    )
    proposal.add_argument(
        "--also-from",
        action="append",
        default=[],
        nargs=4,
        metavar=("HARNESS", "ROLLOUT", "LINE", "SHA256"),
        help="add an independent original record from another source; for an inherited record select its original",
    )
    for cmd in (listing, reading, proposal):
        cmd.add_argument(
            "--source-harness",
            choices=ADAPTERS,
            default="codex",
            help="format of the source records (default: codex)",
        )
    for cmd in (reading, proposal):
        cmd.add_argument(
            "--base-file",
            type=Path,
            default=[],
            action="append",
            help="an explicitly selected source of inherited history",
        )
        cmd.add_argument(
            "--max-bytes",
            type=int,
            default=16 * 1024 * 1024,
            help="uncompressed read budget",
        )
    return parser


def main():
    args = make_parser().parse_args()
    try:
        args.project = args.project.expanduser().resolve(strict=True)
        if not args.project.is_dir():
            raise ValueError("--project must be a directory")
        if args.command == "propose":
            args.source = list(args.source or [])
            args.source.extend(
                source_for_event(args, args.source_harness, event, args.base_file)
                for event in args.from_event
            )
            args.source.extend(
                source_for_event(args, harness, event, ())
                for harness, *event in args.also_from
            )
        result = args.handler(args)
    except (ValueError, OSError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
