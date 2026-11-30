from datetime import datetime, timedelta, timezone

from app import main
from app.data_access import meal, user_scope
from app.meal import v1
from app.models import ApiResponse


def test_chat_sync_privacy_isolation_clear_and_late_turn(client, auth, monkeypatch):
    monkeypatch.setenv('FANFAN_MODE', '1')
    monkeypatch.setattr(main, '_chat', lambda body: ApiResponse(
        thread_id='synthetic', status='chat', data={'messages': [{'role':'assistant', 'content':'可以做番茄炒蛋'}]}))
    owner, other = auth('sync-owner'), auth('sync-other')
    request_id = 'a' * 32
    assert client.post('/api/chat', headers=owner, json={'message':'今晚吃什么', 'request_id':request_id}).status_code == 200
    assert client.get('/api/turns/' + request_id, headers=owner).status_code == 200
    history = client.get('/api/meals/v1/chat-history', headers=owner).json()['data']
    assert [e['data']['text'] for e in history['entries']] == ['今晚吃什么', '可以做番茄炒蛋']
    assert client.get('/api/meals/v1/chat-history', headers=other).json()['data']['entries'] == []
    assert client.post('/api/chat', headers=owner, json={'message':'密码是synthetic-secret'}).status_code == 200
    history = client.get('/api/meals/v1/chat-history', headers=owner).json()['data']
    assert 'synthetic-secret' not in str(history)
    old_epoch = history['epoch']
    assert client.post('/api/meals/v1/clear', headers=owner, json={'confirmed':False}).status_code == 400
    assert client.get('/api/meals/v1/chat-history', headers=owner).json()['data']['entries']
    assert client.post('/api/meals/v1/clear', headers=owner, json={'confirmed':True}).status_code == 200
    assert client.get('/api/turns/' + request_id, headers=owner).status_code == 404
    with user_scope('sync-owner'):
        v1.record_chat('sync-owner', old_epoch, '旧请求', ApiResponse(status='chat', data={'messages':[]}))
    history = client.get('/api/meals/v1/chat-history', headers=owner).json()['data']
    assert history['entries'] == [] and history['epoch'] != old_epoch


def test_chat_expiration_keeps_preferences_and_other_users(client, auth):
    a, b = 'sync-retention-a', 'sync-retention-b'
    now = datetime.now(timezone.utc)
    with user_scope(a):
        def seed(state):
            state['v1'] = {'profile': {'household_size':2}, 'chat':[
                {'at': (now - timedelta(days=91)).isoformat(), 'type':'user', 'data':{'text':'old'}},
                {'at': now.isoformat(), 'type':'user', 'data':{'text':'new'}}]}
        meal.update(a, seed)
    with user_scope(b):
        meal.update(b, lambda state: state.update({'v1':{'chat':[{'at':now.isoformat(), 'type':'user', 'data':{'text':'other'}}]}}))
    assert [e['data']['text'] for e in client.get('/api/meals/v1/chat-history', headers=auth(a)).json()['data']['entries']] == ['new']
    assert client.get('/api/meals/v1/profile', headers=auth(a)).json()['data']['profile']['household_size'] == 2
    assert client.get('/api/meals/v1/chat-history', headers=auth(b)).json()['data']['entries'][0]['data']['text'] == 'other'


def test_import_local_history_is_idempotent_private_and_cannot_undo_clear(client, auth):
    owner = auth('sync-import')
    now = datetime.now(timezone.utc).isoformat()
    items = [{'id':'local-1', 'at':now, 'type':'user', 'data':{'text':'密码是synthetic-secret'}},
             {'id':'local-2', 'at':now, 'type':'assistant', 'data':{'text':'晚上好'}},
             {'id':'local-3', 'at':now, 'type':'confirm', 'data':{'text':'底座其他功能'}}]
    payload = {'epoch':'', 'entries':items}
    assert client.post('/api/meals/v1/chat-history/import', headers=owner, json=payload).status_code == 200
    assert client.post('/api/meals/v1/chat-history/import', headers=owner, json=payload).status_code == 200
    data = client.get('/api/meals/v1/chat-history', headers=owner).json()['data']
    assert len(data['entries']) == 2 and 'synthetic-secret' not in str(data)
    assert client.post('/api/meals/v1/clear', headers=owner, json={'confirmed':True}).status_code == 200
    assert client.post('/api/meals/v1/chat-history/import', headers=owner, json=payload).status_code == 409
    assert client.get('/api/meals/v1/chat-history', headers=owner).json()['data']['entries'] == []
