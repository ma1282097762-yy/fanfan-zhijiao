"""Local account credentials and revocable sessions, separate from chat data.

SQLite is deliberately the only supported account store in this preview.
Passwords and raw session tokens are never stored.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import BackgroundTasks, APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.data_access import account_mail
from app.auth import SESSION_COOKIE, auth_configured

router = APIRouter(prefix='/api/account', tags=['accounts'])
TTL = 30 * 24 * 60 * 60
EMAIL = re.compile(r'^[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$')


def path():
    return Path(os.getenv('DATA_DIR', './data')).resolve() / 'accounts.db'


@contextmanager
def connect():
    if os.getenv('DATABASE_URL'):
        raise HTTPException(503, '当前账号功能仅支持本机 SQLite 数据库。')
    path().parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path(), timeout=10)
    os.chmod(path(), 0o600)
    try:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS accounts (
          user_id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE,
          salt BLOB NOT NULL, password_hash BLOB NOT NULL, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS verified_emails (user_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS email_challenges (
          email TEXT NOT NULL, purpose TEXT NOT NULL, owner TEXT NOT NULL, digest TEXT NOT NULL,
          issued INTEGER NOT NULL, PRIMARY KEY(email,purpose)
        );
        CREATE TABLE IF NOT EXISTS recovery_codes (user_id TEXT PRIMARY KEY, digest TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS model_settings (user_id TEXT PRIMARY KEY, config BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS account_sessions (
          token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS auth_attempts (address TEXT NOT NULL, at INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS auth_attempts_address ON auth_attempts(address, at);
        ''')
        with conn:
            yield conn
    finally:
        conn.close()


def is_registered_uid(uid):
    if not path().exists():
        return False
    with connect() as db:
        return db.execute('SELECT 1 FROM accounts WHERE user_id=?', (uid,)).fetchone() is not None


def resolve_session(token):
    if not token.startswith('v2.') or len(token) > 128 or not path().exists():
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    with connect() as db:
        row = db.execute('SELECT user_id FROM account_sessions WHERE token_hash=? AND expires>?',
                         (digest, int(time.time()))).fetchone()
    return row[0] if row else None


def new_session(db, uid):
    token = 'v2.' + secrets.token_urlsafe(32)
    db.execute('DELETE FROM account_sessions WHERE expires<=?', (int(time.time()),))
    db.execute('INSERT INTO account_sessions VALUES (?, ?, ?)',
               (hashlib.sha256(token.encode()).hexdigest(), uid, int(time.time()) + TTL))
    return token


def _hash(password, salt):
    return hashlib.scrypt(password.encode('utf-8'), salt=salt, n=16384, r=8, p=1, dklen=32)


def _origin(request):
    origin = request.headers.get('origin')
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme != request.url.scheme or parsed.netloc != request.url.netloc:
            raise HTTPException(403, '请求来源不匹配。')


def _rate_limit(request):
    # No forwarded header is trusted: the host must configure a trusted proxy first.
    address = request.client.host if request.client else 'unknown'
    now = int(time.time())
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM auth_attempts WHERE at<?', (now - 600,))
        count = db.execute('SELECT COUNT(*) FROM auth_attempts WHERE address=? AND at>?',
                           (address, now - 600)).fetchone()[0]
        if count >= 15:
            raise HTTPException(429, '尝试次数过多，请十分钟后再试。')
        db.execute('INSERT INTO auth_attempts VALUES (?, ?)', (address, now))


class Credentials(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(min_length=3, max_length=254)
    password: str


def _credentials(body):
    email = body.email.strip().lower()
    if (not EMAIL.fullmatch(email) or not 10 <= len(body.password) <= 128 or
            len(body.password.encode('utf-8')) > 256):
        raise HTTPException(422, '请填写有效邮箱，密码为 10 至 128 个字符。')
    return email


def _response(request, uid, token, **extra):
    response = JSONResponse({'ok': True, 'data': {'user_id': uid, **extra}})
    response.headers['Cache-Control'] = 'no-store'
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite='lax',
                        secure=request.url.scheme == 'https', max_age=TTL, path='/')
    return response


class Registration(Credentials):
    email_code: str = Field(default='', max_length=32)


class CodeRequest(BaseModel):
    email: str = Field(default='', max_length=254)
    purpose: str


def _digest(email, purpose, owner, code):
    payload = '\0'.join([email, purpose, owner, code.strip().upper()]).encode()
    return hmac.new(os.environ['AUTH_SECRET'].strip().encode(), payload, hashlib.sha256).hexdigest()


def consume_email_code(db, email, purpose, owner, code):
    digest = _digest(email, purpose, owner, code)
    deleted = db.execute('DELETE FROM email_challenges WHERE email=? AND purpose=? AND owner=? AND digest=? AND issued>?',
                         (email, purpose, owner, digest, int(time.time()) - 600))
    if deleted.rowcount != 1:
        raise HTTPException(400, '验证码无效或已过期，请重新获取。')


def deliver_code(email, purpose, code, digest):
    try:
        account_mail.send(email, purpose, code)
    except (OSError, ValueError, RuntimeError):
        logging.getLogger(__name__).warning('Account email delivery failed (%s)', purpose)
        with connect() as db:
            db.execute('DELETE FROM email_challenges WHERE email=? AND purpose=? AND digest=?', (email, purpose, digest))
        return False
    return True


@router.post('/email-code')
def send_email_code(body: CodeRequest, request: Request, background: BackgroundTasks):
    from app.session_identity import session_user
    _origin(request)
    if not auth_configured():
        raise HTTPException(503, '账号服务未配置。')
    _rate_limit(request)
    account_mail.config()
    purpose = body.purpose
    if purpose not in {'register', 'verify', 'reset'}:
        raise HTTPException(422, '验证码用途无效。')
    owner = session_user(request) or ''
    email = body.email.strip().lower()
    now = int(time.time())
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM email_challenges WHERE issued<=?', (now - 600,))
        if purpose == 'verify':
            row = db.execute('SELECT email FROM accounts WHERE user_id=?', (owner,)).fetchone()
            if not row:
                raise HTTPException(403, '请先登录账号。')
            email = row[0]
        if not EMAIL.fullmatch(email):
            raise HTTPException(422, '请填写有效邮箱。')
        account = db.execute('SELECT a.user_id,v.user_id FROM accounts a LEFT JOIN verified_emails v '
                             'ON a.user_id=v.user_id WHERE a.email=?', (email,)).fetchone()
        if purpose == 'reset':
            if not account or not account[1]:
                return {'ok': True}
            owner = account[0]
        if purpose == 'register' and (not owner or db.execute('SELECT 1 FROM accounts WHERE user_id=?', (owner,)).fetchone()):
            raise HTTPException(403, '请先刷新页面或退出已登录账号。')
        if purpose == 'register' and account:
            return {'ok': True}
        recent = db.execute('SELECT issued FROM email_challenges WHERE email=? AND purpose=?', (email, purpose)).fetchone()
        if recent and recent[0] > now - 60:
            return {'ok': True}
        code = secrets.token_hex(5).upper()
        digest = _digest(email, purpose, owner, code)
        db.execute('INSERT OR REPLACE INTO email_challenges VALUES (?,?,?,?,?)', (email, purpose, owner, digest, now))
    if purpose == 'reset':
        background.add_task(deliver_code, email, purpose, code, digest)
    elif not deliver_code(email, purpose, code, digest):
        raise HTTPException(503, '邮件发送失败，请稍后重试或联系部署者。')
    return {'ok': True}


@router.get('/email-status')
def email_status(request: Request):
    from app.session_identity import session_user
    with connect() as db:
        row = db.execute('SELECT a.email,v.user_id FROM accounts a LEFT JOIN verified_emails v '
                         'ON v.user_id=a.user_id WHERE a.user_id=?', (session_user(request),)).fetchone()
    if not row:
        raise HTTPException(403, '请先登录账号。')
    return JSONResponse({'email': row[0], 'verified': bool(row[1])}, headers={'Cache-Control': 'no-store'})


class VerifyCode(BaseModel):
    email_code: str = Field(max_length=32)


@router.post('/verify-email')
def verify_email(body: VerifyCode, request: Request):
    from app.session_identity import session_user
    _origin(request)
    _rate_limit(request)
    uid = session_user(request)
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT email FROM accounts WHERE user_id=?', (uid,)).fetchone()
        if not row:
            raise HTTPException(403, '请先登录账号。')
        consume_email_code(db, row[0], 'verify', uid, body.email_code)
        db.execute('INSERT OR IGNORE INTO verified_emails VALUES (?)', (uid,))
    return {'ok': True}


@router.post('/register')
def register(body: Registration, request: Request):
    from app.session_identity import session_user
    _origin(request)
    if not auth_configured():
        raise HTTPException(503, '账号服务未配置。')
    _rate_limit(request)
    email = _credentials(body)
    uid = session_user(request)
    if not uid or is_registered_uid(uid):
        raise HTTPException(409, '请先退出当前账号或刷新页面，再注册。')
    salt = secrets.token_bytes(16)
    hashed = _hash(body.password, salt)
    try:
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if body.email_code:
                consume_email_code(db, email, 'register', uid, body.email_code)
                db.execute('INSERT INTO verified_emails VALUES (?)', (uid,))
            db.execute('INSERT INTO accounts VALUES (?, ?, ?, ?, ?)', (uid, email, salt, hashed, int(time.time())))
            recovery_code = issue_code(db, uid)
            token = new_session(db, uid)
    except sqlite3.IntegrityError:
        raise HTTPException(409, '该邮箱已注册，或当前会话已绑定账号。') from None
    return _response(request, uid, token, recovery_code=recovery_code)


@router.post('/login')
def login(body: Credentials, request: Request):
    _origin(request)
    if not auth_configured():
        raise HTTPException(503, '账号服务未配置。')
    _rate_limit(request)
    email = _credentials(body)
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT user_id, salt, password_hash FROM accounts WHERE email=?', (email,)).fetchone()
        salt = row[1] if row else bytes(16)
        hashed = _hash(body.password, salt)
        if not row or not hmac.compare_digest(hashed, row[2]):
            raise HTTPException(401, '邮箱或密码不正确。')
        token = new_session(db, row[0])
    return _response(request, row[0], token)


@router.post('/logout')
def logout(request: Request):
    _origin(request)
    token = request.cookies.get(SESSION_COOKIE, '')
    if token.startswith('v2.') and path().exists():
        with connect() as db:
            db.execute('DELETE FROM account_sessions WHERE token_hash=?', (hashlib.sha256(token.encode()).hexdigest(),))
    response = JSONResponse({'ok': True})
    response.headers['Cache-Control'] = 'no-store'
    response.delete_cookie(SESSION_COOKIE, path='/')
    return response


def issue_code(db, uid):
    code = secrets.token_urlsafe(24)
    db.execute('INSERT OR REPLACE INTO recovery_codes VALUES (?,?)',
               (uid, hashlib.sha256(code.encode()).hexdigest()))
    return code


class ResetCredentials(Credentials):
    recovery_code: str = Field(default='', max_length=128)
    email_code: str = Field(default='', max_length=32)


@router.post('/reset-password')
def reset_password(body: ResetCredentials, request: Request):
    _origin(request)
    if not auth_configured():
        raise HTTPException(503, '账号服务未配置。')
    _rate_limit(request)
    email = _credentials(body)
    digest = hashlib.sha256(body.recovery_code.strip().encode()).hexdigest()
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if body.email_code:
            row = db.execute('SELECT a.user_id FROM accounts a JOIN verified_emails v '
                             'ON a.user_id=v.user_id WHERE a.email=?', (email,)).fetchone()
            consume_email_code(db, email, 'reset', row[0] if row else '', body.email_code)
        else:
            row = db.execute('SELECT a.user_id,r.digest FROM accounts a JOIN recovery_codes r '
                             'ON a.user_id=r.user_id WHERE a.email=?', (email,)).fetchone()
            if not row or not hmac.compare_digest(digest, row[1]):
                raise HTTPException(400, '邮箱或恢复码不正确。')
        uid = row[0]
        db.execute('DELETE FROM email_challenges WHERE owner=?', (uid,))
        salt = secrets.token_bytes(16)
        db.execute('UPDATE accounts SET salt=?,password_hash=? WHERE user_id=?',
                   (salt, _hash(body.password, salt), uid))
        db.execute('DELETE FROM account_sessions WHERE user_id=?', (uid,))
        return _response(request, uid, new_session(db, uid), recovery_code=issue_code(db, uid))


@router.post('/recovery-code')
def rotate_code(request: Request):
    from app.data_access import current_user
    _origin(request)
    uid = current_user()
    if not is_registered_uid(uid):
        raise HTTPException(403, '请先登录。')
    with connect() as db:
        return JSONResponse({'recovery_code': issue_code(db, uid)}, headers={'Cache-Control': 'no-store'})
