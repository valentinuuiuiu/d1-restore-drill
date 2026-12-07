"""Command-line interface for disposable D1 export restore drills."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .verify import verify


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="d1-restore-drill",
        description="Rehearse a D1 SQL export locally; optionally compare it with a SQLite source.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    drill = commands.add_parser("verify", help="Restore an export in a disposable SQLite database")
    drill.add_argument("export", type=Path, help="SQL file produced by wrangler d1 export")
    drill.add_argument("--source", type=Path, help="Local SQLite baseline for exact schema and data comparison")
    drill.add_argument("--json", action="store_true", help="Print a machine-readable report")
    args = parser.parse_args(argv)

    report = verify(args.export, args.source)
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print("RESTORABLE" if report["restorable"] else "RESTORE FAILED")
        if report["source_compared"]:
            print("SOURCE MATCH" if report["source_match"] else "SOURCE MISMATCH")
        else:
            print("SOURCE NOT CHECKED")
        print(f"SHA-256: {report['sha256'] or 'unavailable'}")
        for table in report["tables"]:
            print(f"  {table['name']}: {table['rows']} rows")
        for item in report["issues"]:
            print(f"ERROR {item['code']}: {item['message']}")
        for item in report["warnings"]:
            print(f"WARNING {item['code']}: {item['message']}")
    return 0 if report["ok"] else 1
