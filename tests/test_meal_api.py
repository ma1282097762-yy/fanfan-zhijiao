"""End-to-end meal planning through authenticated HTTP endpoints."""
from app.gateway import llm_gateway


def sample():
    return {'options': [{'title': '家常饭', 'minutes': 25, 'dishes': [
        {'name': '西红柿炒蛋', 'ingredients': [
            {'name': '西红柿', 'amount': '2个', 'category': '蔬菜'},
            {'name': '鸡蛋', 'amount': '2个', 'category': '肉蛋'}], 'steps': ['洗菜', '炒熟']},
        {'name': '西红柿汤', 'ingredients': [
            {'name': '西红柿', 'amount': '1个', 'category': '蔬菜'}], 'steps': ['煮熟']}], 'notes': ''}]}


def test_meal_flow_and_isolation(client, auth, monkeypatch):
    a, b = auth('meal-user-a'), auth('meal-user-b')
    monkeypatch.setattr(llm_gateway, 'has_llm', lambda **kw: True)
    def fake(system, user, **kwargs):
        assert '花生' in user and '两人' in user
        assert kwargs['response_model'] is not None
        return sample()
    monkeypatch.setattr(llm_gateway, 'chat_json', fake)
    profile = {'household_size': 2, 'allergies': ['花生'], 'preferences': ['清淡']}
    assert client.put('/api/meals/profile', json=profile, headers=a).status_code == 200
    assert client.get('/api/meals/profile', headers=b).json()['data']['profile'] == {}
    r = client.post('/api/meals/plans', json={'people': 2, 'minutes': 30, 'available': ['鸡蛋'], 'request': '两人晚餐'}, headers=a)
    assert r.status_code == 200, r.text
    plan = r.json()['data']['plan']
    assert client.post(f"/api/meals/plans/{plan['id']}/select", json={'option_index': 0}, headers=b).status_code == 404
    assert client.get('/api/meals/shopping', headers=a).json()['data']['shopping'] is None
    r = client.post(f"/api/meals/plans/{plan['id']}/select", json={'option_index': 0}, headers=a)
    assert r.status_code == 200, r.text
    items = r.json()['data']['shopping']['items']
    assert len(items) == 2 and items[0]['amount'] == '2个 + 1个'
    items[0]['checked'] = True
    items.append({'name': '米饭', 'amount': '适量'})
    assert client.put('/api/meals/shopping', json={'items': items}, headers=a).status_code == 200
    assert client.get('/api/meals/shopping', headers=a).json()['data']['shopping']['items'][0]['checked']
    assert client.get('/api/meals/shopping', headers=b).json()['data']['shopping'] is None


def test_model_unavailable_and_invalid_output(client, auth, monkeypatch):
    headers = auth('meal-unavailable')
    body = {'people': 2, 'minutes': 30}
    monkeypatch.setattr(llm_gateway, 'has_llm', lambda **kw: False)
    assert client.post('/api/meals/plans', json=body, headers=headers).status_code == 503
    monkeypatch.setattr(llm_gateway, 'has_llm', lambda **kw: True)
    monkeypatch.setattr(llm_gateway, 'chat_json', lambda *a, **kw: {'options': []})
    assert client.post('/api/meals/plans', json=body, headers=headers).status_code == 502
    assert client.get('/api/meals/plans', headers=headers).json()['data']['plans'] == []


def test_sensitive_input_rejected(client, auth):
    headers = auth('meal-private')
    r = client.put('/api/meals/profile', json={'notes': '密码是abc123'}, headers=headers)
    assert r.status_code == 422
    assert client.get('/api/meals/profile', headers=headers).json()['data']['profile'] == {}


def test_allergy_conflicts_are_rejected_and_profile_changes_checked(client, auth, monkeypatch):
    headers = auth('meal-allergy')
    monkeypatch.setattr(llm_gateway, 'has_llm', lambda **kw: True)
    monkeypatch.setattr(llm_gateway, 'chat_json', lambda *a, **kw: sample())
    assert client.put('/api/meals/profile', json={'allergies': ['鸡蛋']}, headers=headers).status_code == 200
    assert client.post('/api/meals/plans', json={'people': 2, 'minutes': 30}, headers=headers).status_code == 502
    client.put('/api/meals/profile', json={'allergies': []}, headers=headers)
    plan = client.post('/api/meals/plans', json={'people': 2, 'minutes': 30}, headers=headers).json()['data']['plan']
    client.put('/api/meals/profile', json={'allergies': ['鸡蛋']}, headers=headers)
    r = client.post(f"/api/meals/plans/{plan['id']}/select", json={'option_index': 0}, headers=headers)
    assert r.status_code == 409
    assert client.get('/api/meals/shopping', headers=headers).json()['data']['shopping'] is None
