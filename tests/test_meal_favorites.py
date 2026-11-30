from datetime import datetime, timedelta, timezone

from app.data_access import meal, user_scope
from app.meal import v1
from tests.test_meal_v1 import recipe


def test_favorites_are_selected_owner_scoped_and_survive_recommendation_retention(client, auth, monkeypatch):
    a, b = auth('favorite-owner'), auth('favorite-other')
    client.put('/api/meals/v1/profile', json={'household_size':2}, headers=a)
    monkeypatch.setattr(v1, 'get_source', lambda *args: '食材与做法' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **kw: True)
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *args, **kw: recipe())
    result = client.post('/api/meals/v1/recommend', headers=a, json={}).json()['data']
    body = {key:result[key] for key in ('round_id', 'recommendation_id')}
    assert client.post('/api/meals/v1/favorites', headers=a, json=body).status_code == 404
    assert client.post('/api/meals/v1/accept', headers=a, json=body).status_code == 200
    assert client.post('/api/meals/v1/favorites', headers=a, json=body).status_code == 200
    assert client.post('/api/meals/v1/favorites', headers=a, json=body).status_code == 200
    assert len(client.get('/api/meals/v1/favorites', headers=a).json()['data']['favorites']) == 1
    assert client.get('/api/meals/v1/favorites', headers=b).json()['data']['favorites'] == []
    assert client.post('/api/meals/v1/favorites', headers=b, json=body).status_code == 404
    assert client.delete('/api/meals/v1/favorites/' + body['recommendation_id'], headers=b).status_code == 404
    with user_scope('favorite-owner'):
        def age(state):
            state['v1']['rounds'][0]['created_at'] = (datetime.now(timezone.utc)-timedelta(days=91)).isoformat()
            state['v1']['favorites'][0]['saved_at'] = (datetime.now(timezone.utc)-timedelta(days=1460)).isoformat()
        meal.update('favorite-owner', age)
    assert client.get('/api/meals/v1/history', headers=a).json()['data']['rounds'] == []
    saved = client.get('/api/meals/v1/favorites', headers=a).json()['data']['favorites']
    assert saved[0]['recipe']['steps'] == recipe()['steps']
    assert client.delete('/api/meals/v1/favorites/' + body['recommendation_id'], headers=a).status_code == 200
    assert client.get('/api/meals/v1/favorites', headers=a).json()['data']['favorites'] == []


def test_clear_includes_favorites_and_requires_confirmation(client, auth, monkeypatch):
    a = auth('favorite-clear')
    client.put('/api/meals/v1/profile', json={'household_size':1}, headers=a)
    monkeypatch.setattr(v1, 'get_source', lambda *args: '食材与做法' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **kw: True)
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *args, **kw: recipe())
    data = client.post('/api/meals/v1/recommend', headers=a, json={}).json()['data']
    body = {key:data[key] for key in ('round_id', 'recommendation_id')}
    client.post('/api/meals/v1/accept', headers=a, json=body)
    client.post('/api/meals/v1/favorites', headers=a, json=body)
    assert client.post('/api/meals/v1/clear', headers=a, json={'confirmed':False}).status_code == 400
    assert len(client.get('/api/meals/v1/favorites', headers=a).json()['data']['favorites']) == 1
    assert client.post('/api/meals/v1/clear', headers=a, json={'confirmed':True}).status_code == 200
    assert client.get('/api/meals/v1/favorites', headers=a).json()['data']['favorites'] == []
