"""Account lifecycle using isolated credential storage and synthetic users."""
import sqlite3
import pytest
from tests.conftest import RawTestClient
from app.main import app
from app.data_access import accounts


@pytest.fixture
def account_db(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, 'path', lambda: tmp_path / 'accounts.db')
    monkeypatch.delenv('DATABASE_URL', raising=False)
    return tmp_path / 'accounts.db'


def credentials(email='family@example.com', password='test-password-123'):
    return {'email': email, 'password': password}


def verified_registration(client, mailbox, email='family@example.com'):
    client.post('/api/account/email-code', json={'purpose': 'register', 'email': email}).raise_for_status()
    return client.post('/api/account/register', json={**credentials(email), 'email_code': mailbox[email, 'register']})


def test_register_preserves_guest_data_login_isolation_and_logout(account_db, monkeypatch, mailbox):
    with RawTestClient(app) as first, RawTestClient(app) as second:
        uid = first.post('/api/session').json()['data']['user_id']
        guest_cookie = first.cookies.get('ja_session')
        assert first.put('/api/meals/v1/profile', json={'household_size': 3, 'dislikes':['香菜']}).status_code == 200
        from app.data_access import user_scope, meal
        with user_scope(uid):
            def seed_history(state):
                state['v1']['rounds'] = [{'id': 'test-round', 'created_at': '2099-01-01T00:00:00+00:00',
                                          'recommendations': [], 'meal': '晚餐'}]
            meal.update(uid, seed_history)
        created = first.post('/api/account/register', json=credentials())
        assert created.status_code == 200 and created.json()['data']['user_id'] == uid
        account_cookie = first.cookies.get('ja_session')
        assert first.get('/api/account/email-status').json()['verified'] is False
        assert len(first.get('/api/account/model').json()['providers']) == 6
        assert account_cookie.startswith('v2.')
        assert first.post('/api/session').json()['data']['registered'] is True
        assert first.cookies.get('ja_session') == account_cookie
        assert first.get('/api/meals/v1/profile').json()['data']['profile']['household_size'] == 3
        # The old guest token can no longer impersonate the now-password-protected account.
        assert second.get('/api/meals/v1/profile', headers={'X-User-Token': guest_cookie}).status_code == 401
        assert second.post('/api/account/login', json=credentials(password='wrong-password')).status_code == 401
        assert second.post('/api/account/login', json=credentials()).json()['data']['user_id'] == uid
        assert second.get('/api/meals/v1/profile').json()['data']['profile']['dislikes'] == ['香菜']
        assert second.get('/api/meals/v1/history').json()['data']['rounds'][0]['id'] == 'test-round'
        from app.meal import v1
        from tests.test_meal_v1 import recipe
        captured = []
        monkeypatch.setattr(v1, 'get_source', lambda *a: '家常菜做法和食材' * 30)
        monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **k: k.get('task') == 'chat')
        monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda system, user, **kw: captured.append(user) or recipe())
        first_meal = second.post('/api/chat', json={'message':'今天吃什么'}).json()
        assert '想怎么吃' in first_meal['data']['messages'][0]['content']
        pick = first_meal['data']['meal_pick']
        selected = second.post('/api/chat', json={'message':'都可以，直接推荐', 'thread_id': first_meal['thread_id'],
                                'meal_pick':{'card_id':pick['id'], 'choices':['都可以，直接推荐']}})
        assert selected.status_code == 200 and selected.json()['data']['meal_card']
        assert '香菜' in captured[0] and '"household_size": 3' in captured[0]
        assert second.post('/api/account/logout').status_code == 200
        assert second.get('/api/meals/v1/profile').status_code == 401
        assert second.get('/api/meals/v1/profile', headers={'X-User-Token': account_cookie}).status_code == 200
        assert first.post('/api/account/logout').status_code == 200
        assert second.get('/api/meals/v1/profile', headers={'X-User-Token': account_cookie}).status_code == 401
    with sqlite3.connect(account_db) as db:
        salt, digest = db.execute('SELECT salt, password_hash FROM accounts').fetchone()
        assert len(salt) == 16 and len(digest) == 32
        assert b'test-password-123' not in account_db.read_bytes()
        assert account_cookie.encode() not in account_db.read_bytes()


def test_accounts_are_isolated_and_email_is_unique(account_db, mailbox):
    with RawTestClient(app) as a, RawTestClient(app) as b:
        a.post('/api/session'); b.post('/api/session')
        a.put('/api/meals/v1/profile', json={'household_size': 2})
        assert verified_registration(a, mailbox).status_code == 200
        assert b.post('/api/account/register', json=credentials('FAMILY@example.com')).status_code == 409
        assert verified_registration(b, mailbox, 'other@example.com').status_code == 200
        assert b.get('/api/meals/v1/profile').json()['data']['profile'] is None


def test_origin_and_password_constraints(account_db):
    with RawTestClient(app) as c:
        c.post('/api/session')
        assert c.post('/api/account/register', json=credentials(), headers={'Origin': 'https://evil.example'}).status_code == 403
        response = c.post('/api/account/register', json=credentials(password='short'))
        assert response.status_code == 422 and 'short' not in response.text
        assert c.post('/api/account/register', json=credentials(email='invalid')).status_code == 422


def test_login_attempts_are_limited(account_db):
    with RawTestClient(app) as c:
        for _ in range(15):
            assert c.post('/api/account/login', json=credentials()).status_code == 401
        assert c.post('/api/account/login', json=credentials()).status_code == 429


def test_verified_email_reset_and_legacy_upgrade(account_db, mailbox):
    email = credentials()['email']
    with RawTestClient(app) as owner, RawTestClient(app) as guest:
        owner.post('/api/session')
        verified_registration(owner, mailbox).raise_for_status()
        assert owner.get('/api/account/email-status').json()['verified']
        # Pre-upgrade rows have no verified email marker.
        with accounts.connect() as db:
            db.execute('DELETE FROM verified_emails')
        reset = {'email': email, 'purpose': 'reset'}
        guest.post('/api/account/email-code', json=reset).raise_for_status()
        assert (email, 'reset') not in mailbox
        owner.post('/api/account/email-code', json={'purpose':'verify'}).raise_for_status()
        owner.post('/api/account/verify-email', json={'email_code': mailbox[email,'verify']}).raise_for_status()
        assert owner.get('/api/account/email-status').json()['verified']
        guest.post('/api/account/email-code', json=reset).raise_for_status()
        new = {**credentials(password='new-test-password'), 'email_code': mailbox[email,'reset']}
        assert guest.post('/api/account/reset-password', json={**new, 'email_code': mailbox[email,'verify']}).status_code == 400
        guest.post('/api/account/reset-password', json=new).raise_for_status()
        assert guest.post('/api/account/reset-password', json=new).status_code == 400
        assert owner.get('/api/account/email-status').status_code == 401
        owner.post('/api/account/login', json=credentials(password='new-test-password')).raise_for_status()


def test_failed_delivery_can_retry_and_expired_codes_fail(account_db, mailbox, monkeypatch):
    from app.data_access import account_mail
    from unittest.mock import patch

    with RawTestClient(app) as client:
        client.post('/api/session')
        email = credentials()['email']
        payload = {'purpose': 'register', 'email': email}
        with patch.object(account_mail, 'send', side_effect=OSError):
            assert client.post('/api/account/email-code', json=payload).status_code == 503
        client.post('/api/account/email-code', json=payload).raise_for_status()
        with accounts.connect() as db:
            db.execute('UPDATE email_challenges SET issued=issued-601')
        result = client.post('/api/account/register', json={**credentials(), 'email_code': mailbox[email, 'register']})
        assert result.status_code == 400
        assert not client.post('/api/session').json()['data']['registered']
