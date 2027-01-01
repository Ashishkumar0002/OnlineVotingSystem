# Secret ballot redesign — proposal only, not a migration

The goal for a future, separately approved election is one eligible person / one ballot while preventing a stored link between individual and choice. This is an architecture proposal, not a deployable election system or a claim of cryptographic secrecy. The existing application's election/results remain unchanged.

## Separate trust domains

1. Registrar verifies approved eligibility and authenticates the voter (real identity verification and protected OTP channel are prerequisites). Its ledger records only election identifier, voter reference and whether the one credential was issued. It must never record ballot choice, credential serial/hash or an unblinded issuance transcript.
2. The voter's client generates an unpredictable single-use credential. Use an independently audited blind-signature / anonymous-credential protocol, reviewed for unlinkability, replay, key separation, eligibility binding and issuance failure recovery. Issuer signs the blinded election-scoped credential exactly once per voter; browser unblinds it locally. Do not invent production cryptography. Reissuing after a lost token needs a protocol-level design without allowing two credentials.
3. Ballot box is independently operated, accepts no voter session, ID, email, IP or identity metadata in application records. It verifies the credential signature and election scope, validates choice against a frozen ballot definition, atomically spends credential digest and inserts a ballot with random ID. Ballots never contain voter ID, token/digest, precise timestamp or auto-increment correlation ID. Persist no request body/token/choice in logs. The separate tally groups ballots by choice and releases aggregate results only when authorized; no real-time small-group disclosures. Audit publishes counts and reconciliation proofs without personal data.
4. Independent audit must check issuance totals, successful/spent totals, tally consistency, duplicate rejection and failed-transaction rollback. Limit logs to aggregate non-identifying events. Require multi-party access control and incident procedures.

## Privacy threat model

Removing columns is necessary but does not prove secrecy. Operators with access to both services, network/IP logs, precise issuance/redemption timing, browser fingerprinting, transaction order, write-ahead logs, backups or collusion may correlate voter and ballot. A production design needs separation of operators and storage, independently reviewed cryptographic protocol, privacy-preserving transport/metadata minimization, time batching/shuffling and controlled reporting. Preserve and segregate historical data under separately approved retention and access policy. Never link historical voters to choices when drafting tests or migrate or erase prior records under this plan. An election subject to legal or institutional requirements must be reviewed by its responsible authority.

## Synthetic proof and limitations

design/secret_ballot_poc.py is a standalone in-memory SQLite demonstration of the two data boundaries and one-use credential / ballot transaction. It has no Flask registration, network, legacy database, OTP or cryptographic implementation. Its injected verifier is an explicit test double, not production authentication. Tests demonstrate no stored join identifier in the prototype tables, independent registrar uniqueness, rejection of invalid/wrong-election/replayed tokens and rollback. They do not establish anonymity against an operator observing writes, credential forgery resistance, network unlinkability, distributed issuance/recovery correctness or production concurrency.

## Decisions before new-election development

- Who is authorized to approve the new contest and eligibility policy? What exactly is the election ID, approved candidate roster and opening/closing date?
- Who independently operates registry and ballot box; what is the threat model, especially insider/colluding operators and audit access?
- Which reviewed anonymous-credential protocol and key lifecycle can be supported? How are issuance/retry/recovery and revocation handled?
- Which legacy data retention obligations, backup verification and migration/cutover plan are approved? The new contest must use separate data and must not reuse, alter or reset the prior contest.
- What release threshold, audit artifacts, recount and incident process are required?

Only after decisions and independent security review should a new-election implementation and separate migration plan be proposed. No real-data access, migration, production deployment or legacy schema alteration occurred for this proposal.


## Runnable isolated educational demo V2

Run the disposable Flask **test-client** entrypoints (no server or browser required):
`python -m unittest discover -s tests -p test_secret_ballot_demo.py -v`.
The factory creates two independent in-memory databases, three fictional participants, random dummy access codes and an ephemeral HMAC key. The registrar endpoint accepts only a valid fictional participant code and records one credential issuance; it returns a random election-bound credential. The ballot-box endpoint accepts only that credential/election/choice, rejecting identity fields. It authenticates the HMAC with standard-library primitives, checks the choice, then atomically records the spent digest and ballot with a random identifier. No identity, credential mapping, or request metadata is persisted in the ballot store; no token or choice is persisted in the registrar. No account/legacy database is imported; closing the demo discards its synthetic data. No normal application route or startup step is modified.

This deliberately educational prototype uses HMAC, not blind signatures. The issuing endpoint sees the credential during issuance and the two domains share a key; an issuer/observer could correlate requests or forge tokens. The credentials are returned directly to a fictional participant; lost issuance response recovery is not supported (fails closed). In-memory locks/SQLite transactions test only this disposable single-process flow. Real secret balloting still needs independent operation, a reviewed blind-signature protocol, network/metadata privacy, robust recovery, audit and authorized separate contest setup. Do not expose this factory as a public server or connect it to actual voter records. The original app's privacy defect remains unresolved, and there is no migration, deploy, or live cutover.
