# Voting authorization and one-ballot barrier

This change adds a server-side authorization for each demo voting flow. A random
token in the signed Flask session is associated with its voter and the SHA-256
token hash stored in the OTP row. Verification and casting require that same
row, its original ten-minute expiry, and an unused authorization. Recording a
ballot consumes it atomically with the approved voter claim, approved candidate
tally, ballot and audit record. A unique voter constraint protects the current
single-election schema in addition to the application transaction.

## Existing databases: manual migration required before deployment

No existing database should be opened, copied, modified, or migrated as part of
this PR. Do not simply start the new code against an existing database:
SQLAlchemy's `create_all()` creates missing tables but does not add columns or
constraints to an existing table.

A database owner must separately authorize and plan the rollout in a maintenance
window with application writes stopped and a verified recoverable backup.
First rehearse against an authorized **synthetic** database and review existing
schema and aggregate consistency on the authorized deployment. In particular,
the following aggregate query identifies whether duplicate ballot records would
prevent enforcing the uniqueness rule without exposing voter IDs:

```sql
SELECT COUNT(*) AS duplicate_voter_groups
FROM (
  SELECT voter_id FROM votes GROUP BY voter_id HAVING COUNT(*) > 1
) AS duplicate_groups;
```

If nonzero, stop and use a separate adjudication process; **do not delete or
silently choose ballots**. Compare voter flags, ballots, candidate tallies and
audit consistency before creating the unique index. Confirm these fields and
indexes are absent before applying the equivalent schema-only migration with
the database owner's tooling. Example SQL for the current SQLite schema
(rehearse on synthetic data first):

```sql
BEGIN;
ALTER TABLE otp_logs ADD COLUMN flow_token_hash VARCHAR(64);
ALTER TABLE otp_logs ADD COLUMN consumed_at DATETIME;
CREATE UNIQUE INDEX uq_otp_logs_flow_token_hash ON otp_logs(flow_token_hash);
CREATE UNIQUE INDEX uq_votes_voter_id ON votes(voter_id);
COMMIT;
```

PostgreSQL uses `TIMESTAMP WITHOUT TIME ZONE` instead of `DATETIME`; validate
the actual database engine, types, indexes, transaction semantics and migration
procedure before running in production. Redeploy only after the migration and
consistency checks succeed. Existing OTP rows have NULL token hashes and
cannot authorize the new flow; all in-progress sessions must start again.
Rollback should be planned and tested ahead of deployment from a recovery copy.

## Limits

- The UI **displays a demonstration code**; no email/SMS provider is configured.
  This is not production identity verification and does not stop someone who
  knows a demo voter's identifier. Real identity verification requires separate
  trusted delivery, throttling, and account/identity controls.
- Ensure a strong private Flask secret key and appropriately secure HTTPS cookie
  settings before production. These configuration changes are outside this PR.
- The existing schema models only one election. A multi-election system needs a
  separately designed election-scoped key and ballot history policy. Election
  reset authorization, lifecycle/active-flow revocation and archival safeguards
  are outside this PR.
- Ballot secrecy/privacy, OTP deletion policy, CSRF and public identifier
  enumeration are separate findings, not fixed here.
- The regression tests initialize new disposable tables using the actual voting
  blueprint and models; they do not import or touch any existing database.
