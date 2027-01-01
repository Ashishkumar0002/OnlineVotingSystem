"""Synthetic demo eligibility tests; no actual election date or records."""
import unittest
from datetime import date
from utils.eligibility import parse_policy
import test_voting_authorization as fixtures
import test_nomination_and_profiles as signup_fixtures
from models import db
from models.user import User
from models.voter import Voter

START = '2026-01-01'


class EligibilityTests(unittest.TestCase):
    def test_birthdate_cutoff_and_missing_invalid_date(self):
        p = parse_policy(START)
        self.assertTrue(p.permits(date(2008,1,1)))
        self.assertFalse(p.permits(date(2008,1,2)))
        self.assertFalse(p.permits(date(2027,1,1)))
        self.assertFalse(p.permits(None))
        for value in (None, '', '{}', '2026-02-30', '2026-1-1', 2026):
            self.assertIsNone(parse_policy(value))

    def test_feb29_march1_demo_rule(self):
        self.assertFalse(parse_policy('2026-02-28').permits(date(2008,2,29)))
        self.assertTrue(parse_policy('2026-03-01').permits(date(2008,2,29)))

    def test_distinct_election_dates_have_distinct_cutoffs(self):
        born = date(2008,6,1)
        self.assertFalse(parse_policy('2026-05-31').permits(born))
        self.assertTrue(parse_policy('2026-06-01').permits(born))
        self.assertNotEqual(parse_policy('2026-05-31').fingerprint,
                            parse_policy('2026-06-01').fingerprint)


class EligibilityRoutes(unittest.TestCase):
    setUp = fixtures.VotingAuthorizationTests.setUp
    start = fixtures.VotingAuthorizationTests.start
    verify = fixtures.VotingAuthorizationTests.verify
    cast = fixtures.VotingAuthorizationTests.cast
    assert_ballots = fixtures.VotingAuthorizationTests.assert_ballots

    def set_dob(self, dob):
        with self.app.app_context():
            db.session.get(Voter,self.voters[0]).date_of_birth = dob
            db.session.commit()

    def test_missing_date_blocks_new_and_direct_cast(self):
        client = self.app.test_client()
        self.verify(client)
        self.app.config['ELECTION_START_DATE'] = None
        self.assertTrue(self.cast(client).location.endswith('/voter/vote'))
        self.assertTrue(client.post('/voter/vote', data={'identifier':'VOTER_TEST_0'}).location.endswith('/voter/vote'))
        self.assert_ballots(0)

    def test_age_boundary_at_start_and_rechecked_at_cast(self):
        self.set_dob(date(2008,1,2))
        client = self.app.test_client()
        self.assertTrue(client.post('/voter/vote',data={'identifier':'VOTER_TEST_0'}).location.endswith('/voter/vote'))
        self.set_dob(date(2008,1,1))
        self.verify(client)
        self.set_dob(date(2008,1,2))
        self.assertTrue(self.cast(client).location.endswith('/voter/vote'))
        self.assert_ballots(0)

    def test_dob_change_blocks_otp_verification(self):
        client = self.app.test_client()
        self.set_dob(date(2008,1,1))
        _, otp = self.start(client)
        self.set_dob(date(2008,1,2))
        self.assertTrue(client.post('/voter/vote/otp',data={'otp':otp}).location.endswith('/voter/vote'))
        self.assert_ballots(0)

    def test_date_change_invalidates_old_flow_and_preserves_ballot(self):
        first = self.app.test_client()
        self.verify(first)
        self.assertTrue(self.cast(first).location.endswith('/voter/vote/success'))
        second = self.app.test_client()
        self.verify(second,voter=1)
        self.app.config['ELECTION_START_DATE'] = '2026-01-02'
        self.assertTrue(self.cast(second).location.endswith('/voter/vote'))
        self.assert_ballots(1,[1,0])
        self.assertTrue(first.post('/voter/vote',data={'identifier':'VOTER_TEST_0'}).location.endswith('/voter/vote'))


class SignupEligibilityRoutes(unittest.TestCase):
    setUp = signup_fixtures.NominationAndProfilesTests.setUp
    user = signup_fixtures.NominationAndProfilesTests.user
    client = signup_fixtures.NominationAndProfilesTests.client
    register = signup_fixtures.NominationAndProfilesTests.register

    def test_signup_age_boundary_and_no_date(self):
        client = self.client()
        self.register(client,'voter','underage@example.invalid',date_of_birth='2008-01-02')
        self.app.config['ELECTION_START_DATE'] = None
        self.register(client,'voter','no-date@example.invalid',date_of_birth='2008-01-01')
        self.app.config['ELECTION_START_DATE'] = START
        self.register(client,'voter','eligible@example.invalid',date_of_birth='2008-01-01')
        with self.app.app_context():
            self.assertIsNone(User.query.filter_by(email='underage@example.invalid').first())
            self.assertIsNone(User.query.filter_by(email='no-date@example.invalid').first())
            user = User.query.filter_by(email='eligible@example.invalid').one()
            self.assertEqual(Voter.query.filter_by(user_id=user.id).one().date_of_birth,date(2008,1,1))
