"""Regression coverage for missing views, grouped totals and minimized registration."""
from datetime import date, timedelta
from flask import session
from unittest import TestCase
import test_nomination_and_profiles as _fixtures
from models import db
from models.user import User
from models.vote import Vote
from models.candidate import Candidate
from models.voter import Voter
from routes.main import results

class ResultsRegistrationTests(TestCase):
    def setUp(self):
        _fixtures.NominationAndProfilesTests.setUp(self)
        @self.app.context_processor
        def inject_user():
            return {'logged_in_user': db.session.get(User, session['user_id']) if 'user_id' in session else None}
    user = _fixtures.NominationAndProfilesTests.user
    client = _fixtures.NominationAndProfilesTests.client
    register = _fixtures.NominationAndProfilesTests.register
    ballot = _fixtures.NominationAndProfilesTests.ballot
    cast = _fixtures.NominationAndProfilesTests.cast

    def test_all_missing_pages_render_and_roles_remain_guarded(self):
        admin = self.client(self.admin_id)
        for path in ('/admin/voters/pending','/admin/candidates/pending','/admin/voting-logs'):
            self.assertEqual(admin.get(path).status_code, 200)
            self.assertEqual(self.client(self.voter_user_id).get(path).status_code, 302)
        self.assertEqual(self.client(self.pending_user_id).get('/candidate/dashboard').status_code,200)

    def test_results_include_zero_vote_candidate_and_real_count(self):
        self.assertTrue(self.cast(self.ballot()).location.endswith('/voter/vote/success'))
        with self.app.app_context():
            candidate = db.session.get(Candidate,self.pending_id)
            candidate.is_approved = True
            candidate.nomination_status = 'approved'
            db.session.commit()
        self.app.view_functions['main.results'] = results
        for client,path in ((self.client(),'/test/main.results'),(self.client(self.candidate_user_id),'/candidate/results'),(self.client(self.voter_user_id),'/voter/results')):
            response = client.get(path)
            self.assertEqual(response.status_code,200)
            self.assertIn(b'Approved party',response.data)
            self.assertIn(b'Pending party',response.data)
        from utils.results import approved_candidate_totals
        with self.app.app_context():
            self.assertEqual([(c.id,n) for c,u,n in approved_candidate_totals()],[(self.candidate_id,1),(self.pending_id,0)])

    def test_candidate_registration_no_unused_identity_fields(self):
        client=self.client()
        page=client.get('/register-candidate')
        for field in (b'name="aadhaar_number"',b'name="date_of_birth"',b'name="phone_number"'):
            self.assertNotIn(field,page.data)
        result=client.post('/register-candidate',data=dict(name='Dummy',email='new@example.invalid',party_name='Synthetic Party',password='T3stPassword!',password_confirm='T3stPassword!'))
        self.assertTrue(result.location.endswith('/login'))
        with self.app.app_context():
            user=User.query.filter_by(email='new@example.invalid').one()
            candidate=Candidate.query.filter_by(user_id=user.id).one()
            self.assertFalse(candidate.is_approved)

    def test_invalid_or_future_voter_dob_rejected_before_create(self):
        for i,dob in enumerate(('not-a-date',(date.today()+timedelta(days=1)).isoformat())):
            email=f'bad{i}@example.invalid'
            self.register(self.client(),'voter',email,date_of_birth=dob)
            with self.app.app_context():
                self.assertIsNone(User.query.filter_by(email=email).first())
        shell=self.register(self.client(),'voter','valid@example.invalid',date_of_birth='1990-01-01')
        self.assertTrue(shell.location.endswith('/login'))
        with self.app.app_context():
            self.assertEqual(Voter.query.filter_by(aadhaar_number='000000000000').one().date_of_birth,date(1990,1,1))
