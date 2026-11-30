from uuid import uuid4

from conftest import RawTestClient as TestClient

from app.data_access import user_scope
from app.gateway.config import get_config
from app.main import app
from app.meal.images import _config


def register(client, mailbox):
    client.post('/api/session').raise_for_status()
    credentials = {'email': uuid4().hex + '@example.org', 'password': 'test-password-123'}
    email = credentials['email']
    client.post('/api/account/email-code', json={'purpose': 'register', 'email': email}).raise_for_status()
    resp = client.post('/api/account/register', json={**credentials, 'email_code': mailbox[email, 'register']})
    resp.raise_for_status()
    return credentials, resp.json()['data']


def test_recover_and_isolate_accounts(monkeypatch, mailbox):
    monkeypatch.delenv('REQUIRE_PERSONAL_API')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'deployment-key')
    monkeypatch.setenv('MEAL_IMAGE_API_KEY', 'deployment-image-key')
    monkeypatch.setenv('MEAL_IMAGE_WORKSPACE_ID', 'deployment-workspace')
    a, b, other_device = TestClient(app), TestClient(app), TestClient(app)
    a.post('/api/session')
    assert a.post('/api/chat', json={}).json()['detail']['code'] == 'account_required'
    credentials, first = register(a, mailbox)
    _, second = register(b, mailbox)
    assert a.post('/api/chat', json={}).json()['detail']['code'] == 'model_required'
    for client, provider, key in [(a, 'deepseek', 'first-private-key'), (b, 'qwen', 'second-private-key')]:
        result = client.put('/api/account/model', json={'provider': provider, 'model': 'test-model', 'key': key})
        assert result.status_code == 200
        assert key not in client.get('/api/account/model').text
    with user_scope(first['user_id']):
        spec = get_config().chain('fast')[0]
        assert spec.vendor == 'deepseek' and spec.api_key() == 'first-private-key'
        assert _config() is None
    with user_scope(second['user_id']):
        spec = get_config().chain('strong')[0]
        assert spec.vendor == 'qwen' and spec.api_key() == 'second-private-key'
    reset = {**credentials, 'password': 'new-secret-456', 'recovery_code': first['recovery_code']}
    assert other_device.post('/api/account/reset-password', json={**reset, 'recovery_code': 'wrong'}).status_code == 400
    result = other_device.post('/api/account/reset-password', json=reset)
    assert result.json()['data']['user_id'] == first['user_id']
    assert result.json()['data']['recovery_code'] != first['recovery_code']
    assert a.get('/api/account/model').status_code == 401
    assert a.post('/api/account/reset-password', json=reset).status_code == 400
    assert a.post('/api/account/login', json=credentials).status_code == 401
    assert other_device.get('/api/account/model').json()['provider'] == 'deepseek'
    assert other_device.delete('/api/account/model').status_code == 200
    assert other_device.post('/api/chat', json={}).json()['detail']['code'] == 'model_required'
    assert b.get('/api/account/model').json()['provider'] == 'qwen'


def test_chat_sends_only_signed_in_users_key(monkeypatch, tmp_path, mailbox):
    import httpx
    from app.gateway import providers

    monkeypatch.setenv('REQUIRE_PERSONAL_API', '1')
    monkeypatch.setenv('FANFAN_MODE', '1')
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'deployment-key')
    sent = []

    def upstream(request):
        sent.append((request.url.host, request.headers['Authorization']))
        return httpx.Response(200, json={'choices': [{'message': {'role': 'assistant', 'content': '下班辛苦了。'}}]})

    providers.set_transport_factory(lambda: httpx.MockTransport(upstream))
    try:
        for provider, host in [('deepseek', 'api.deepseek.com'), ('qwen', 'dashscope.aliyuncs.com')]:
            client = TestClient(app)
            register(client, mailbox)
            key = uuid4().hex
            client.put('/api/account/model', json={'provider': provider, 'model': 'example', 'key': key}).raise_for_status()
            sent.clear()
            response = client.post('/api/chat', json={'message': '下班了，陪我聊聊天吧'})
            response.raise_for_status()
            assert sent and set(sent) == {(host, 'Bearer ' + key)}
            assert key not in response.text
    finally:
        providers.set_transport_factory(None)
