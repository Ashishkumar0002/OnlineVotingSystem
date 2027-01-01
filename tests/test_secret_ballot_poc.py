"""Tests for synthetic data separation only; not cryptographic assurance."""
import unittest
from design.secret_ballot_poc import BallotBox, ParticipationLedger
from hashlib import sha256

class SecretBallotPocTests(unittest.TestCase):
    def setUp(self):
        self.registrar = ParticipationLedger()
        self.addCleanup(self.registrar.db.close)
        self.valid = {('E1', b'A'*32), ('E1', b'B'*32), ('E2', b'C'*32)}
        # Membership set is an explicit test double, NOT a production verifier.
        self.box = BallotBox('E1', ('choice1','choice2'), lambda e,t: (e,t) in self.valid)
        self.addCleanup(self.box.db.close)

    def test_registrar_records_only_participation_once_per_election(self):
        self.assertTrue(self.registrar.record_issuance('E1','dummy-voter'))
        self.assertFalse(self.registrar.record_issuance('E1','dummy-voter'))
        self.assertTrue(self.registrar.record_issuance('E2','dummy-voter'))
        self.assertEqual([r[1] for r in self.registrar.db.execute('PRAGMA table_info(issuance)')], ['election','voter'])

    def test_anonymous_ballot_and_spent_tables_have_no_join_identifier(self):
        self.assertTrue(self.box.cast(b'A'*32,'choice1'))
        self.assertTrue(self.box.cast(b'B'*32,'choice2'))
        self.assertEqual(self.box.tally(), {'choice1':1,'choice2':1})
        self.assertEqual([r[1] for r in self.box.db.execute('PRAGMA table_info(ballots)')], ['ballot_id','choice'])
        self.assertEqual([r[1] for r in self.box.db.execute('PRAGMA table_info(spent)')], ['digest'])
        row = self.box.db.execute('SELECT ballot_id,choice FROM ballots').fetchone()
        self.assertNotIn(sha256(b'A'*32).hexdigest(),row)

    def test_wrong_election_invalid_credentials_or_replay_rejected(self):
        self.assertFalse(self.box.cast(b'C'*32,'choice1'))
        self.assertFalse(self.box.cast(b'X'*32,'choice1'))
        self.assertTrue(self.box.cast(b'A'*32,'choice1'))
        self.assertFalse(self.box.cast(b'A'*32,'choice2'))
        self.assertEqual(self.box.tally(),{'choice1':1,'choice2':0})

    def test_invalid_choice_does_not_consume_credential_and_rollback_is_atomic(self):
        self.assertFalse(self.box.cast(b'A'*32,'other'))
        self.box.db.execute("CREATE TRIGGER fail_ballot BEFORE INSERT ON ballots BEGIN SELECT RAISE(ABORT,'synthetic fail'); END")
        self.assertFalse(self.box.cast(b'A'*32,'choice1'))
        self.assertEqual(self.box.db.execute('SELECT count(*) FROM spent').fetchone()[0],0)
        self.box.db.execute('DROP TRIGGER fail_ballot')
        self.assertTrue(self.box.cast(b'A'*32,'choice1'))
