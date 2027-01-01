"""Actual test-client entrypoints over fresh, fictional in-memory data only."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from design.secret_ballot_demo import create_demo


class SecretBallotDemoTests(unittest.TestCase):
    def setUp(self):
        self.demo = create_demo()
        self.addCleanup(self.demo.close)

    def issue(self, name='dummy-1', code=None):
        return self.demo.registrar.test_client().post('/demo/issue',json={
            'fictional_voter': name,
            'demo_access_code': self.demo.credentials.get(name,'') if code is None else code,
        })

    def cast(self, token, choice='demo-A', **overrides):
        payload = dict(token,choice=choice)
        payload.update(overrides)
        return self.demo.ballot_box.test_client().post('/demo/cast',json=payload)

    def test_issue_and_cast_separate_domains(self):
        ticket = self.issue()
        self.assertEqual(ticket.status_code,201)
        self.assertEqual(ticket.headers['Cache-Control'],'no-store')
        self.assertEqual(self.cast(ticket.json).status_code,201)
        self.assertEqual(self.demo.participation.execute('SELECT * FROM participation').fetchall(),
                         [('synthetic-election-v2','dummy-1')])
        ballots = self.demo.ballots.execute('SELECT ballot_id,choice FROM ballots').fetchall()
        self.assertEqual(len(ballots),1)
        self.assertEqual(ballots[0][1],'demo-A')
        self.assertEqual([r[1] for r in self.demo.ballots.execute('PRAGMA table_info(ballots)')],['ballot_id','choice'])
        self.assertEqual([r[1] for r in self.demo.ballots.execute('PRAGMA table_info(spent)')],['digest'])
        self.assertNotIn(sha256(bytes.fromhex(ticket.json['credential'])).hexdigest(),ballots[0])
        self.assertNotIn('dummy-1',str(ballots))
        self.assertEqual(self.demo.ballot_box.test_client().post('/demo/issue').status_code,404)
        self.assertEqual(self.demo.registrar.test_client().post('/demo/cast').status_code,404)
        self.assertEqual(self.cast(ticket.json,fictional_voter='dummy-1').status_code,400)

    def test_unknown_bad_code_and_duplicate_issuance(self):
        self.assertEqual(self.issue('unknown').status_code,403)
        self.assertEqual(self.issue(code='wrong').status_code,403)
        self.assertEqual(self.issue().status_code,201)
        self.assertEqual(self.issue().status_code,409)
        self.assertEqual(self.demo.participation.execute('SELECT count(*) FROM participation').fetchone()[0],1)

    def test_wrong_election_invalid_credential_and_replay(self):
        ticket = self.issue().json
        self.assertEqual(self.cast(ticket,election='different-election').status_code,403)
        self.assertEqual(self.cast(ticket,credential='not-a-token').status_code,403)
        self.assertEqual(self.cast(ticket,credential='00'*64).status_code,403)
        changed = ('00' if ticket['credential'][:2] != '00' else '01') + ticket['credential'][2:]
        self.assertEqual(self.cast(ticket,credential=changed).status_code,403)
        self.assertEqual(self.cast(ticket).status_code,201)
        self.assertEqual(self.cast(ticket,'demo-B').status_code,409)
        self.assertEqual(self.demo.ballots.execute('SELECT count(*) FROM ballots').fetchone()[0],1)

    def test_bad_choice_and_failed_write_do_not_spend_token(self):
        ticket = self.issue().json
        self.assertEqual(self.cast(ticket,'missing').status_code,400)
        self.demo.ballots.execute("CREATE TRIGGER dummy_failure BEFORE INSERT ON ballots BEGIN SELECT RAISE(ABORT,'test-only'); END")
        self.assertEqual(self.cast(ticket).status_code,409)
        self.assertEqual(self.demo.ballots.execute('SELECT count(*) FROM spent').fetchone()[0],0)
        self.demo.ballots.execute('DROP TRIGGER dummy_failure')
        self.assertEqual(self.cast(ticket).status_code,201)

    def test_parallel_issuance_and_cast_only_one_success(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.issue(),range(2)))
        self.assertEqual(sorted(r.status_code for r in responses),[201,409])
        ticket = next(r.json for r in responses if r.status_code==201)
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda _: self.cast(ticket).status_code,range(2)))
        self.assertEqual(sorted(statuses),[201,409])

    def test_fresh_demo_is_independent_and_wrong_key_fails(self):
        ticket = self.issue().json
        other = create_demo()
        self.addCleanup(other.close)
        self.assertEqual(other.ballot_box.test_client().post('/demo/cast',json=dict(ticket,choice='demo-A')).status_code,403)
        self.assertEqual(other.participation.execute('SELECT count(*) FROM participation').fetchone()[0],0)
        self.assertEqual(other.ballots.execute('SELECT count(*) FROM ballots').fetchone()[0],0)
