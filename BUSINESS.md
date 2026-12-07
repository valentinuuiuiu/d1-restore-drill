# d1-restore-drill — Business Notes

## Buyer Persona

Developers and small teams running production workloads on Cloudflare D1 who need confidence that their database backups (D1 SQL exports) actually restore correctly.

- **Primary:** Solo developers and small engineering teams using Cloudflare Workers + D1 for side projects, internal tools, or small production apps.
- **Secondary:** Platform engineers auditing backup/restore readiness for D1-based services.
- **What they value:** A fast, local, offline rehearsal of restoring an export before trusting it in production; exact verification against a local SQLite source when available; no dependency on network or Cloudflare credentials during the drill.

## Alternatives and Differentiation

- [D1 Time Travel](https://developers.cloudflare.com/d1/reference/time-travel/) already provides point-in-time recovery for 7 days on Free and 30 days on Paid. It restores in place; it does not prove that a separate SQL export can be imported.
- Cloudflare's [export workflow](https://developers.cloudflare.com/d1/best-practices/import-export-data/) creates an artifact but documents virtual-table and numeric-precision limitations. A local restore drill checks that artifact without uploading customer data.
- Generic managed backups and DIY scripts compete for the same reliability budget. A local check alone is easy to copy; a paid offering must save engineering time or provide recurring, auditable evidence.

## Paid Hypothesis, Not Revenue

Keep the MIT CLI free. Offer a **done-for-you D1 export recovery drill** to production teams: set up the CLI in their own CI, run a restore rehearsal, inspect exceptions, and hand over a short recovery runbook and report. Start by quoting **€199 per database for a one-off drill**; this is a price to test, not a published offer or validated willingness to pay. Customer data stays in their environment; no hosted backup or billing system exists.

If teams request recurring coverage, test **€49 per database per month** for a human-reviewed monthly drill and alert follow-up. Do not build a hosted scheduler or take payment until at least two customers explicitly agree to pay for that recurring workflow.

## Validation Experiment

1. Invite 10 D1 teams with production exports to a short problem interview; ask when they last attempted a restore, what failed, who owns recovery, and what they pay today. Do not pitch before hearing their current workflow.
2. Offer five supervised runs on customer-owned exports. Record time to an actionable result, actual failure modes, and whether source comparison is available; request permission before publishing any anonymized finding.
3. Offer the one-off paid drill at the stated price to those five teams. **Payment or a signed purchase commitment**, not GitHub stars or compliments, counts as commercial validation.
4. After six weeks, continue only if at least two teams pay or commit to a drill and at least three teams run the CLI on real exports. Otherwise reposition toward the actual blocker found in interviews or stop.

No demand, revenue, payments integration, or Cloudflare-platform restore guarantee is claimed.