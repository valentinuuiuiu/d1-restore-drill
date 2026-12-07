"""CLI integration tests using disposable SQLite files and real subprocesses."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RestoreDrillTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def source(self, script: str) -> Path:
        path = self.directory / "source.sqlite"
        with sqlite3.connect(path) as db:
            db.executescript(script)
        return path

    def dump(self, sql: str) -> Path:
        path = self.directory / "backup.sql"
        path.write_text(sql, encoding="utf-8")
        return path

    def source_dump(self, source: Path) -> str:
        with sqlite3.connect(source) as db:
            return "\n".join(db.iterdump()) + "\n"

    def run_drill(self, export: Path, source: Path | None = None):
        command = [sys.executable, "-m", "d1_restore_drill", "verify", str(export)]
        if source is not None:
            command += ["--source", str(source)]
        command.append("--json")
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        result = subprocess.run(command, cwd=ROOT, env=env, text=True,
                                capture_output=True, timeout=15)
        self.assertFalse(result.stderr, result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_restorable_without_source_does_not_claim_fidelity(self):
        export = self.dump("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT);"
                           "INSERT INTO t VALUES(1, 'safe');")
        code, report = self.run_drill(export)
        self.assertEqual(code, 0)
        self.assertTrue(report["restorable"])
        self.assertFalse(report["source_compared"])
        self.assertIsNone(report["source_match"])
        self.assertEqual(report["tables"], [{"name": "t", "rows": 1}])
        self.assertEqual(report["warnings"][0]["code"], "SOURCE_NOT_CHECKED")
        self.assertEqual(report["sha256"], sha256(export.read_bytes()).hexdigest())

    def test_exact_source_match_and_source_unchanged(self):
        source = self.source("CREATE TABLE t(id INTEGER PRIMARY KEY, v BLOB);"
                             "INSERT INTO t VALUES(9007199254740993, X'00FF');")
        before = sha256(source.read_bytes()).digest()
        code, report = self.run_drill(self.dump(self.source_dump(source)), source)
        self.assertEqual(code, 0)
        self.assertTrue(report["source_compared"])
        self.assertTrue(report["source_match"])
        self.assertEqual(sha256(source.read_bytes()).digest(), before)

    def test_invalid_sql_fails_restore(self):
        code, report = self.run_drill(self.dump("CREATE TABLE t(id INTEGER); INSRT INTO t VALUES(1);"))
        self.assertEqual(code, 1)
        self.assertFalse(report["restorable"])
        self.assertEqual(report["issues"][0]["code"], "RESTORE_ERROR")

    def test_broken_foreign_key_fails_restore(self):
        export = self.dump("CREATE TABLE parent(id INTEGER PRIMARY KEY);"
                           "CREATE TABLE child(parent_id INTEGER REFERENCES parent(id));"
                           "INSERT INTO child VALUES(42);")
        code, report = self.run_drill(export)
        self.assertEqual(code, 1)
        self.assertFalse(report["restorable"])
        self.assertIn("FOREIGN_KEY_ERROR", [issue["code"] for issue in report["issues"]])

    def test_rounded_large_integer_fails_source_comparison(self):
        original = 9007199254740993
        source = self.source(f"CREATE TABLE t(id INTEGER PRIMARY KEY); INSERT INTO t VALUES({original});")
        dump = self.source_dump(source).replace(str(original), str(original - 1))
        code, report = self.run_drill(self.dump(dump), source)
        self.assertEqual(code, 1)
        self.assertTrue(report["restorable"])
        self.assertFalse(report["source_match"])
        self.assertIn("DATA_MISMATCH", [issue["code"] for issue in report["issues"]])

    def test_missing_table_fails_source_comparison(self):
        source = self.source("CREATE TABLE retained(id INTEGER); CREATE TABLE omitted(id INTEGER);")
        code, report = self.run_drill(self.dump("CREATE TABLE retained(id INTEGER);"), source)
        self.assertEqual(code, 1)
        self.assertIn("SCHEMA_MISMATCH", [issue["code"] for issue in report["issues"]])

    def test_missing_fts_virtual_table_fails_source_comparison(self):
        try:
            source = self.source("CREATE TABLE docs(body TEXT);"
                                 "CREATE VIRTUAL TABLE search USING fts5(body);")
        except sqlite3.OperationalError as error:
            if "no such module" in str(error):
                self.skipTest("SQLite built without FTS5")
            raise
        code, report = self.run_drill(self.dump("CREATE TABLE docs(body TEXT);"), source)
        self.assertEqual(code, 1)
        self.assertIn("SCHEMA_MISMATCH", [issue["code"] for issue in report["issues"]])

    def test_duplicate_row_count_matters(self):
        source = self.source("CREATE TABLE events(v TEXT);"
                             "INSERT INTO events VALUES('x'); INSERT INTO events VALUES('x');")
        export = self.dump("CREATE TABLE events(v TEXT); INSERT INTO events VALUES('x');")
        code, report = self.run_drill(export, source)
        self.assertEqual(code, 1)
        self.assertIn("DATA_MISMATCH", [issue["code"] for issue in report["issues"]])

    def test_autoincrement_high_water_mark_matters(self):
        source = self.source("CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT);"
                             "INSERT INTO events VALUES(1); INSERT INTO events VALUES(9);"
                             "DELETE FROM events WHERE id=9;")
        export = self.dump("CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT);"
                           "INSERT INTO events VALUES(1);")
        code, report = self.run_drill(export, source)
        self.assertEqual(code, 1)
        self.assertTrue(report["restorable"])
        self.assertIn("DATA_MISMATCH", [issue["code"] for issue in report["issues"]])
        code, report = self.run_drill(self.dump(self.source_dump(source)), source)
        self.assertEqual(code, 0)
        self.assertTrue(report["source_match"])

    def test_changed_index_definition_fails_source_comparison(self):
        source = self.source("CREATE TABLE t(a TEXT, b TEXT); CREATE INDEX idx ON t(a);")
        export = self.dump("CREATE TABLE t(a TEXT, b TEXT); CREATE INDEX idx ON t(b);")
        code, report = self.run_drill(export, source)
        self.assertEqual(code, 1)
        self.assertIn("SCHEMA_MISMATCH", [issue["code"] for issue in report["issues"]])

    def test_crlf_trigger_with_inner_semicolon_restores(self):
        sql = ("CREATE TABLE t(id INTEGER PRIMARY KEY, v INTEGER);\r\n"
               "CREATE TRIGGER tr AFTER INSERT ON t BEGIN\r\n"
               "UPDATE t SET v=2 WHERE id=new.id;\r\nEND;\r\n"
               "INSERT INTO t VALUES(1, 0);\r\n")
        code, report = self.run_drill(self.dump(sql))
        self.assertEqual(code, 0)
        self.assertTrue(report["restorable"])
        self.assertEqual(report["tables"], [{"name": "t", "rows": 1}])

    def test_import_cannot_attach_or_create_external_database(self):
        external = self.directory / "should-not-exist.sqlite"
        code, report = self.run_drill(self.dump(f"ATTACH DATABASE '{external}' AS external;"))
        self.assertEqual(code, 1)
        self.assertFalse(external.exists())
        self.assertFalse(report["restorable"])

    def test_missing_export_reports_error(self):
        code, report = self.run_drill(self.directory / "missing.sql")
        self.assertEqual(code, 1)
        self.assertFalse(report["restorable"])
        self.assertEqual(report["issues"][0]["code"], "RESTORE_ERROR")


if __name__ == "__main__":
    unittest.main()
