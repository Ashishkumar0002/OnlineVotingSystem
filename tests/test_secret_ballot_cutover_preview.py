"""Synthetic integration preview: no original app, real DB, or migration."""
import sqlite3
import unittest

from design.secret_ballot_cutover_preview import create_cutover_preview, run_default_demo


class CutoverPreviewTests(unittest.TestCase):
    def setUp(self):
        self.preview = create_cutover_preview()
        self.addCleanup(self.preview.close)
        self.archive = self.preview.archive.test_client()
        self.headers = {'Authorization':'Bearer ' + self.preview.archive_reader_key}

    def test_default_demo_and_no_live_mode(self):
        result = run_default_demo()
        self.assertTrue(result['demo_ballot_accepted'])
        self.assertTrue(result['historical_archive_unchanged'])
        self.assertEqual(result['historical_aggregate']['total'],3)
        for name in ('legacy','production','default'):
            with self.assertRaises(ValueError):
                create_cutover_preview(mode=name)

    def test_archive_requires_separate_role_and_reveals_aggregate_only(self):
        self.assertEqual(self.archive.get('/legacy/results').status_code,403)
        self.assertEqual(self.archive.get('/legacy/results',headers={'Authorization':'Bearer invalid'}).status_code,403)
        dummy_code = self.preview.new_election.credentials['dummy-1']
        self.assertEqual(self.archive.get('/legacy/results',headers={'Authorization':'Bearer '+dummy_code}).status_code,403)
        response = self.archive.get('/legacy/results',headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertEqual(response.json,{'election':'synthetic-historical-election',
                                        'counts':{'historical-A':2,'historical-B':1,'historical-C':0},'total':3})
        self.assertNotIn('synthetic-old-participant',response.get_data(as_text=True))
        self.assertEqual(self.archive.get('/legacy/ballots',headers=self.headers).status_code,404)
        self.assertEqual(self.archive.get('/legacy/results?key='+self.preview.archive_reader_key).status_code,403)

    def test_old_vote_and_reset_rejected_and_archive_query_only(self):
        for path in ('/legacy/vote','/legacy/vote/otp','/legacy/vote/cast','/legacy/election/reset'):
            self.assertEqual(self.archive.post(path,headers=self.headers,json={'choice':'historical-B'}).status_code,410)
        self.assertEqual(self.archive.post('/legacy/results',headers=self.headers).status_code,405)
        with self.assertRaises(sqlite3.OperationalError):
            self.preview.archive_db.execute("INSERT INTO historical_linked_ballots VALUES ('not-allowed','historical-C')")
        with self.assertRaises(sqlite3.OperationalError):
            self.preview.archive_db.execute('DELETE FROM historical_linked_ballots')
        self.assertEqual(self.archive.get('/legacy/results',headers=self.headers).json['total'],3)

    def test_new_demo_vote_keeps_old_results_unchanged(self):
        before = self.archive.get('/legacy/results',headers=self.headers).json
        new = self.preview.new_election
        registrar = new.registrar.test_client()
        box = new.ballot_box.test_client()
        ticket = registrar.post('/demo/issue',json={'fictional_voter':'dummy-1',
          'demo_access_code':new.credentials['dummy-1']})
        self.assertEqual(ticket.status_code,201)
        self.assertEqual(box.post('/demo/cast',json=dict(ticket.json,choice='demo-B')).status_code,201)
        self.assertEqual(box.post('/demo/cast',json=dict(ticket.json,choice='demo-B')).status_code,409)
        self.assertEqual(self.archive.get('/legacy/results',headers=self.headers).json,before)
        self.assertEqual(new.ballots.execute('SELECT choice,count(*) FROM ballots GROUP BY choice').fetchall(),[('demo-B',1)])
        self.assertEqual(box.get('/legacy/results',headers=self.headers).status_code,404)
        self.assertEqual(registrar.get('/legacy/results',headers=self.headers).status_code,404)
        self.assertEqual(self.archive.post('/demo/cast',json=dict(ticket.json,choice='demo-B')).status_code,404)
        self.assertEqual(self.archive.get('/legacy/results',headers={'Authorization':'Bearer '+ticket.json['credential']}).status_code,403)

    def test_archive_failure_remains_closed(self):
        self.preview.archive_db.close()
        # Prevent a second close from complicating teardown.
        self.assertEqual(self.archive.get('/legacy/results',headers=self.headers).status_code,503)
