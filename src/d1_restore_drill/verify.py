"""Local restore rehearsal and optional lossless comparison with a SQLite source."""

from __future__ import annotations

from collections import Counter
from contextlib import closing
from hashlib import blake2b, sha256
from pathlib import Path
import pickle
import sqlite3
from tempfile import TemporaryDirectory


def _issue(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _trusted_export_authorizer(action: int, arg1: str | None, arg2: str | None,
                               database: str | None, origin: str | None) -> int:
    # The import must never attach another file or enable extension loading.
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() == "load_extension":
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_PRAGMA and (arg1 or "").lower() not in {
        "foreign_keys", "defer_foreign_keys"
    }:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _statements(path: Path):
    """Yield complete SQLite statements without loading a potentially large dump."""
    pending = ""
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        for line in file:
            segments = line.split(";")
            for segment in segments[:-1]:
                pending += segment + ";"
                if sqlite3.complete_statement(pending):
                    yield pending
                    pending = ""
            pending += segments[-1]
        if pending.strip():
            # SQLite accepts a final statement without a semicolon, but rejects
            # an incomplete trigger or unterminated string here.
            yield pending


def _objects(db: sqlite3.Connection) -> dict[tuple[str, str, str], str | None]:
    return {
        (kind, name, table): sql
        for kind, name, table, sql in db.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_schema "
            "WHERE type IN ('table', 'index', 'view', 'trigger') "
            "AND name NOT LIKE 'sqlite_%' AND name != '_cf_KV' "
            "AND tbl_name != '_cf_KV'"
        )
    }


def _tables(db: sqlite3.Connection) -> list[str]:
    return [name for (name,) in db.execute(
        "SELECT name FROM sqlite_schema WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' AND name != '_cf_KV' ORDER BY name"
    )]


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _columns(db: sqlite3.Connection, table: str) -> list[tuple]:
    return [tuple(row) for row in db.execute(f"PRAGMA table_xinfo({_quote(table)})")]


def _rows(db: sqlite3.Connection, table: str) -> Counter[bytes]:
    counts: Counter[bytes] = Counter()
    for row in db.execute(f"SELECT * FROM {_quote(table)}"):
        counts[blake2b(pickle.dumps(row, protocol=4), digest_size=32).digest()] += 1
    return counts


def _compare(source: sqlite3.Connection, restored: sqlite3.Connection,
             issues: list[dict[str, str]]) -> bool:
    source_objects = _objects(source)
    restored_objects = _objects(restored)
    missing = sorted(source_objects.keys() - restored_objects.keys())
    extra = sorted(restored_objects.keys() - source_objects.keys())
    changed = sorted(key for key in source_objects.keys() & restored_objects.keys()
                     if source_objects[key] != restored_objects[key])
    if missing or extra or changed:
        issues.append(_issue(
            "SCHEMA_MISMATCH",
            f"Schema objects differ: missing={missing}, extra={extra}, changed={changed}"
        ))

    source_tables = set(_tables(source))
    restored_tables = set(_tables(restored))
    for table in sorted(source_tables & restored_tables):
        if _columns(source, table) != _columns(restored, table):
            issues.append(_issue("SCHEMA_MISMATCH", f"Columns differ in table {table!r}"))
            continue
        if _rows(source, table) != _rows(restored, table):
            issues.append(_issue("DATA_MISMATCH", f"Rows differ in table {table!r}"))
    # AUTOINCREMENT's high-water mark affects future IDs even when user rows
    # currently match; SQLite stores it in this otherwise-internal table.
    source_sequence = source.execute(
        "SELECT 1 FROM sqlite_schema WHERE name = 'sqlite_sequence'"
    ).fetchone() is not None
    restored_sequence = restored.execute(
        "SELECT 1 FROM sqlite_schema WHERE name = 'sqlite_sequence'"
    ).fetchone() is not None
    if source_sequence != restored_sequence or (
        source_sequence and _rows(source, "sqlite_sequence") != _rows(restored, "sqlite_sequence")
    ):
        issues.append(_issue("DATA_MISMATCH", "AUTOINCREMENT sequence differs"))
    return not issues


def verify(export: Path, source: Path | None = None) -> dict:
    """Restore an export in a disposable file and return a non-sensitive report.

    A successful import alone does not establish that the exported data matches
    D1. A local SQLite source enables an exact, duplicate-sensitive comparison.
    """
    report = {
        "ok": False,
        "restorable": False,
        "source_compared": False,
        "source_match": None,
        "sha256": None,
        "tables": [],
        "issues": [],
        "warnings": [],
    }
    try:
        report["sha256"] = _digest(export)
        with TemporaryDirectory(prefix="d1-restore-drill-") as directory:
            with closing(sqlite3.connect(Path(directory) / "restore.sqlite")) as restored:
                restored.set_authorizer(_trusted_export_authorizer)
                try:
                    for statement in _statements(export):
                        restored.execute(statement)
                    restored.commit()
                finally:
                    restored.set_authorizer(None)
                integrity = restored.execute("PRAGMA integrity_check").fetchall()
                if integrity != [("ok",)]:
                    report["issues"].append(_issue("INTEGRITY_ERROR", f"SQLite integrity check: {integrity}"))
                foreign_keys = restored.execute("PRAGMA foreign_key_check").fetchall()
                if foreign_keys:
                    report["issues"].append(_issue(
                        "FOREIGN_KEY_ERROR", f"Foreign-key violations: {len(foreign_keys)}"
                    ))
                report["tables"] = [
                    {"name": table, "rows": restored.execute(
                        f"SELECT COUNT(*) FROM {_quote(table)}"
                    ).fetchone()[0]}
                    for table in _tables(restored)
                ]
                report["restorable"] = not report["issues"]
                if source is not None and report["restorable"]:
                    # URI mode=ro fails on nonexistent files rather than creating one.
                    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
                        report["source_match"] = _compare(original, restored, report["issues"])
                        report["source_compared"] = True
                elif source is None and report["restorable"]:
                    report["warnings"].append(_issue(
                        "SOURCE_NOT_CHECKED",
                        "No source supplied: import and integrity passed, but omissions and rounded values cannot be detected."
                    ))
    except (OSError, UnicodeError, sqlite3.Error) as error:
        report["issues"].append(_issue("RESTORE_ERROR", str(error)))
    report["ok"] = report["restorable"] and (source is None or report["source_match"] is True)
    return report
