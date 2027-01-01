# Default demo cutover preview (educational, synthetic only)

The owner approved the new flow as the default for DEMO only, with the historical demo archive read-only. This separate test-client preview is not the operational app. Run the default demonstration with \`python -m design.secret_ballot_cutover_preview\` (no credential or identity is printed). The demo factory selects the new flow by default and rejects any mode intended to start a live or legacy-writing service. It never imports the current app or opens its database. Existing legacy linked ballots remain exactly as they are. Run:
`python -m unittest discover -s tests -p 'test_secret_ballot_cutover_preview.py' -v`.

The preview has three independent Flask applications and entirely fresh in-memory stores:
- Historical archive: fictional linked historical fixture records, SQLite query-only connection, aggregated results (including zero-vote candidates) for a separately authorized archive viewer. No individual ballots, identities, or vote-write/reset endpoint. The dummy role uses a generated random bearer key, not an existing user or real credential.
- Registrar: fictional participant verification and once-only credential issuance.
- Ballot box: anonymous-choice-shaped rows, no persisted voter mapping, election-scoped HMAC credential verification, replay detection and transaction rollback. As documented in the demo V2 design, the issuer can still correlate/forge tokens; this is not cryptographic anonymity.

The preview rejects legacy vote/OTP/cast/reset operations with HTTP 410 **only in the preview applications**. The original route table/startup defaults are not modified. New demo ballots do not change the archived result totals; errors fail closed. The SQLite query-only setting guards this disposable connection, not against a privileged operator controlling real storage.

## Any future operational cutover; separate approval and independent review required

1. Approve the future contest identifier, authoritative opening and closing time, candidate roster, eligibility policy, and authorized independent registrar/ballot-box operators. Never reuse prior election records as a participation ledger for a new contest.
2. Obtain explicit approval for old election close and archival/retention obligations, backup validation, read-only access and role policy. Default proposed policy: only an authorized archive viewer (not voter/candidate/public) may inspect historical aggregates; no row-level linked-ballot inspection in the application. Whether historical aggregates should remain public, and who may administer the archive, requires owner/authority decision. Real archival access requires separate read-only database account/storage enforcement and audit.
3. Independently review a vetted anonymous credential/blind-signature protocol, key separation, retry/recovery, network metadata minimization, insider/collusion/timing threats, audit and failure/rollback plan. The synthetic HMAC demo is not suitable as a live election replacement. Production issuance/cast, reconciliation, reliability and privacy must be tested separately before any authorized switch.
4. Only after the authorized contest decision, implementation review and deployment approval, select the new implementation explicitly. Disable legacy ballot-write, OTP and reset paths only at the approved cutoff; leave immutable historical aggregates accessible according to the approved policy. No automatic fallback from the new portal to legacy linked ballot recording. A new service outage fails closed (not a silent switch).
5. Do not deploy or alter actual records under this proposal. The existing linked-ballot privacy defect remains unresolved until a separately authorized production architecture and verified cutover are implemented.

No schema changes, actual migrations, storage copying, account/settings changes, historical data reads, runtime switch, or deployment are part of this preview.
