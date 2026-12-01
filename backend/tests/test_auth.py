import time

from fastapi.testclient import TestClient

from app.auth.security import hash_password, issue_token, read_token, verify_password
from tests.conftest import CSRF


def test_register_login_me_logout(client):
    r = client.post('/api/auth/register', json={'email': '  Alice@Example.COM ', 'password': 'correct-horse-1'})
    assert r.status_code == 201 and r.json()['email'] == 'alice@example.com'
    assert 'password' not in r.text and 'scrypt' not in r.text
    cookie = r.headers['set-cookie'].lower()
    assert 'httponly' in cookie and 'samesite=lax' in cookie and 'path=/' in cookie
    assert client.get('/api/auth/me').json()['email'] == 'alice@example.com'
    old = client.cookies.get('percollate_session')
    assert client.post('/api/auth/logout').status_code == 204
    assert client.get('/api/auth/me').status_code == 401
    client.cookies.clear(); client.cookies.set('percollate_session', old)   # replaying the old token fails after logout
    assert client.get('/api/auth/me').status_code == 401
    client.cookies.clear()
    r = client.post('/api/auth/login', json={'email': 'alice@example.com', 'password': 'correct-horse-1'})
    assert r.status_code == 200 and 'password' not in r.text
    assert client.get('/api/auth/me').status_code == 200


def test_duplicate_registration_case_insensitive(client):
    assert client.post('/api/auth/register', json={'email': 'dup@example.com', 'password': 'password-123'}).status_code == 201
    r = client.post('/api/auth/register', json={'email': 'DUP@example.com', 'password': 'password-456'})
    assert r.status_code == 409 and r.json()['error']['code'] == 'CONFLICT'


def test_wrong_password_and_unknown_user_same_message(client):
    client.post('/api/auth/register', json={'email': 'x@example.com', 'password': 'password-123'})
    a = client.post('/api/auth/login', json={'email': 'x@example.com', 'password': 'wrong-password'})
    b = client.post('/api/auth/login', json={'email': 'nobody@example.com', 'password': 'wrong-password'})
    assert a.status_code == b.status_code == 401 and a.json()['error']['message'] == b.json()['error']['message']


def test_short_password_and_bad_email_rejected(client):
    assert client.post('/api/auth/register', json={'email': 'y@example.com', 'password': 'short'}).status_code == 422
    assert client.post('/api/auth/register', json={'email': 'not-an-email', 'password': 'password-123'}).status_code == 422


def test_unauthenticated_rejected(client):
    for m, u in [('get', '/api/projects'), ('post', '/api/projects'), ('get', '/api/auth/me')]:
        r = getattr(client, m)(u, **({'json': {'name': 'x'}} if m == 'post' else {}))
        assert r.status_code == 401 and r.json()['error']['code'] == 'UNAUTHENTICATED'


def test_session_expiry_and_tampering(client):
    r = client.post('/api/auth/register', json={'email': 'e@example.com', 'password': 'password-123'})
    uid = r.json()['id']
    expired = issue_token(uid, 0, ttl_seconds=60, now=time.time() - 3600)
    assert read_token(expired) is None
    client.cookies.clear(); client.cookies.set('percollate_session', expired)
    assert client.get('/api/auth/me').status_code == 401
    good = issue_token(uid, 0)
    payload, sig = good.split('.')
    client.cookies.clear(); client.cookies.set('percollate_session', payload + '.' + sig[:-2] + ('AA' if sig[-2:] != 'AA' else 'BB'))
    assert client.get('/api/auth/me').status_code == 401
    client.cookies.clear(); client.cookies.set('percollate_session', good)
    assert client.get('/api/auth/me').status_code == 200


def test_csrf_header_and_origin_required(client):
    raw = TestClient(client.app)                                 # no CSRF header
    r = raw.post('/api/auth/register', json={'email': 'c@example.com', 'password': 'password-123'})
    assert r.status_code == 403 and r.json()['error']['code'] == 'CSRF_REJECTED'
    r = client.post('/api/auth/register', json={'email': 'c@example.com', 'password': 'password-123'}, headers={'Origin': 'https://evil.example'})
    assert r.status_code == 403
    r = client.post('/api/auth/register', json={'email': 'c@example.com', 'password': 'password-123'}, headers={'Origin': 'http://localhost:5173'})
    assert r.status_code == 201


def test_password_hashing_properties():
    h1, h2 = hash_password('same-password'), hash_password('same-password')
    assert h1 != h2 and h1.startswith('scrypt$') and 'same-password' not in h1      # unique salts, no plaintext
    assert verify_password('same-password', h1) and not verify_password('other', h1) and not verify_password('x', 'garbage')
