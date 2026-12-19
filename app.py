import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from validation import FIELDS, Status, check, question

ROOT = Path(__file__).resolve().parent
DEMO = {'name': 'Rahul Kumar', 'email': 'hiii', 'phone': '98765432101', 'address': 'Kochi'}
COOKIE = 'candidate_demo_session'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class CandidateInput(BaseModel):
    # Blank fields are intentional: the interview should request missing details.
    name: str = Field(default='', max_length=500)
    email: str = Field(default='', max_length=500)
    phone: str = Field(default='', max_length=500)
    address: str = Field(default='', max_length=500)


class ProposedAnswer(BaseModel):
    field: str
    value: str = Field(max_length=500)


class Confirmation(BaseModel):
    proposal_id: str = Field(min_length=1, max_length=128)
    confirmed: bool


def create_app(db_path=None):
    db_path = str(db_path or os.environ.get('CANDIDATE_DB', ROOT / 'candidate.db'))

    @contextmanager
    def db(write=False):
        conn = sqlite3.connect(db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        try:
            if write:
                conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    with db() as conn:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS candidates (
            id TEXT PRIMARY KEY, details TEXT NOT NULL,
            confirmations TEXT NOT NULL DEFAULT '{}', version INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id)
        );
        CREATE TABLE IF NOT EXISTS proposals (
            id TEXT PRIMARY KEY, token_hash TEXT NOT NULL REFERENCES sessions(token_hash),
            field TEXT NOT NULL, value TEXT NOT NULL, version INTEGER NOT NULL,
            status TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, candidate_id TEXT NOT NULL REFERENCES candidates(id),
            field TEXT NOT NULL, old_value TEXT, new_value TEXT NOT NULL,
            event TEXT NOT NULL, timestamp TEXT NOT NULL
        );
        ''')

    app = FastAPI(title='Candidate Detail Checks', version='1.1.0')

    def session(conn, request):
        token = request.cookies.get(COOKIE)
        if not token:
            raise HTTPException(401, 'Start the demo first.')
        row = conn.execute('SELECT * FROM sessions WHERE token_hash = ?', (digest(token),)).fetchone()
        if row is None:
            raise HTTPException(401, 'Invalid demo session.')
        return row

    def candidate(conn, sess):
        row = conn.execute('SELECT * FROM candidates WHERE id = ?', (sess['candidate_id'],)).fetchone()
        return row, json.loads(row['details']), json.loads(row['confirmations'])

    def state(conn, sess):
        row, details, confirmations = candidate(conn, sess)
        checks = []
        for field in FIELDS:
            value = details.get(field)
            assessed = check(field, value)
            confirmed = assessed.status == Status.UNCERTAIN and confirmations.get(field) == assessed.value
            checks.append({'field': field, 'value': value, 'status': assessed.status.value,
                           'reason': assessed.reason, 'confirmed': confirmed,
                           'question': None if assessed.status == Status.VALID or confirmed else question(field, assessed.status)})
        pending = [c for c in checks if c['question']]
        audit = [dict(r) for r in conn.execute('SELECT field, old_value, new_value, event, timestamp FROM audit WHERE candidate_id = ? ORDER BY id', (row['id'],))]
        return {'checks': checks, 'pending_count': len(pending), 'next_question': pending[0] if pending else None,
                'phase': 'detail_check' if pending else 'hr_interview',
                'interview_question': None if pending else 'Could you tell me a little about your experience and background?',
                'audit': audit}

    @app.middleware('http')
    async def prevent_caching(request, call_next):
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.get('/', include_in_schema=False)
    def home():
        return FileResponse(ROOT / 'static' / 'index.html')

    @app.get('/app.js', include_in_schema=False)
    def script():
        return FileResponse(ROOT / 'static' / 'app.js', media_type='application/javascript')

    def new_demo_session(conn, response, details):
        # Each new candidate gets a separate record, token and correction history.
        token = secrets.token_urlsafe(32)
        token_hash = digest(token)
        candidate_id = secrets.token_hex(16)
        conn.execute('INSERT INTO candidates(id, details) VALUES (?, ?)',
                     (candidate_id, json.dumps(details)))
        conn.execute('INSERT INTO sessions VALUES (?, ?)', (token_hash, candidate_id))
        response.set_cookie(COOKIE, token, httponly=True, samesite='strict', secure=False)
        return conn.execute('SELECT * FROM sessions WHERE token_hash = ?', (token_hash,)).fetchone()

    @app.post('/api/start')
    def start(request: Request, response: Response):
        # Automatically starts the original synthetic demo; never accepts a candidate ID.
        with db(write=True) as conn:
            try:
                sess = session(conn, request)
            except HTTPException:
                sess = new_demo_session(conn, response, DEMO)
            return state(conn, sess)

    @app.post('/api/new-candidate')
    def new_candidate(details: CandidateInput, response: Response):
        # Local assessment only: these inputs represent synthetic pre-existing details,
        # not confirmed corrections. The regular propose/confirm workflow still applies.
        with db(write=True) as conn:
            sess = new_demo_session(conn, response, details.model_dump())
            return state(conn, sess)

    @app.get('/api/state')
    def get_state(request: Request):
        with db() as conn:
            return state(conn, session(conn, request))

    @app.post('/api/propose')
    def propose(answer: ProposedAnswer, request: Request):
        with db(write=True) as conn:
            sess = session(conn, request)
            current = state(conn, sess)['next_question']
            if not current or answer.field != current['field']:
                raise HTTPException(409, 'This is not the current pending question.')
            conn.execute('DELETE FROM proposals WHERE token_hash = ?', (sess['token_hash'],))
            assessed = check(answer.field, answer.value)
            if assessed.status not in (Status.VALID, Status.UNCERTAIN):
                return {'accepted': False, 'status': assessed.status.value, 'message': assessed.reason}
            row, _, _ = candidate(conn, sess)
            proposal_id = secrets.token_urlsafe(24)
            conn.execute('INSERT INTO proposals VALUES (?, ?, ?, ?, ?, ?)', (proposal_id, sess['token_hash'], answer.field, assessed.value, row['version'], assessed.status.value))
            return {'accepted': True, 'proposal_id': proposal_id, 'field': answer.field, 'value': assessed.value,
                    'status': assessed.status.value, 'message': assessed.reason + ' Confirm before saving.'}

    @app.post('/api/confirm')
    def confirm(answer: Confirmation, request: Request):
        with db(write=True) as conn:
            sess = session(conn, request)
            proposal = conn.execute('SELECT * FROM proposals WHERE id = ? AND token_hash = ?', (answer.proposal_id, sess['token_hash'])).fetchone()
            if not proposal:
                raise HTTPException(404, 'Proposal not found or already used.')
            row, details, confirmations = candidate(conn, sess)
            if proposal['version'] != row['version']:
                raise HTTPException(409, 'Candidate details changed. Reload and try again.')
            if not answer.confirmed:
                conn.execute('DELETE FROM proposals WHERE id = ?', (proposal['id'],))
                return state(conn, sess)
            field, value = proposal['field'], proposal['value']
            old = details.get(field)
            assessed = check(field, value)
            if assessed.status not in (Status.VALID, Status.UNCERTAIN):
                raise HTTPException(409, 'Value is no longer acceptable.')
            details[field] = assessed.value
            confirmations.pop(field, None)
            if assessed.status == Status.UNCERTAIN:
                confirmations[field] = assessed.value
            conn.execute('UPDATE candidates SET details = ?, confirmations = ?, version = version + 1 WHERE id = ?', (json.dumps(details), json.dumps(confirmations), row['id']))
            conn.execute('INSERT INTO audit(candidate_id, field, old_value, new_value, event, timestamp) VALUES (?, ?, ?, ?, ?, ?)',
                         (row['id'], field, old, assessed.value, 'correction' if old != assessed.value else 'confirmation', now()))
            conn.execute('DELETE FROM proposals WHERE id = ?', (proposal['id'],))
            return state(conn, sess)

    return app


app = create_app()
