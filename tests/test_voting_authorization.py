"""Regression tests: actual voting blueprint and models over disposable synthetic SQLite.

Run from repository root: python -m unittest discover -s tests -p test_voting_authorization.py -v
This never imports the production app, config, or database. External OTP delivery is
not configured and no network calls or real personal data are used.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
import unittest

from flask import Flask
from sqlalchemy.exc import IntegrityError

from models import db
from models.candidate import Candidate
from models.otp_log import OtpLog
from models.user import User
from models.vote import Vote
from models.voter import Voter
from models.voting_log import VotingLog
from routes.voter import voter_bp


class VotingAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = Flask(
            __name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates')
        )
        self.app.config.update(
            TESTING=True,
            SECRET_KEY='synthetic-test-only-key',
            VOTING_ELIGIBILITY_POLICY='{"election_id":"synthetic-only","as_of":"2026-01-01","minimum_age":18,"leap_day":"mar1"}',
            SQLALCHEMY_DATABASE_URI='sqlite:///' + str(Path(self.tmp.name) / 'synthetic.sqlite'),
            SQLALCHEMY_ENGINE_OPTIONS={'connect_args': {'timeout': 10}},
        )
        db.init_app(self.app)
        self.app.register_blueprint(voter_bp)
        # The real voting templates reference these navigation endpoints; they are
        # irrelevant to the test and do not import unrelated production routes.
        for endpoint in (
            'main.index', 'main.results', 'main.about', 'auth.login',
            'auth.logout', 'auth.register_voter', 'auth.register_candidate',
            'admin.dashboard', 'candidate.dashboard',
        ):
            self.app.add_url_rule(
                '/test-only/' + endpoint, endpoint=endpoint, view_func=lambda: 'test navigation'
            )

        with self.app.app_context():
            db.create_all()
            for i in range(2):
                user = User(email=f'voter{i}@example.invalid', name=f'Test voter {i}',
                            role='voter', password='not-a-real-password')
                db.session.add(user)
                db.session.flush()
                db.session.add(Voter(
                    user_id=user.id, voter_id=f'VOTER_TEST_{i}',
                    date_of_birth=date(1990, 1, 1), father_name='Synthetic',
                    phone_number='not-real', aadhaar_number=f'TEST{i}',
                    occupation='Test', is_approved=True, status='approved',
                ))
                candidate_user = User(email=f'candidate{i}@example.invalid',
                                      name=f'Test candidate {i}', role='candidate',
                                      password='not-a-real-password')
                db.session.add(candidate_user)
                db.session.flush()
                db.session.add(Candidate(
                    user_id=candidate_user.id, party_name=f'Test party {i}',
                    is_approved=True, nomination_status='approved', total_votes=0,
                ))
            db.session.commit()
            self.voters = [v.id for v in Voter.query.order_by(Voter.id).all()]
            self.candidates = [c.id for c in Candidate.query.order_by(Candidate.id).all()]

    def start(self, client, voter=0):
        response = client.post('/voter/vote', data={'identifier': f'VOTER_TEST_{voter}'})
        self.assertTrue(response.location.endswith('/voter/vote/otp'))
        response = client.get('/voter/vote/otp')
        self.assertEqual(response.status_code, 200)
        with client.session_transaction() as session:
            self.assertNotIn('demo_otp', session)
            token = session['voting_flow_token']
        from hashlib import sha256
        with self.app.app_context():
            challenge = OtpLog.query.filter_by(
                flow_token_hash=sha256(token.encode('ascii')).hexdigest()
            ).one()
            self.assertIn(challenge.otp_code.encode(), response.data)
            return challenge.id, challenge.otp_code

    def verify(self, client, voter=0):
        challenge_id, code = self.start(client, voter)
        response = client.post('/voter/vote/otp', data={'otp': code})
        self.assertTrue(response.location.endswith('/voter/vote/cast'))
        with self.app.app_context():
            self.assertTrue(db.session.get(OtpLog, challenge_id).is_verified)
        return challenge_id

    def cast(self, client, candidate=0):
        return client.post('/voter/vote/cast', data={'candidate_id': self.candidates[candidate]})

    def assert_ballots(self, count, totals=None):
        with self.app.app_context():
            self.assertEqual(Vote.query.count(), count)
            self.assertEqual(VotingLog.query.count(), count)
            tallies = [c.total_votes for c in Candidate.query.order_by(Candidate.id).all()]
            self.assertEqual(sum(tallies), count)
            if totals is not None:
                self.assertEqual(tallies, totals)

    def test_direct_cast_rejected_before_otp(self):
        client = self.app.test_client()
        self.assertEqual(client.get('/voter/vote/cast').status_code, 302)
        self.assertEqual(self.cast(client).status_code, 302)
        client.post('/voter/vote', data={'identifier': 'VOTER_TEST_0'})
        self.assertTrue(client.get('/voter/vote/cast').location.endswith('/voter/vote/otp'))
        self.assertTrue(self.cast(client).location.endswith('/voter/vote/otp'))
        self.start(client)
        self.assertTrue(self.cast(client).location.endswith('/voter/vote/otp'))
        self.assert_ballots(0)

    def test_unverified_and_expired_codes(self):
        client = self.app.test_client()
        challenge_id, code = self.start(client)
        wrong = '111111' if code != '111111' else '222222'
        for invalid in (wrong, 'abc123', '𝟏𝟐𝟑𝟒𝟓𝟔', ''):
            res = client.post('/voter/vote/otp', data={'otp': invalid})
            self.assertTrue(res.location.endswith('/voter/vote/otp'))
        with self.app.app_context():
            challenge = db.session.get(OtpLog, challenge_id)
            self.assertFalse(challenge.is_verified)
            challenge.expires_at = datetime.now() - timedelta(seconds=1)
            db.session.commit()
        res = client.post('/voter/vote/otp', data={'otp': code})
        self.assertTrue(res.location.endswith('/voter/vote'))
        self.assert_ballots(0)

    def test_other_session_and_cross_voter_not_authorized(self):
        first = self.app.test_client()
        self.verify(first)
        second = self.app.test_client()
        second.post('/voter/vote', data={'identifier': 'VOTER_TEST_0'})
        self.assertTrue(self.cast(second).location.endswith('/voter/vote/otp'))
        # Explicitly simulate a mismatched voter in a test session; a verified
        # token for one voter is not a valid authorization for another.
        with first.session_transaction() as session:
            session['voting_voter_id'] = self.voters[1]
        self.assertTrue(self.cast(first).location.endswith('/voter/vote/otp'))
        self.assert_ballots(0)

    def test_otp_is_bound_to_originating_flow(self):
        first, second = self.app.test_client(), self.app.test_client()
        with patch('routes.voter.generate_otp', side_effect=['111111', '222222']):
            first_id, code = self.start(first)
            second_id, _ = self.start(second)
        response = second.post('/voter/vote/otp', data={'otp': code})
        self.assertTrue(response.location.endswith('/voter/vote/otp'))
        with self.app.app_context():
            self.assertFalse(db.session.get(OtpLog, first_id).is_verified)
            self.assertFalse(db.session.get(OtpLog, second_id).is_verified)
        self.assert_ballots(0)

    def test_legacy_voter_id_only_session_cannot_cast(self):
        client = self.app.test_client()
        with self.app.app_context():
            db.session.add(OtpLog(
                voter_id=self.voters[0], otp_code='123456', is_verified=True,
                expires_at=datetime.now() + timedelta(minutes=10),
            ))
            db.session.commit()
        with client.session_transaction() as session:
            session['voting_voter_id'] = self.voters[0]
        response = self.cast(client)
        self.assertTrue(response.location.endswith('/voter/vote'))
        self.assert_ballots(0)

    def test_old_flow_revoked_when_new_identifier_entered(self):
        client = self.app.test_client()
        old = self.verify(client)
        with client.session_transaction() as session:
            old_session = dict(session)
        self.start(client, voter=1)
        with self.app.app_context():
            self.assertIsNotNone(db.session.get(OtpLog, old).consumed_at)
        copied = self.app.test_client()
        with copied.session_transaction() as session:
            session.update(old_session)
        self.assertTrue(self.cast(copied).location.endswith('/voter/vote/otp'))
        self.assert_ballots(0)

    def test_expired_verified_authorization_cannot_cast(self):
        client = self.app.test_client()
        challenge_id = self.verify(client)
        with self.app.app_context():
            db.session.get(OtpLog, challenge_id).expires_at = datetime.now() - timedelta(seconds=1)
            db.session.commit()
        self.assertEqual(client.get('/voter/vote/cast').status_code, 302)
        self.assertEqual(self.cast(client).status_code, 302)
        self.assert_ballots(0)

    def test_approval_rechecked_and_missing_voter_fails_closed(self):
        client = self.app.test_client()
        self.verify(client)
        with self.app.app_context():
            db.session.get(Voter, self.voters[0]).is_approved = False
            db.session.commit()
        self.assertTrue(self.cast(client).location.endswith('/voter/vote'))
        with client.session_transaction() as session:
            session['voting_voter_id'] = 99999
            session['voting_flow_token'] = 'x' * 43
        self.assertTrue(client.get('/voter/vote/otp').location.endswith('/voter/vote'))
        self.assert_ballots(0)

    def test_success_and_replay_while_voter_already_voted(self):
        client = self.app.test_client()
        challenge_id = self.verify(client)
        with client.session_transaction() as session:
            before = dict(session)
        self.assertEqual(client.get('/voter/vote/cast').status_code, 200)
        res = self.cast(client)
        self.assertTrue(res.location.endswith('/voter/vote/success'))
        self.assertEqual(client.get('/voter/vote/success').status_code, 200)
        with client.session_transaction() as session:
            self.assertNotIn('voting_flow_token', session)
            self.assertNotIn('voting_voter_id', session)
        with self.app.app_context():
            self.assertIsNotNone(db.session.get(OtpLog, challenge_id).consumed_at)
            self.assertTrue(db.session.get(Voter, self.voters[0]).has_voted)
        self.assert_ballots(1, [1, 0])
        with client.session_transaction() as session:
            session.update(before)
        self.assertFalse(self.cast(client, candidate=1).location.endswith('/voter/vote/success'))
        self.assert_ballots(1, [1, 0])

    def test_invalid_candidate_rolls_back_authorization_and_voter_claim(self):
        client = self.app.test_client()
        challenge_id = self.verify(client)
        with self.app.app_context():
            db.session.get(Candidate, self.candidates[1]).is_approved = False
            db.session.commit()
        response = self.cast(client, candidate=1)
        self.assertTrue(response.location.endswith('/voter/vote/cast'))
        with self.app.app_context():
            self.assertIsNone(db.session.get(OtpLog, challenge_id).consumed_at)
            self.assertFalse(db.session.get(Voter, self.voters[0]).has_voted)
        self.assert_ballots(0)
        self.assertTrue(self.cast(client).location.endswith('/voter/vote/success'))
        self.assert_ballots(1, [1, 0])

    def test_concurrent_same_voter_only_one_vote(self):
        first, second = self.app.test_client(), self.app.test_client()
        self.verify(first)
        self.verify(second)
        barrier = Barrier(2)
        def submit(client, candidate):
            barrier.wait()
            return self.cast(client, candidate).location
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(submit, first, 0)
            b = pool.submit(submit, second, 1)
            locations = [a.result(timeout=20), b.result(timeout=20)]
        self.assertEqual(sum(loc.endswith('/voter/vote/success') for loc in locations), 1)
        self.assert_ballots(1)

    def test_same_verified_flow_concurrent_replay_only_one_vote(self):
        first, second = self.app.test_client(), self.app.test_client()
        self.verify(first)
        with first.session_transaction() as session:
            original = dict(session)
        with second.session_transaction() as session:
            session.update(original)
        barrier = Barrier(2)
        def submit(client):
            barrier.wait()
            return self.cast(client).location
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(submit, first)
            b = pool.submit(submit, second)
            locations = [a.result(timeout=20), b.result(timeout=20)]
        self.assertEqual(sum(loc.endswith('/voter/vote/success') for loc in locations), 1)
        self.assert_ballots(1, [1, 0])

    def test_concurrent_distinct_voters_count_both(self):
        first, second = self.app.test_client(), self.app.test_client()
        self.verify(first, voter=0)
        self.verify(second, voter=1)
        barrier = Barrier(2)
        def submit(client):
            barrier.wait()
            return self.cast(client).location
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(submit, first)
            b = pool.submit(submit, second)
            locations = [a.result(timeout=20), b.result(timeout=20)]
        self.assertTrue(all(loc.endswith('/voter/vote/success') for loc in locations))
        self.assert_ballots(2, [2, 0])

    def test_database_unique_voter_barrier(self):
        with self.app.app_context():
            db.session.add(Vote(voter_id=self.voters[0], candidate_id=self.candidates[0]))
            db.session.commit()
            db.session.add(Vote(voter_id=self.voters[0], candidate_id=self.candidates[1]))
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()
            self.assertEqual(Vote.query.count(), 1)


if __name__ == '__main__':
    unittest.main()
