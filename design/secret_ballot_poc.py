"""SYNTHETIC DEMONSTRATION ONLY — no HTTP, no legacy DB, no real credentials.

This intentionally does not implement issuance cryptography. Injected verifier
models an independently verified, election-bound, unlinkable credential.
"""
import hashlib
import secrets
import sqlite3


class ParticipationLedger:
    """Registrar's isolated store: only election and participation state."""
    def __init__(self):
        self.db = sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE issuance (election TEXT, voter TEXT, PRIMARY KEY(election,voter))')

    def record_issuance(self, election, synthetic_voter):
        # A production blind-signing protocol must atomically commit the one
        # issuance and be robust to crashes/retries. This just models its state.
        try:
            with self.db:
                self.db.execute('INSERT INTO issuance VALUES (?,?)', (election, synthetic_voter))
            return True
        except sqlite3.IntegrityError:
            return False


class BallotBox:
    """Independent ballot store. The supplied verifier is a TEST DOUBLE only."""
    def __init__(self, election, candidates, verify):
        self.election = election
        self.candidates = frozenset(candidates)
        self.verify = verify
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.db.execute('CREATE TABLE spent (digest TEXT PRIMARY KEY)')
        self.db.execute('CREATE TABLE ballots (ballot_id TEXT PRIMARY KEY, choice TEXT NOT NULL)')

    def cast(self, token, choice):
        # Token is opaque and never associated with a registrar identifier.
        if not isinstance(token, bytes) or len(token) != 32 or choice not in self.candidates:
            return False
        if not self.verify(self.election, token):
            return False
        digest = hashlib.sha256(token).hexdigest()
        # The receipt of a spent credential and ballot insertion are atomic.
        # Stored tables have no join key. A privileged observer of transactions
        # can still correlate them: see design documentation.
        try:
            self.db.execute('BEGIN IMMEDIATE')
            self.db.execute('INSERT INTO spent VALUES (?)', (digest,))
            self.db.execute('INSERT INTO ballots VALUES (?,?)', (secrets.token_hex(16), choice))
            self.db.execute('COMMIT')
            return True
        except sqlite3.Error:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            return False

    def tally(self):
        counts = {candidate: 0 for candidate in self.candidates}
        counts.update(self.db.execute('SELECT choice, count(*) FROM ballots GROUP BY choice'))
        return counts
