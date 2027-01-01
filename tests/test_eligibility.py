"""Synthetic configured policy tests; no assumption of real-world election law."""
import unittest
from datetime import date
from utils.eligibility import parse_policy
import test_voting_authorization as fixtures
from models import db
from models.voter import Voter
from models.vote import Vote

POLICY = '{"election_id":"synthetic-only","as_of":"2026-01-01","minimum_age":18,"leap_day":"mar1"}'

class EligibilityTests(unittest.TestCase):
    def test_birthdate_cutoff_and_missing_invalid_policy(self):
        p = parse_policy(POLICY)
        self.assertTrue(p.permits(date(2008,1,1)))
        self.assertFalse(p.permits(date(2008,1,2)))
        self.assertFalse(p.permits(date(2027,1,1)))
        self.assertFalse(p.permits(None))
        for value in (None, '', '{}', POLICY.replace('18','true'), POLICY.replace('2026-01-01','2026-02-30')):
            self.assertIsNone(parse_policy(value))

    def test_feb29_policy_is_explicit(self):
        raw = POLICY.replace('2026-01-01','2026-02-28').replace('18','22')
        self.assertFalse(parse_policy(raw).permits(date(2004,2,29)))
        self.assertTrue(parse_policy(raw.replace('mar1','feb28')).permits(date(2004,2,29)))

class EligibilityRoutes(unittest.TestCase):
    setUp = fixtures.VotingAuthorizationTests.setUp
    start = fixtures.VotingAuthorizationTests.start
    verify = fixtures.VotingAuthorizationTests.verify
    cast = fixtures.VotingAuthorizationTests.cast
    assert_ballots = fixtures.VotingAuthorizationTests.assert_ballots
    def test_missing_policy_blocks_new_and_direct_cast(self):
        client = self.app.test_client()
        self.verify(client)
        self.app.config['VOTING_ELIGIBILITY_POLICY'] = None
        self.assertTrue(self.cast(client).location.endswith('/voter/vote'))
        self.assertTrue(client.post('/voter/vote', data={'identifier':'VOTER_TEST_0'}).location.endswith('/voter/vote'))
        self.assert_ballots(0)

    def test_age_boundary_at_start_and_rechecked_at_cast(self):
        with self.app.app_context():
            db.session.get(Voter,self.voters[0]).date_of_birth = date(2008,1,2)
            db.session.commit()
        client = self.app.test_client()
        self.assertTrue(client.post('/voter/vote',data={'identifier':'VOTER_TEST_0'}).location.endswith('/voter/vote'))
        with self.app.app_context():
            db.session.get(Voter,self.voters[0]).date_of_birth = date(2008,1,1)
            db.session.commit()
        self.verify(client)
        with self.app.app_context():
            db.session.get(Voter,self.voters[0]).date_of_birth = date(2008,1,2)
            db.session.commit()
        self.assertTrue(self.cast(client).location.endswith('/voter/vote'))
        self.assert_ballots(0)

    def test_policy_change_invalidates_old_flow(self):
        client = self.app.test_client()
        self.verify(client)
        self.app.config['VOTING_ELIGIBILITY_POLICY'] = POLICY.replace('synthetic-only','another-test')
        self.assertTrue(self.cast(client).location.endswith('/voter/vote'))
        self.assert_ballots(0)
