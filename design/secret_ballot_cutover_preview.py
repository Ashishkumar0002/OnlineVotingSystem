"""Default educational demo cutover preview over synthetic fixtures only.

Never imports the existing Flask application or opens a disk database. The
legacy read-only archive, registrar and ballot box are separate applications
with no shared identity or request-session context. No live default is changed.
"""
from dataclasses import dataclass
import hmac
import secrets
import sqlite3
from threading import RLock

from flask import Flask, jsonify, request

from design.secret_ballot_demo import Demo, create_demo


@dataclass
class CutoverPreview:
    archive: Flask
    archive_reader_key: str
    archive_db: sqlite3.Connection
    new_election: Demo

    def close(self):
        self.archive_db.close()
        self.new_election.close()


def create_cutover_preview(*, mode='archive-and-new-demo'):
    """Default to the new isolated flow for DEMO only; reject unsafe modes."""
    if mode != 'archive-and-new-demo':
        raise ValueError('Only the isolated educational preview is supported.')

    # A wholly synthetic historical snapshot with the old linked-ballot shape.
    # It is never read from the existing repository or application database.
    archive_db = sqlite3.connect(':memory:', check_same_thread=False)
    archive_db.executescript("""
        CREATE TABLE candidates (name TEXT PRIMARY KEY);
        CREATE TABLE historical_linked_ballots (
            synthetic_voter TEXT PRIMARY KEY,
            choice TEXT NOT NULL REFERENCES candidates(name)
        );
        INSERT INTO candidates VALUES ('historical-A'), ('historical-B'), ('historical-C');
        INSERT INTO historical_linked_ballots VALUES
          ('synthetic-old-participant-1', 'historical-A'),
          ('synthetic-old-participant-2', 'historical-B'),
          ('synthetic-old-participant-3', 'historical-A');
    """)
    archive_db.commit()
    archive_db.execute('PRAGMA query_only = ON')

    archive = Flask('synthetic_archive_preview')
    archive.config.update(TESTING=True, MAX_CONTENT_LENGTH=4096)
    archive_lock = RLock()
    reader_key = secrets.token_hex(32)
    new_election = create_demo()

    @archive.get('/legacy/results')
    def historical_results():
        # In the proposed live integration, an existing authenticated,
        # authorized archive-viewer role must replace this fictional key.
        # No voter identity or row-level ballot endpoints are provided here.
        auth = request.headers.get('Authorization', '')
        expected = 'Bearer ' + reader_key
        if not auth.isascii() or not hmac.compare_digest(auth, expected):
            response = jsonify(error='archive viewer authorization required')
            response.headers['Cache-Control'] = 'no-store'
            return response, 403

        try:
            with archive_lock:
                rows = archive_db.execute("""
                    SELECT c.name, count(b.choice) AS votes
                    FROM candidates c
                    LEFT JOIN historical_linked_ballots b ON b.choice = c.name
                    GROUP BY c.name ORDER BY c.name
                """).fetchall()
        except sqlite3.Error:
            return jsonify(error='archive unavailable'), 503

        response = jsonify(
            election='synthetic-historical-election',
            counts=dict(rows),
            total=sum(count for _,count in rows),
        )
        response.headers['Cache-Control'] = 'no-store'
        return response

    # This is the proposed preview behavior at cutover, not a modification to
    # the active legacy route table. A real cutover still needs owner approval.
    @archive.route('/legacy/vote', methods=['GET','POST'])
    @archive.route('/legacy/vote/otp', methods=['GET','POST'])
    @archive.route('/legacy/vote/cast', methods=['GET','POST'])
    @archive.post('/legacy/election/reset')
    def legacy_writes_disabled():
        return jsonify(error='historical election is a read-only archive'), 410

    return CutoverPreview(archive, reader_key, archive_db, new_election)


def run_default_demo():
    """Run the default demo in-process, without opening a server or disk DB."""
    preview = create_cutover_preview()
    try:
        headers = {'Authorization': 'Bearer ' + preview.archive_reader_key}
        archive = preview.archive.test_client()
        before_response = archive.get('/legacy/results', headers=headers)
        if before_response.status_code != 200:
            raise RuntimeError('Synthetic archive unavailable')
        new = preview.new_election
        ticket = new.registrar.test_client().post('/demo/issue', json={
            'fictional_voter': 'dummy-1',
            'demo_access_code': new.credentials['dummy-1'],
        })
        if ticket.status_code != 201:
            raise RuntimeError('Synthetic credential issuance failed')
        cast = new.ballot_box.test_client().post('/demo/cast', json=dict(ticket.json, choice='demo-A'))
        after = archive.get('/legacy/results', headers=headers)
        if cast.status_code != 201 or after.status_code != 200 or before_response.json != after.json:
            raise RuntimeError('Synthetic cutover invariant failed')
        return {'demo_ballot_accepted': True, 'historical_archive_unchanged': True,
                'historical_aggregate': after.json}
    finally:
        preview.close()


if __name__ == '__main__':
    import json
    print(json.dumps(run_default_demo(), indent=2))
