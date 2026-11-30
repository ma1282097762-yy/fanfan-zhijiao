from datetime import datetime, timezone, timedelta
import json
import pytest
from app.meal import v1
from app.data_access import meal as store, user_scope


def recipe(name='番茄炒蛋'):
    return {'name': name, 'ingredients': ['番茄 2个', '鸡蛋 2个'], 'steps': ['洗净番茄', '打散鸡蛋', '炒熟后混合'],
            'shopping': ['番茄 2个'], 'allergens': {key: key == '鸡蛋' for key in v1.ALLERGENS},
            'unknown_ingredients': [], 'dietary_notice': ''}


@pytest.mark.parametrize('hour,expected', [(4,'次日早餐'), (5,'早餐'), (9,'早餐'), (10,'午餐'), (15,'晚餐'), (21,'次日早餐')])
def test_slot(hour, expected):
    assert v1.meal_slot(datetime(2026, 1, 1, hour)) == expected
    assert v1.meal_slot(datetime(2026, 1, 1, hour), '午餐') == '午餐'


def test_flow_isolation_and_retention(client, auth, monkeypatch):
    user = auth('v1-a'); other = auth('v1-b')
    monkeypatch.setattr(v1, 'get_source', lambda *a: '食材和做法 ' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **k: True)
    dishes = iter(['番茄炒蛋', '清炒白菜', '蒸茄子', '凉拌黄瓜'])
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **k: recipe(next(dishes)))
    assert client.post('/api/meals/v1/recommend', json={}, headers=user).status_code == 409
    assert client.put('/api/meals/v1/profile', json={'household_size': 2, 'dislikes': ['香菜']}, headers=user).status_code == 200
    assert client.get('/api/meals/v1/profile', headers=other).json()['data']['profile'] is None
    request = {'request': '想吃晚饭', 'available': ['本轮秘密食材']}
    first = client.post('/api/meals/v1/recommend', json=request, headers=user)
    assert first.status_code == 200, first.text
    data = first.json()['data']; assert data['meal'] == '晚餐' and len(data['recipe']['allergens']) == 8
    rid = data['round_id']
    assert '本轮秘密食材' not in json.dumps(client.get('/api/meals/v1/history', headers=user).json(), ensure_ascii=False)
    assert client.post('/api/meals/v1/accept', json={'round_id': rid, 'recommendation_id': data['recommendation_id']}, headers=other).status_code == 404
    for remaining in (2, 1, 0):
        result = client.post('/api/meals/v1/recommend', json={**request, 'round_id':rid}, headers=user)
        assert result.status_code == 200, result.text
        data = result.json()['data']; assert data['remaining_changes'] == remaining
    result = client.post('/api/meals/v1/recommend', json={**request, 'round_id':rid}, headers=user)
    assert result.json()['data']['message'] == '今天先随便做点'
    assert client.post('/api/meals/v1/accept', json={'round_id': rid, 'recommendation_id': data['recommendation_id']}, headers=user).json()['data']['accepted']
    with user_scope('v1-a'):
        def age(state):
            state['v1']['rounds'][0]['created_at'] = (datetime.now(timezone.utc)-timedelta(days=91)).isoformat()
        store.update('v1-a', age)
    assert client.get('/api/meals/v1/history', headers=user).json()['data']['rounds'] == []
    assert client.get('/api/meals/v1/profile', headers=user).json()['data']['profile']['household_size'] == 2


def test_source_required_and_sensitive_request(client, auth, monkeypatch):
    h = auth('v1-c')
    client.put('/api/meals/v1/profile', json={'household_size':2}, headers=h)
    monkeypatch.setattr(v1, 'get_source', lambda *a: '')
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **kw: True)
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **k: pytest.fail('model must not be called'))
    assert client.post('/api/meals/v1/recommend', json={}, headers=h).status_code == 503
    assert client.post('/api/meals/v1/recommend', json={'request':'宝宝吃什么'}, headers=h).status_code == 422
    assert client.post('/api/meals/v1/recommend', json={'request':'密码是abc123'}, headers=h).status_code == 422


def test_duplicate_rejected(client, auth, monkeypatch):
    h = auth('v1-dup')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    monkeypatch.setattr(v1, 'get_source', lambda *a: '食材 ' * 50)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **k: True)
    calls = []
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **k: calls.append(1) or recipe())
    first = client.post('/api/meals/v1/recommend', json={}, headers=h).json()['data']
    assert client.post('/api/meals/v1/recommend', json={'round_id':first['round_id']}, headers=h).status_code == 502
    assert len(calls) == 3  # first recipe, then one retry after the duplicate


def test_retry_duplicate_without_repeating_search(client, auth, monkeypatch):
    h = auth('v1-retry-duplicate')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    searches = []
    monkeypatch.setattr(v1, 'get_source', lambda *a: searches.append(1) or '食材和做法 ' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **k: True)
    dishes = iter([recipe(), recipe(), recipe('清炒白菜')])
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **k: next(dishes))
    first = client.post('/api/meals/v1/recommend', json={}, headers=h).json()['data']
    result = client.post('/api/meals/v1/recommend', json={'round_id': first['round_id']}, headers=h)
    assert result.status_code == 200
    assert result.json()['data']['recipe']['name'] == '清炒白菜'
    assert len(searches) == 2


def test_retry_explicit_disliked_ingredient_and_do_not_store_it(client, auth, monkeypatch):
    h = auth('v1-retry-dislike')
    client.put('/api/meals/v1/profile', json={'household_size': 2, 'dislikes': ['香菜']}, headers=h)
    monkeypatch.setattr(v1, 'get_source', lambda *a: '食材和做法 ' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **k: True)
    bad = recipe('香菜拌豆腐')
    dishes = iter([bad, recipe('清炒白菜')])
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **k: next(dishes))
    result = client.post('/api/meals/v1/recommend', json={}, headers=h)
    assert result.status_code == 200
    assert result.json()['data']['recipe']['name'] == '清炒白菜'
    assert '香菜拌豆腐' not in json.dumps(client.get('/api/meals/v1/history', headers=h).json(), ensure_ascii=False)


def test_persistent_dislike_conflict_is_not_returned_or_recorded(client, auth, monkeypatch):
    h = auth('v1-dislike-conflict')
    client.put('/api/meals/v1/profile', json={'household_size': 2, 'dislikes': ['香菜']}, headers=h)
    monkeypatch.setattr(v1, 'get_source', lambda *a: '食材和做法 ' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **k: True)
    calls = []
    bad = recipe()
    bad['steps'][1] = '加入香菜'
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **k: calls.append(1) or bad)
    assert client.post('/api/meals/v1/recommend', json={}, headers=h).status_code == 502
    assert len(calls) == 2
    assert client.get('/api/meals/v1/history', headers=h).json()['data']['rounds'] == []


def test_model_timeout_has_distinct_message_and_no_automatic_retry(client, auth, monkeypatch):
    h = auth('v1-model-timeout')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    monkeypatch.setattr(v1, 'get_source', lambda *a: '食材和做法 ' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **k: True)
    calls = []
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **k: calls.append(1) or {'error': 'timeout'})
    result = client.post('/api/meals/v1/recommend', json={}, headers=h)
    assert result.status_code == 504 and result.json()['detail'] == '卡住了，再点一次'
    assert len(calls) == 1


def test_clear_requires_confirmation_and_is_owner_scoped(client, auth):
    a, b = auth('v1-clear-a'), auth('v1-clear-b')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=a)
    client.put('/api/meals/v1/profile', json={'household_size': 3}, headers=b)
    assert client.post('/api/meals/v1/clear', json={'confirmed': False}, headers=a).status_code == 400
    assert client.get('/api/meals/v1/profile', headers=a).json()['data']['profile']['household_size'] == 2
    assert client.post('/api/meals/v1/clear', json={'confirmed': True}, headers=a).status_code == 200
    assert client.get('/api/meals/v1/profile', headers=a).json()['data']['profile'] is None
    assert client.get('/api/meals/v1/profile', headers=b).json()['data']['profile']['household_size'] == 3


def test_source_search_does_not_include_private_profile(monkeypatch):
    calls = []
    def route(kind, **kwargs):
        calls.append((kind, kwargs))
        if kind == 'search': return {'items':[{'url':'https://example.com/recipe'}]}
        return {'items':[{'markdown':'食材和做法'*40}]}
    monkeypatch.setattr(v1.crawl_router, 'route', route)
    assert v1.get_source('owner', '晚餐')
    assert calls[0][1]['query'] == '晚餐 家常菜 菜谱 做法'


def test_public_recipe_fallback_is_labeled(monkeypatch):
    def route(adapter, **kwargs):
        if adapter == 'search':
            return {'items': []}
        if adapter == 'recipe.github_catalog':
            return {'items': [{'markdown': 'dishes/home/西红柿炒蛋.md'}]}
        assert adapter == 'recipe.github_page'
        return {'items': [{'markdown': '一份公开菜谱的食材与做法'}]}
    monkeypatch.delenv('MEAL_RECIPE_SOURCE', raising=False)
    monkeypatch.setattr(v1.crawl_router, 'route', route)
    source, notice = v1.get_source('owner', '晚餐')
    assert '公开菜谱' in source
    assert '覆盖范围有限' in notice


def test_recipe_source_prefers_ingredients_and_excludes_seen_or_dislikes():
    paths = ['dishes/home/西红柿炒蛋.md', 'dishes/home/红烧肉.md', 'dishes/home/花生粥.md']
    ranked = v1._recipe_candidates(paths, request='家里有番茄和鸡蛋', dislikes=['花生'])
    assert ranked[0][2].endswith('西红柿炒蛋.md')
    assert all('花生' not in item[2] for item in ranked)
    ranked = v1._recipe_candidates(paths, request='家里有番茄', seen=['西红柿炒蛋'])
    assert all('西红柿炒蛋' not in item[2] for item in ranked)
    ranked = v1._recipe_candidates(paths, request='番茄', seen=['番茄炒鸡蛋'])
    assert all('西红柿炒蛋' not in item[2] for item in ranked)


def test_shopping_excludes_only_explicit_pantry_and_warns_about_amounts():
    shopping = ['西红柿 2个', '鸡蛋 2个', '盐 少许']
    remaining, present = v1._reconcile_pantry(shopping, '家里有番茄和鸡蛋，想做晚饭', [])
    assert remaining == ['盐 少许']
    assert present == ['番茄', '鸡蛋']
    remaining, present = v1._reconcile_pantry(shopping, '家里没有鸡蛋', [])
    assert remaining == shopping and present == []
    remaining, present = v1._reconcile_pantry(shopping, '', ['鸡蛋'])
    assert remaining == ['西红柿 2个', '盐 少许'] and present == ['鸡蛋']


def test_recipe_preferences_and_explicit_requests_reach_model(monkeypatch):
    monkeypatch.setattr(v1, 'get_source', lambda *args: '菜谱参考资料')
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda **kwargs: True)
    monkeypatch.setattr(v1, 'verify_output', lambda *args: None)
    seen = []
    def generate(system, user, **kwargs):
        seen.append((system, user))
        return {**recipe('烤鱼'), 'estimated_minutes': 40}
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', generate)
    body = v1.Recommend(request='我想做烤鱼，可以复杂一点')
    result = v1.make_recipe('test-user', body, {'household_size': 1, 'dislikes': []}, '晚餐', [])
    assert result['name'] == '烤鱼' and result['estimated_minutes'] == 40
    assert '常见、普通家庭容易做的家常菜' in seen[0][0]
    assert '用户明确要求特殊菜品' in seen[0][0]
    assert '我想做烤鱼，可以复杂一点' in seen[0][1]


def test_only_known_pantry_items_removed_from_shopping():
    remaining, known = v1._reconcile_pantry(
        ['鸡蛋 2个', '西红柿 1个', '米饭 1碗'],
        '家里只有鸡蛋和西红柿，15分钟内做一人晚饭，不想买其他食材。', [])
    assert remaining == ['米饭 1碗']
    assert set(known) == {'鸡蛋', '西红柿'}


def test_estimated_time_is_optional_and_bounded():
    assert v1.Recipe.model_validate(recipe()).estimated_minutes is None
    assert v1.Recipe.model_validate({**recipe(), 'estimated_minutes': 15}).estimated_minutes == 15
    with pytest.raises(ValueError):
        v1.Recipe.model_validate({**recipe(), 'estimated_minutes': 0})
