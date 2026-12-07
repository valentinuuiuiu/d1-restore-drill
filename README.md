# d1-restore-drill

Local-first CLI to rehearse restore of Cloudflare D1 SQL exports, optionally comparing exactly against a local SQLite source.

## Installation

```bash
git clone https://github.com/valentinuuiuiu/d1-restore-drill.git
cd d1-restore-drill
python -m pip install .
```

Or run directly:

```bash
python -m d1_restore_drill verify EXPORT.sql [--source SOURCE.sqlite] [--json]
```

## Usage

```bash
npx wrangler d1 export my-db --remote --output=backup.sql
# Confirm the export restores locally (no source comparison)
d1-restore-drill verify backup.sql

# Verify export restores AND matches local SQLite source exactly
d1-restore-drill verify backup.sql --source local.db

# Machine-readable output
d1-restore-drill verify backup.sql --json
```

## Output Semantics

### Exit Codes
- `0` — Dump imports successfully, integrity checks pass, and (if `--source` given) schema + data match exactly
- `1` — Restore failed, integrity check failed, or source mismatch detected

### Text Output

- **RESTORABLE** — The SQL export imports into a fresh local SQLite database and passes SQLite integrity and foreign-key checks.
- **SOURCE MATCH** — Only with `--source`: schema definitions and duplicate-sensitive, type-preserving row contents match the supplied SQLite file. The SQLite database files themselves need not have identical bytes.
- **SOURCE NOT CHECKED** — No source supplied, or comparison could not run. An export that restores can still omit or alter data.

### JSON Output

```json
{
  "ok": true,
  "restorable": true,
  "source_compared": false,
  "source_match": null,
  "sha256": "64-character SHA-256 digest",
  "tables": [{"name": "users", "rows": 42}],
  "issues": [],
  "warnings": [{"code": "SOURCE_NOT_CHECKED", "message": "No source supplied: ..."}]
}
```

`ok` matches exit status 0. `restorable` covers import, SQLite integrity and foreign keys. `source_compared` means comparison actually ran; `source_match` is `null` otherwise. `tables` lists restored row counts. `issues` block success; `warnings` do not. Reports contain table and schema object names, but not row values.

## Limits & Caveats

- **Local SQLite is a rehearsal, not a Cloudflare platform guarantee.** D1 import limits and behavior can differ. This CLI does not invoke a remote restore.
- Cloudflare [documents](https://developers.cloudflare.com/d1/best-practices/import-export-data/) that a running export blocks database requests and that export cannot handle databases containing virtual tables. This CLI cannot fix an export Wrangler refuses to create.
- **Without a local source, silently rounded or omitted export values cannot be detected.** A local source is not proof of the current live D1 contents unless it represents the same snapshot.
- Source comparison checks SQLite schema definitions and stored rows, including duplicate rows, not file-byte identity. It keeps row fingerprints in memory per table; very large tables need more RAM.
- Use trusted exports from your own account. The importer refuses file attachment and extension loading, but it is not an operating-system sandbox.

## References

- [Cloudflare D1: Import and export data](https://developers.cloudflare.com/d1/best-practices/import-export-data/)
- [Observed bug: D1 export rounding/truncation issues](https://github.com/cloudflare/workers-sdk/issues/15378)

## License

MIT License © 2026 Ionut Valentin Baltag