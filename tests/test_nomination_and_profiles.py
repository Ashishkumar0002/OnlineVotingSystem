"""Offline regression tests using real blueprints and disposable synthetic SQLite.

Run: python -m unittest discover -s tests -v
The production app is never imported. No real votes, photos, DB or OTP delivery.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
import unittest

from flask import Flask
from PIL import Image
from sqlalchemy.exc import SQLAlchemyError

from models import db
from models.user import User
from models.candidate import Candidate
from models.voter import Voter
from models.vote import Vote
from models.otp_log import OtpLog
from models.voting_log import VotingLog
from routes.admin import admin_bp
from routes.auth import auth_bp
from routes.candidate import candidate_bp
from routes.voter import voter_bp
from utils.profile_images import MAX_UPLOAD_BYTES, image_directory


class NominationAndProfilesTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = Flask(__name__, instance_path=str(self.root / 'instance'),
                         template_folder=str(Path(__file__).resolve().parents[1] / 'templates'),
                         static_folder=str(self.root / 'static'))
        self.app.config.update(
            TESTING=True, SECRET_KEY='synthetic-test-only-key',
            VOTING_ELIGIBILITY_POLICY='{"election_id":"synthetic-only","as_of":"2026-01-01","minimum_age":18,"leap_day":"mar1"}',
            SQLALCHEMY_DATABASE_URI='sqlite:///' + str(self.root / 'dummy.sqlite'),
            SQLALCHEMY_ENGINE_OPTIONS={'connect_args': {'timeout': 10}},
            MAX_CONTENT_LENGTH=6 * 1024 * 1024,
        )
        db.init_app(self.app)
        for bp in (auth_bp, voter_bp, admin_bp, candidate_bp):
            self.app.register_blueprint(bp)
        for endpoint in ('main.index', 'main.results', 'main.about'):
            self.app.add_url_rule('/test/' + endpoint, endpoint=endpoint, view_func=lambda: 'dummy')
        with self.app.app_context():
            db.create_all()
            admin = self.user('admin', 'admin')
            voter = self.user('voter', 'voter')
            candidate = self.user('candidate', 'candidate')
            pending = self.user('pending', 'candidate')
            db.session.flush()
            db.session.add(Voter(user_id=voter.id, voter_id='VOTER_TEST_ONLY',
                date_of_birth=date(1990, 1, 1), father_name='Synthetic',
                phone_number='not-real', aadhaar_number='TEST-ONLY', occupation='Test',
                status='approved', is_approved=True))
            db.session.add_all([
                Candidate(user_id=candidate.id, party_name='Approved party',
                          is_approved=True, nomination_status='approved', total_votes=0),
                Candidate(user_id=pending.id, party_name='Pending party',
                          is_approved=False, nomination_status='pending', total_votes=0)
            ])
            db.session.commit()
            self.admin_id, self.voter_user_id = admin.id, voter.id
            self.candidate_user_id, self.pending_user_id = candidate.id, pending.id
            self.voter_id = Voter.query.one().id
            self.candidate_id = Candidate.query.filter_by(user_id=candidate.id).one().id
            self.pending_id = Candidate.query.filter_by(user_id=pending.id).one().id

    def user(self, name, role):
        user = User(email=f'{name}@example.invalid', name=name, role=role,
                    password='synthetic-not-a-real-password')
        db.session.add(user)
        return user

    def client(self, user_id=None):
        client = self.app.test_client()
        if user_id is not None:
            with client.session_transaction() as session:
                session['user_id'] = user_id
        return client

    def ballot(self):
        """Seed a valid dummy authorization; existing OTP flow has its own tests."""
        client = self.client()
        token = 'X' * 43
        with self.app.app_context():
            db.session.add(OtpLog(
                voter_id=self.voter_id, otp_code='000000', is_verified=True,
                flow_token_hash=sha256(token.encode()).hexdigest(),
                expires_at=datetime.now() + timedelta(minutes=5)))
            db.session.commit()
        with client.session_transaction() as session:
            session['voting_voter_id'] = self.voter_id
            session['voting_flow_token'] = token
            from utils.eligibility import parse_policy
            session['voting_policy'] = parse_policy(self.app.config['VOTING_ELIGIBILITY_POLICY']).fingerprint
        return client

    def cast(self, client):
        return client.post('/voter/vote/cast', data={'candidate_id': self.candidate_id})

    def test_approved_candidate_cannot_change_or_cancel(self):
        client = self.client(self.candidate_user_id)
        client.post('/candidate/submit-nomination', data={'party_name': 'Changed'})
        self.assertEqual(client.post('/candidate/cancel-nomination').status_code, 409)
        with self.app.app_context():
            candidate = db.session.get(Candidate, self.candidate_id)
            self.assertTrue(candidate.is_approved)
            self.assertEqual(candidate.party_name, 'Approved party')

    def test_pending_nomination_can_update_and_cancel(self):
        client = self.client(self.pending_user_id)
        client.post('/candidate/submit-nomination', data={'party_name': 'Updated'})
        with self.app.app_context():
            self.assertEqual(db.session.get(Candidate, self.pending_id).party_name, 'Updated')
        self.assertTrue(client.post('/candidate/cancel-nomination').json['success'])
        with self.app.app_context():
            self.assertIsNone(db.session.get(Candidate, self.pending_id))

    def test_existing_ballots_protect_candidate_and_reset(self):
        self.assertTrue(self.cast(self.ballot()).location.endswith('/voter/vote/success'))
        admin = self.client(self.admin_id)
        for action in ('reject', 'remove'):
            response = admin.post(f'/admin/candidate/{self.candidate_id}/{action}')
            self.assertEqual(response.status_code, 409)
        self.assertEqual(admin.post('/admin/election/reset').status_code, 403)
        self.assertEqual(self.client(self.voter_user_id).post('/admin/election/reset').status_code, 302)
        with self.app.app_context():
            candidate = db.session.get(Candidate, self.candidate_id)
            self.assertTrue(candidate.is_approved)
            self.assertEqual(candidate.total_votes, 1)
            self.assertEqual(Vote.query.count(), 1)
            self.assertEqual(VotingLog.query.count(), 1)
            self.assertTrue(db.session.get(Voter, self.voter_id).has_voted)

    def test_actual_ballot_alone_guards_inconsistent_legacy_tally(self):
        self.cast(self.ballot())
        with self.app.app_context():
            candidate = db.session.get(Candidate, self.candidate_id)
            candidate.total_votes = 0
            candidate.is_approved = False
            candidate.nomination_status = 'rejected'
            db.session.commit()
        client = self.client(self.candidate_user_id)
        client.post('/candidate/submit-nomination', data={'party_name': 'Changed'})
        self.assertEqual(client.post('/candidate/cancel-nomination').status_code, 409)
        admin = self.client(self.admin_id)
        for action in ('reject', 'remove'):
            self.assertEqual(admin.post(f'/admin/candidate/{self.candidate_id}/{action}').status_code, 409)
        with self.app.app_context():
            self.assertEqual(Vote.query.count(), 1)
            self.assertEqual(db.session.get(Candidate, self.candidate_id).party_name, 'Approved party')

    def test_admin_can_reject_and_remove_without_ballots(self):
        admin = self.client(self.admin_id)
        self.assertTrue(admin.post(f'/admin/candidate/{self.candidate_id}/reject').json['success'])
        self.assertTrue(admin.post(f'/admin/candidate/{self.candidate_id}/remove').json['success'])
        with self.app.app_context():
            self.assertIsNone(db.session.get(Candidate, self.candidate_id))

    def test_concurrent_vote_and_candidate_removal_preserve_invariant(self):
        voter, admin = self.ballot(), self.client(self.admin_id)
        barrier = Barrier(2)
        def cast_now():
            barrier.wait()
            return self.cast(voter)
        def remove_now():
            barrier.wait()
            return admin.post(f'/admin/candidate/{self.candidate_id}/remove')
        with ThreadPoolExecutor(max_workers=2) as pool:
            vote_future, remove_future = pool.submit(cast_now), pool.submit(remove_now)
            vote_response, remove_response = vote_future.result(), remove_future.result()
        with self.app.app_context():
            candidate = db.session.get(Candidate, self.candidate_id)
            ballot = Vote.query.first()
            if ballot:
                self.assertIsNotNone(candidate)
                self.assertEqual(candidate.total_votes, 1)
                self.assertTrue(candidate.is_approved)
                self.assertFalse(remove_response.json['success'])
            else:
                self.assertFalse(db.session.get(Voter, self.voter_id).has_voted)
                self.assertFalse(vote_response.location.endswith('/voter/vote/success'))
                self.assertEqual(VotingLog.query.count(), 0)

    def register(self, client, mode, email, image=None, **overrides):
        data = dict(name='Synthetic Person', email=email,
                    password='Dummy-only-Password1!', password_confirm='Dummy-only-Password1!',
                    date_of_birth='1990-01-01', father_name='Synthetic',
                    phone_number='0000000000', aadhaar_number='000000000000',
                    occupation='Test', party_name='Synthetic Party')
        data.update(overrides)
        if image is not None:
            data['profile_image'] = image
        return client.post('/register-' + mode, data=data, content_type='multipart/form-data')

    def png(self, size=(24, 24)):
        stream = BytesIO()
        Image.new('RGB', size, 'blue').save(stream, format='PNG')
        stream.seek(0)
        return stream

    def test_valid_upload_reencoded_private_and_authorized(self):
        client = self.client()
        self.register(client, 'voter', 'new-voter@example.invalid', (self.png(), 'original.png'))
        self.register(client, 'candidate', 'new-candidate@example.invalid', (self.png(), 'original.png'))
        with self.app.app_context():
            voter = User.query.filter_by(email='new-voter@example.invalid').one()
            candidate = User.query.filter_by(email='new-candidate@example.invalid').one()
            self.assertRegex(voter.profile_image, r'^private_[0-9a-f]{32}\.jpg$')
            self.assertNotEqual(voter.profile_image, candidate.profile_image)
            for user in (voter, candidate):
                with Image.open(image_directory() / user.profile_image) as image:
                    self.assertEqual(image.format, 'JPEG')
                    self.assertFalse(image.getexif())
            voter_id, candidate_id = voter.id, candidate.id
            candidate_filename = candidate.profile_image
            candidate_record = Candidate.query.filter_by(user_id=candidate_id).one()
            candidate_record.is_approved = True
            db.session.commit()
        path = f'/profile-image/{voter_id}'
        self.assertEqual(client.get(path).status_code, 404)
        self.assertEqual(self.client(self.voter_user_id).get(path).status_code, 404)
        owned = self.client(voter_id).get(path)
        self.assertEqual(owned.status_code, 200)
        self.assertEqual(owned.mimetype, 'image/jpeg')
        self.assertIn('no-store', owned.headers['Cache-Control'])
        owned.close()
        admin_response = self.client(self.admin_id).get(path)
        self.assertEqual(admin_response.status_code, 200)
        admin_response.close()
        approved_path = f'/profile-image/{candidate_id}'
        approved_response = self.client(self.voter_user_id).get(approved_path)
        self.assertEqual(approved_response.status_code, 200)
        approved_response.close()
        self.assertEqual(client.get(approved_path).status_code, 404)
        otp_response = self.ballot().get(approved_path)
        self.assertEqual(otp_response.status_code, 200)
        otp_response.close()
        self.assertEqual(client.get(f'/static/uploads/{candidate_filename}').status_code, 404)

    def test_invalid_and_oversized_uploads_rejected_both_routes(self):
        samples = [
            lambda: (BytesIO(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'), 'fake.jpg'),
            lambda: (BytesIO(b'not an image'), 'fake.png'),
            lambda: (BytesIO(b'X' * (MAX_UPLOAD_BYTES + 1)), 'too-big.jpg'),
            lambda: (self.png((2049, 10)), 'wide.png'),
        ]
        for mode in ('voter', 'candidate'):
            for i, sample in enumerate(samples):
                email = f'invalid-{mode}-{i}@example.invalid'
                self.register(self.client(), mode, email, sample())
                with self.app.app_context():
                    self.assertIsNone(User.query.filter_by(email=email).first())
                    self.assertEqual(list(image_directory().iterdir()), [])

    def test_transaction_rollback_cleans_new_file(self):
        # Force the real registration transaction to fail after file creation.
        with patch.object(db.session, 'commit', side_effect=SQLAlchemyError('dummy failure')):
            self.register(self.client(), 'voter', 'rollback@example.invalid',
                          (self.png(), 'safe.png'))
        with self.app.app_context():
            self.assertIsNone(User.query.filter_by(email='rollback@example.invalid').first())
            self.assertEqual(list(image_directory().iterdir()), [])

    def test_legacy_static_upload_not_served(self):
        folder = self.root / 'static' / 'uploads'
        folder.mkdir(parents=True)
        (folder / 'synthetic-legacy.jpg').write_bytes(b'dummy fixture only')
        self.assertEqual(self.client().get('/static/uploads/synthetic-legacy.jpg').status_code, 404)
        self.assertEqual(self.client(self.admin_id).get('/static/uploads/synthetic-legacy.jpg').status_code, 404)
        self.assertEqual((folder / 'synthetic-legacy.jpg').read_bytes(), b'dummy fixture only')


if __name__ == '__main__':
    unittest.main()
