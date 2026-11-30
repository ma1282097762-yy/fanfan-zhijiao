from tests.conftest import RawTestClient
import pytest

from app.main import app
from app.meal import pet
_real_desktop_launcher = pet._launch_local_desktop


@pytest.fixture(autouse=True)
def clear_pair_codes(monkeypatch):
    # Tests must never launch the user's actual desktop application.
    monkeypatch.setattr(pet, '_launch_local_desktop', lambda request: 'unavailable')
    with pet._lock:
        pet._codes.clear()
        pet._attempts.clear()
        pet._desktop_seen.clear()
    yield
    with pet._lock:
        pet._codes.clear()
        pet._attempts.clear()
        pet._desktop_seen.clear()


def test_pet_settings_are_isolated_and_strict(client, auth):
    a, b = auth('pet-test-a'), auth('pet-test-b')
    assert client.get('/api/pet/settings', headers=a).json()['data'] == {
        'page_visible': True, 'desktop_visible': False}
    assert client.put('/api/pet/settings', headers=a, json={'desktop_visible': True, 'page_visible': False}).status_code == 200
    assert client.get('/api/pet/settings', headers=a).json()['data'] == {
        'page_visible': False, 'desktop_visible': True}
    assert client.get('/api/pet/settings', headers=b).json()['data'] == {
        'page_visible': True, 'desktop_visible': False}
    assert client.put('/api/pet/settings', headers=b, json={'desktop_visible': 'true'}).status_code == 422
    assert client.put('/api/pet/settings', headers=b, json={'user_id': 'pet-test-a', 'desktop_visible': False}).status_code == 404


def test_desktop_presence_is_local_and_scoped_to_account(client, auth, monkeypatch):
    a, b=auth('pet-presence-a'), auth('pet-presence-b')
    assert client.post('/api/pet/heartbeat',headers=a).status_code == 403
    monkeypatch.setattr(pet,'_local',lambda request: None)
    assert client.post('/api/pet/heartbeat',headers=a).status_code == 200
    assert client.get('/api/pet/desktop-status',headers=a).json()['data']['connected']
    assert not client.get('/api/pet/desktop-status',headers=b).json()['data']['connected']


def test_desktop_launcher_only_opens_fixed_app_for_local_mac(monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path
    calls=[]
    monkeypatch.setattr(pet.platform,'system',lambda:'Darwin')
    monkeypatch.setattr(Path,'is_file',lambda self: True)
    monkeypatch.setattr(pet.subprocess,'Popen',lambda args,**kwargs: calls.append(args))
    request=SimpleNamespace(client=SimpleNamespace(host='127.0.0.1'),headers={},url=SimpleNamespace(scheme='http',netloc='127.0.0.1:18788'))
    assert _real_desktop_launcher(request)=='started'
    assert calls[0][0]=='/usr/bin/open'
    assert calls[0][1].endswith('/desktop/macos/米粒桌宠.app')
    request.client.host='192.0.2.1'
    assert _real_desktop_launcher(request)=='unavailable'
    assert len(calls)==1


def test_pairing_uses_one_time_code_and_same_owner(client, auth, monkeypatch):
    monkeypatch.setattr(pet, '_local', lambda request: None)
    owner = auth('pet-pair-owner')
    client.put('/api/pet/settings', headers=owner, json={'desktop_visible': True})
    code = client.post('/api/pet/pair', headers=owner).json()['data']['code']
    with RawTestClient(app) as desktop:
        result = desktop.post('/api/pet/pair/redeem', json={'code': code})
        assert result.status_code == 200
        assert desktop.get('/api/pet/settings').json()['data']['desktop_visible'] is True
        assert desktop.post('/api/pet/pair/redeem', json={'code': code}).status_code == 400


def test_pair_codes_expire_and_requests_must_be_local(client, auth, monkeypatch):
    assert client.post('/api/pet/pair', headers=auth('pet-local')).status_code == 403
    monkeypatch.setattr(pet, '_local', lambda request: None)
    code = client.post('/api/pet/pair', headers=auth('pet-local')).json()['data']['code']
    with pet._lock:
        uid, _ = pet._codes[pet._digest(code)]
        pet._codes[pet._digest(code)] = (uid, 0)
    assert client.post('/api/pet/pair/redeem', json={'code': code}).status_code == 400


def test_pairing_registered_account_gets_valid_session(client, auth, monkeypatch):
    from app.data_access import accounts
    import time

    monkeypatch.setattr(pet, '_local', lambda request: None)
    owner_id = 'pet-registered-owner'
    with accounts.connect() as db:
        db.execute('INSERT OR IGNORE INTO accounts VALUES (?, ?, ?, ?, ?)',
                   (owner_id, 'pet-test@example.invalid', b'salt', b'hash', int(time.time())))
    # A registered user authenticates with the account session, rather than a guest token.
    with accounts.connect() as db:
        token = accounts.new_session(db, owner_id)
    headers = {'Authorization': 'Bearer ' + token}
    client.put('/api/pet/settings', headers=headers, json={'desktop_visible': True})
    code = client.post('/api/pet/pair', headers=headers).json()['data']['code']
    with RawTestClient(app) as desktop:
        assert desktop.post('/api/pet/pair/redeem', json={'code': code}).status_code == 200
        assert desktop.get('/api/pet/settings').json()['data']['desktop_visible'] is True


def test_context_only_returns_owned_recent_thread(client, auth, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.data_access import meal, user_scope
    from app import graph
    now=datetime.now(timezone.utc)
    with user_scope('pet-context-a'):
        def seed(state):
            state['v1']={'chat':[
                {'at':now.isoformat(),'thread_id':'owner-thread'},
                {'at':now.isoformat(),'thread_id':'foreign-thread'},
                {'at':(now-timedelta(days=95)).isoformat(),'thread_id':'expired-thread'},
            ]}
        meal.update('pet-context-a',seed)
    monkeypatch.setattr(graph,'get_thread_snapshot',lambda tid:{'exists':True,'user_id': 'someone-else' if tid=='foreign-thread' else 'pet-context-a'})
    result=client.get('/api/pet/context',headers=auth('pet-context-a')).json()['data']
    assert result['user_id']=='pet-context-a' and result['thread_id']=='owner-thread'
    assert client.get('/api/pet/context',headers=auth('pet-context-b')).json()['data']['thread_id']==''


def test_paired_pet_uses_same_profile_and_meal_recall(client, auth, monkeypatch):
    from app.data_access import meal, user_scope
    from datetime import datetime, timezone
    monkeypatch.setenv('FANFAN_MODE','1')
    monkeypatch.setattr(pet,'_local',lambda request:None)
    uid='pet-shared-profile'
    owner=auth(uid)
    assert client.put('/api/meals/v1/profile',headers=owner,json={'household_size':2,'dislikes':['香菜'],'taste':'不辣'}).status_code==200
    with user_scope(uid):
        def seed(state):
            state.setdefault('v1',{}).setdefault('chat',[]).append({'id':'past-meal','at':datetime.now(timezone.utc).isoformat(),'type':'user','data':{'text':'我昨天吃了番茄炒蛋'}})
        meal.update(uid,seed)
    code=client.post('/api/pet/pair',headers=owner).json()['data']['code']
    with RawTestClient(app) as desktop:
        assert desktop.post('/api/pet/pair/redeem',json={'code':code}).status_code==200
        profile=desktop.get('/api/meals/v1/profile').json()['data']['profile']
        assert profile['household_size']==2 and '香菜' in profile['dislikes']
        first=desktop.post('/api/chat',json={'message':'今天吃啥'}).json()
        assert '正经吃一顿' in first['data']['meal_pick']['options']
        assert '冰箱' not in str(first)
        recalled=desktop.post('/api/chat',json={'message':'昨天我吃了什么？'}).json()
        assert '番茄炒蛋' in recalled['data']['messages'][0]['content']
        context=desktop.get('/api/pet/context').json()['data']
        assert context['user_id']==uid and context['thread_id']
