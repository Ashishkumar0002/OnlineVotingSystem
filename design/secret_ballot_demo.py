"""Disposable educational secret-ballot flow; never imports the legacy app.

Create with create_demo() and use Flask test_client() only. No network
listener, persistent database, actual voter identity, or migration support.
HMAC authenticity is NOT blind signing: issuer can correlate live requests.
"""
from dataclasses import dataclass
from hashlib import sha256
import hmac
import secrets
import sqlite3
from threading import RLock

from flask import Flask, jsonify, request


def _json_fields(*fields):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) != set(fields):
        return None
    if any(not isinstance(data[field], str) for field in fields):
        return None
    return data


def _mac(key, election, nonce):
    return hmac.new(key, b'demo-ballot-v2\0' + election.encode('ascii') + b'\0' + nonce, sha256).digest()


@dataclass
class Demo:
    registrar: Flask
    ballot_box: Flask
    credentials: dict
    participation: sqlite3.Connection
    ballots: sqlite3.Connection

    def close(self):
        self.participation.close()
        self.ballots.close()


def create_demo():
    """Create two ephemeral applications and two distinct SQLite stores.

    Only preloaded fictional participants are accepted. A caller can inspect
    the output for teaching; this is not safe as a public election service.
    """
    election = 'synthetic-election-v2'
    choices = ('demo-A', 'demo-B')
    credentials = {name: secrets.token_hex(32) for name in ('dummy-1','dummy-2','dummy-3')}
    key = secrets.token_bytes(32)
    registry_db = sqlite3.connect(':memory:', check_same_thread=False)
    ballot_db = sqlite3.connect(':memory:', isolation_level=None, check_same_thread=False)
    registry_db.execute('CREATE TABLE participation (election TEXT NOT NULL, fictional_voter TEXT NOT NULL, PRIMARY KEY(election,fictional_voter))')
    ballot_db.execute('CREATE TABLE spent (digest TEXT PRIMARY KEY)')
    ballot_db.execute('CREATE TABLE ballots (ballot_id TEXT PRIMARY KEY, choice TEXT NOT NULL)')
    registry_lock, ballot_lock = RLock(), RLock()

    registrar = Flask('synthetic_registrar')
    box = Flask('synthetic_ballot_box')
    for app in (registrar, box):
        app.config.update(TESTING=True, MAX_CONTENT_LENGTH=4096)

    @registrar.post('/demo/issue')
    def issue():
        fields = _json_fields('fictional_voter', 'demo_access_code')
        if fields is None:
            return jsonify(error='invalid demo request'), 400
        voter = fields['fictional_voter']
        access_code = fields['demo_access_code']
        known = credentials.get(voter)
        if known is None or not access_code.isascii() or not hmac.compare_digest(known, access_code):
            return jsonify(error='not a recognized demo participant'), 403
        # Generate token before claim; only the issuer response carries it.
        # The registrar still sees this token in memory, so this is not
        # cryptographic unlinkability. No token/voter mapping is stored.
        nonce = secrets.token_bytes(32)
        token = (nonce + _mac(key, election, nonce)).hex()
        try:
            with registry_lock, registry_db:
                registry_db.execute('INSERT INTO participation VALUES (?,?)', (election,voter))
        except sqlite3.IntegrityError:
            return jsonify(error='demo credential already issued'), 409
        except sqlite3.Error:
            return jsonify(error='demo issuance failed'), 503
        response = jsonify(election=election, credential=token)
        response.headers['Cache-Control'] = 'no-store'
        return response, 201

    @box.post('/demo/cast')
    def cast():
        fields = _json_fields('election', 'credential', 'choice')
        if fields is None or fields['choice'] not in choices:
            return jsonify(error='invalid demo ballot'), 400
        if fields['election'] != election:
            return jsonify(error='wrong demo election'), 403
        raw = fields['credential']
        try:
            if len(raw) != 128 or not raw.isascii():
                raise ValueError
            token = bytes.fromhex(raw)
            if len(token) != 64:
                raise ValueError
        except ValueError:
            return jsonify(error='invalid demo credential'), 403
        nonce, supplied = token[:32], token[32:]
        if not hmac.compare_digest(supplied, _mac(key, election, nonce)):
            return jsonify(error='invalid demo credential'), 403
        digest = sha256(token).hexdigest()
        # This transaction prevents replay and leaves no stored join key
        # between spent credential hashes and random ballot identifiers.
        with ballot_lock:
            try:
                ballot_db.execute('BEGIN IMMEDIATE')
                ballot_db.execute('INSERT INTO spent VALUES (?)', (digest,))
                ballot_db.execute('INSERT INTO ballots VALUES (?,?)', (secrets.token_hex(32), fields['choice']))
                ballot_db.execute('COMMIT')
            except sqlite3.IntegrityError:
                if ballot_db.in_transaction:
                    ballot_db.execute('ROLLBACK')
                return jsonify(error='demo credential spent or ballot rejected'), 409
            except sqlite3.Error:
                if ballot_db.in_transaction:
                    ballot_db.execute('ROLLBACK')
                return jsonify(error='demo vote failed'), 503
        return jsonify(accepted=True), 201

    return Demo(registrar, box, credentials, registry_db, ballot_db)
