from app.meal import v1
from tests.test_meal_v1 import recipe


def send(client, headers, message, thread=None, **extra):
    body = {'message': message, **extra}
    if thread:
        body['thread_id'] = thread
    response = client.post('/api/chat', json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_chat_onboarding_recommendation_and_actions(client, auth, monkeypatch):
    h = auth('meal-chat-test')
    monkeypatch.setattr(v1, 'get_source', lambda *a: '菜谱食材做法' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **kw: kw.get('task') == 'chat')
    dishes = iter([recipe('番茄炒蛋'), recipe('清炒白菜')])
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **kw: next(dishes))
    first = send(client, h, '今天吃什么？')
    assert first['status'] == 'meals' and '几个人' in first['data']['messages'][0]['content']
    tid = first['thread_id']
    second = send(client, h, '两个人', tid)
    assert '忌口' in second['data']['messages'][0]['content']
    third = send(client, h, '不吃香菜', tid)
    assert '确认' in third['data']['messages'][0]['content']
    assert client.get('/api/meals/v1/profile', headers=h).json()['data']['profile'] is None
    fourth = send(client, h, '确认', tid)
    assert '想怎么吃' in fourth['data']['messages'][0]['content']
    fourth = send(client, h, '没有', tid)
    assert fourth['status'] == 'meals' and fourth['data']['meal_card']['recipe']['name'] == '番茄炒蛋'
    assert client.get('/api/meals/v1/profile', headers=h).json()['data']['profile']['dislikes'] == ['香菜']
    card = fourth['data']['meal_card']; action = {k: card[k] for k in ('round_id', 'recommendation_id')}
    fifth = send(client, h, '换一道', tid, meal_action=action)
    assert fifth['data']['meal_card']['recipe']['name'] == '清炒白菜'
    stale = send(client, h, '就这道', tid, meal_action=action)
    assert '过期' in stale['data']['messages'][0]['content']
    card = fifth['data']['meal_card']; action = {k: card[k] for k in ('round_id', 'recommendation_id')}
    accepted = send(client, h, '就这道', tid, meal_action=action)
    assert '就这道' in accepted['data']['messages'][0]['content']
    assert accepted['data']['meal_accepted'] == action
    assert client.get('/api/meals/v1/history', headers=h).json()['data']['rounds'][0]['accepted'] == card['recommendation_id']
    history = send(client, h, '看看推荐记录', tid)
    assert '清炒白菜（已选）' in history['data']['messages'][0]['content']
    shopping = send(client, h, '看看刚才的买菜清单', tid)
    assert '番茄 2个' in shopping['data']['messages'][0]['content']
    other = send(client, auth('meal-chat-history-other'), '看看推荐记录')
    assert '还没有推荐记录' in other['data']['messages'][0]['content']


def test_no_model_retry_and_privacy_gate(client, auth, monkeypatch):
    h = auth('meal-chat-retry')
    client.put('/api/meals/v1/profile', json={'household_size':2}, headers=h)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **kw: False)
    first = send(client, h, '晚饭吃什么')
    first = send(client, h, '没有', first['thread_id'])
    assert '尚未配置' in first['data']['messages'][0]['content']
    next_ = click(client, h, first['thread_id'], first['data']['meal_pick'], ['再试一次'])
    assert '尚未配置' in next_['data']['messages'][0]['content']
    pii = send(client, h, '我的密码是abc123，今天吃什么', first['thread_id'])
    assert pii['data'].get('privacy')


def test_typed_accept_includes_the_selected_recipe_for_guidance(client, auth, monkeypatch):
    h = auth('meal-typed-accept')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    monkeypatch.setattr(v1, 'get_source', lambda *a: '菜谱做法和食材' * 30)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **kw: kw.get('task') == 'chat')
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **kw: recipe())
    first = send(client, h, '今天吃什么')
    result = click(client, h, first['thread_id'], first['data']['meal_pick'], ['都可以，直接推荐'])
    card = result['data']['meal_card']
    accepted = send(client, h, '就这道', first['thread_id'])
    assert accepted['data']['meal_accepted'] == {key:card[key] for key in ('round_id', 'recommendation_id')}
    for question in ('没看到做法', '做法在哪？', '这道菜怎么做', '没找到具体步骤'):
        reply = send(client, h, question, first['thread_id'])
        method = reply['data']['meal_method']
        assert method['round_id'] == card['round_id'] and method['recommendation_id'] == card['recommendation_id']
        assert method['card']['recipe']['steps'] == card['recipe']['steps']
    other = send(client, auth('meal-typed-accept-other'), '做法在哪？')
    assert '没找到' in other['data']['messages'][0]['content']
    assert 'meal_method' not in other['data']


def test_method_intent_does_not_swallow_new_named_recipe_request():
    from app.meal.chat import _FIND_METHOD
    assert not _FIND_METHOD.search('西红柿炒鸡蛋怎么做')
    assert _FIND_METHOD.search('刚才那道菜的做法在哪')


def test_recent_shopping_uses_latest_recommendation_not_latest_created_round(monkeypatch):
    from app.meal import chat
    monkeypatch.setattr(v1, 'get_v1', lambda uid: {'rounds': [
        {'meal': '午餐', 'recommendations': [{'created_at': '2026-01-02', 'recipe': {'name':'新一轮', 'shopping':['青菜']}}]},
        {'meal': '早餐', 'recommendations': [{'created_at': '2026-01-03', 'recipe': {'name':'后来换的菜', 'shopping':['鸡蛋']}}]},
    ]})
    result = chat._recent('owner', shopping=True)['messages'][0]['content']
    assert '后来换的菜' in result and '鸡蛋' in result


def test_user_cannot_use_other_users_thread(client, auth):
    a, b = auth('meal-chat-owner'), auth('meal-chat-foreign')
    tid = send(client, a, '今天吃什么')['thread_id']
    r = client.post('/api/chat', json={'message': '换一道', 'thread_id':tid}, headers=b)
    assert r.status_code == 404


def test_chat_profile_changes_need_confirmation(client, auth):
    h = auth('meal-chat-settings')
    client.put('/api/meals/v1/profile', json={'household_size': 2, 'dislikes': ['香菜']}, headers=h)
    first = send(client, h, '把口味改为清淡')
    assert '确认' in first['data']['messages'][0]['content']
    assert client.get('/api/meals/v1/profile', headers=h).json()['data']['profile']['taste'] == '不辣'
    result = send(client, h, '确认', first['thread_id'])
    assert '更新' in result['data']['messages'][0]['content']
    profile = client.get('/api/meals/v1/profile', headers=h).json()['data']['profile']
    assert profile['taste'] == '清淡' and profile['dislikes'] == ['香菜']


def test_crisis_takes_precedence_over_meal_routing():
    from app.meal.chat import wants_meal
    assert not wants_meal('safety-test', 'thread', '我不想活了，今天吃什么')
    assert wants_meal('food-test', 'thread', '我想喝点汤')
    assert wants_meal('food-test', 'thread', '西红柿炒鸡蛋怎么做')


def test_domain_mode_redirects_generic_draft_through_safe_chat(client, auth, monkeypatch):
    from app.gateway import llm_gateway
    monkeypatch.setenv('FANFAN_MODE', '1')
    captured = []
    def answer(system, user, **kwargs):
        if kwargs.get('task') == 'risk_classify':
            return 'NO'
        captured.append(system)
        return '我主要帮你安排吃饭和买菜。今天想吃什么？'
    monkeypatch.setattr(llm_gateway, 'chat_text', answer)
    result = send(client, auth('meal-domain-user'), '帮我写一封请假邮件')
    assert result['status'] == 'chat' and not result.get('awaiting_confirm')
    assert captured and '饭饭之交' in captured[-1]


def test_companionship_works_during_meal_selection_without_consuming_choice(client, auth, monkeypatch):
    from app.gateway import llm_gateway
    monkeypatch.setenv('FANFAN_MODE', '1')
    h = auth('meal-companion-during-choice')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    first = send(client, h, '今天吃什么')
    pick = first['data']['meal_pick']
    captured = []
    def answer(system, user, **kwargs):
        if kwargs.get('task') == 'risk_classify':
            return 'NO'
        captured.append(system)
        return '听起来今天有些累，我在，想说说发生了什么吗？'
    monkeypatch.setattr(llm_gateway, 'chat_text', answer)
    reply = send(client, h, '今天有点累，陪我聊聊', first['thread_id'])
    assert reply['status'] == 'chat'
    assert '有些累' in reply['data']['messages'][0]['content']
    assert captured and '不要每句话都提吃饭' in captured[-1]
    following = click(client, h, first['thread_id'], pick, ['简单垫一口'])
    assert following['data']['meal_pick']['multi'] is True


def test_profile_clear_cancels_pending_conversation(client, auth):
    from app.meal.chat import wants_meal
    h = auth('meal-pending-clear')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    first = send(client, h, '今天吃什么')
    tid = first['thread_id']
    assert '想怎么吃' in first['data']['messages'][0]['content']
    assert client.post('/api/meals/v1/clear', json={'confirmed': True}, headers=h).status_code == 200
    assert not wants_meal('meal-pending-clear', tid, '没有')


def click(client, headers, thread, card, selections):
    return send(client, headers, '、'.join(selections), thread,
                meal_pick={'card_id': card['id'], 'choices': selections})


def test_chat_onboarding_selects_dislikes_and_syncs_settings_after_confirmation(client, auth):
    h = auth('meal-choice-profile')
    first = send(client, h, '今天吃什么')
    tid = first['thread_id']
    dislikes = click(client, h, tid, first['data']['meal_pick'], ['2人'])
    pick = dislikes['data']['meal_pick']
    assert pick['multi'] and '香菜' in pick['options'] and '没有忌口' in pick['options']
    forged = click(client, h, tid, pick, ['香菜', '没有忌口'])
    assert '失效' in forged['data']['messages'][0]['content']
    other = click(client, h, tid, pick, ['香菜', '其他忌口（手动填写）'])
    assert '直接告诉米粒' in other['data']['messages'][0]['content']
    confirmation = send(client, h, '芹菜、蘑菇', tid)
    assert '香菜、芹菜、蘑菇' in confirmation['data']['messages'][0]['content']
    assert client.get('/api/meals/v1/profile', headers=h).json()['data']['profile'] is None
    result = click(client, h, tid, confirmation['data']['meal_pick'], ['确认'])
    assert '想怎么吃' in result['data']['messages'][0]['content']
    profile = client.get('/api/meals/v1/profile', headers=h).json()['data']['profile']
    assert profile['household_size'] == 2 and profile['dislikes'] == ['香菜', '芹菜', '蘑菇']
    fresh = send(client, h, '今天吃什么')
    assert '想怎么吃' in fresh['data']['messages'][0]['content']
    assert '几个人' not in fresh['data']['messages'][0]['content']
    assert '香菜' in send(client, h, '我的忌口是什么')['data']['messages'][0]['content']


def test_settings_saved_mid_onboarding_are_used_next_time(client, auth):
    h = auth('meal-settings-overrides-onboarding')
    first = send(client, h, '今天吃什么')
    tid = first['thread_id']
    assert client.put('/api/meals/v1/profile', json={'household_size':3, 'dislikes':['香菜'], 'taste':'清淡'}, headers=h).status_code == 200
    restarted = send(client, h, '今天吃什么', tid)
    assert '想怎么吃' in restarted['data']['messages'][0]['content']
    assert '几个人' not in restarted['data']['messages'][0]['content']


def test_restart_shortcut_replaces_pending_choice_and_preserves_profile(client, auth):
    h = auth('meal-restart-shortcut')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    first = send(client, h, '今天吃什么')
    old_pick, tid = first['data']['meal_pick'], first['thread_id']
    intermediate = click(client, h, tid, old_pick, ['简单垫一口'])
    assert intermediate['data']['meal_pick']['multi']
    restarted = send(client, h, '重新开始推荐', tid)
    assert '这顿想怎么吃' in restarted['data']['messages'][0]['content']
    assert restarted['data']['meal_pick']['id'] != intermediate['data']['meal_pick']['id']
    stale = click(client, h, tid, intermediate['data']['meal_pick'], ['鸡蛋'])
    assert '失效' in stale['data']['messages'][0]['content']
    assert client.get('/api/meals/v1/profile', headers=h).json()['data']['profile']['household_size'] == 2


def test_quick_prompts_start_new_recommendation_and_keep_their_intent(client, auth, monkeypatch):
    from app.meal.chat import _context
    uid = 'meal-quick-prompt-restart'
    h = auth(uid)
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    monkeypatch.setattr(v1, 'recommend', lambda body: {'data': {
        'round_id':'round', 'recommendation_id':'item', 'meal':body.meal, 'recipe':recipe('面条')}})
    first = send(client, h, '今天吃什么')
    tid = first['thread_id']
    for message, expected in [('今天吃啥', '今天吃什么'), ('来点快手菜', '推荐一道快手菜'), ('想吃碗面', '想吃碗面')]:
        result = send(client, h, message, tid)
        if message == '想吃碗面':
            assert result['data']['meal_card']['recipe']['name'] == '面条'
            assert 'meal_pick' not in result['data']
        else:
            assert '想怎么吃' in result['data']['messages'][0]['content']
        assert _context((uid, tid))['request'] == expected
    assert client.get('/api/meals/v1/profile', headers=h).json()['data']['profile']['household_size'] == 2


def test_specific_food_skips_extra_choices_even_during_selection(client, auth, monkeypatch):
    from app.meal.chat import _specific_food
    assert not _specific_food('不想吃面条')
    assert not _specific_food('不想吃点面条')
    h=auth('meal-specific-direct')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    requests=[]
    def recommend(body):
        requests.append(body.request)
        return {'data': {'round_id':'round','recommendation_id':'item','meal':body.meal,'recipe':recipe('番茄鸡蛋面')}}
    monkeypatch.setattr(v1,'recommend',recommend)
    first=send(client,h,'我想吃面条')
    assert 'meal_card' in first['data'] and 'meal_pick' not in first['data']
    assert '面条' in requests[-1]
    other=send(client,h,'今天吃啥',first['thread_id'])
    assert 'meal_pick' in other['data']
    second=send(client,h,'还是想吃碗面条',first['thread_id'])
    assert 'meal_card' in second['data'] and 'meal_pick' not in second['data']
    assert '面条' in requests[-1]


def test_quick_prompt_during_onboarding_keeps_unfinished_settings(client, auth):
    h = auth('meal-quick-prompt-onboarding')
    first = send(client, h, '今天吃啥')
    tid = first['thread_id']
    dislikes = click(client, h, tid, first['data']['meal_pick'], ['2人'])
    prompt = send(client, h, '来点快手菜', tid)
    assert '先完成' in prompt['data']['messages'][0]['content']
    confirmation = click(client, h, tid, dislikes['data']['meal_pick'], ['没有忌口'])
    assert '2 人用餐' in confirmation['data']['messages'][0]['content']
    result = click(client, h, tid, confirmation['data']['meal_pick'], ['确认'])
    assert '想怎么吃' in result['data']['messages'][0]['content']
    from app.meal.chat import _context
    assert _context(('meal-quick-prompt-onboarding', tid))['request'] == '推荐一道快手菜'


def test_device_timezone_sets_meal_and_explicit_request_wins(client, auth, monkeypatch):
    from datetime import datetime, timezone
    h = auth('meal-timezone-test')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    monkeypatch.setattr(v1, 'now', lambda: datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc))
    shanghai = send(client, h, '今天吃什么', client_timezone='Asia/Shanghai')
    assert '晚餐' in shanghai['data']['messages'][0]['content']
    new_york = send(client, h, '今天吃什么', client_timezone='America/New_York')
    assert '早餐' in new_york['data']['messages'][0]['content']
    explicit = send(client, h, '早餐吃什么', client_timezone='Asia/Shanghai')
    assert '早餐' in explicit['data']['messages'][0]['content']
    fallback = send(client, h, '今天吃什么', client_timezone='Invalid/Zone')
    assert '午餐' in fallback['data']['messages'][0]['content']


def test_device_timezone_is_applied_when_pantry_starts_recommendation(client, auth, monkeypatch):
    from datetime import datetime, timezone
    h = auth('meal-timezone-pantry')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    monkeypatch.setattr(v1, 'now', lambda: datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(v1, 'get_source', lambda *a: '菜谱做法' * 40)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **kw: kw.get('task') == 'chat')
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **kw: recipe())
    result = send(client, h, '家里有鸡蛋，吃什么', client_timezone='Asia/Shanghai')
    assert result['data']['meal_card']['meal'] == '晚餐'


def test_quick_choices_preserve_slot_and_do_not_assume_pantry(client, auth, monkeypatch):
    from datetime import datetime
    h = auth('meal-quick-choice')
    client.put('/api/meals/v1/profile', json={'household_size': 2, 'taste': '不辣'}, headers=h)
    monkeypatch.setattr(v1, 'now', lambda: datetime(2026, 11, 6, 18, 0))
    monkeypatch.setattr(v1, 'get_source', lambda *a: '菜谱做法' * 40)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **kw: kw.get('task') == 'chat')
    example = recipe('番茄炒蛋')
    example['shopping'] = ['鸡蛋 2个', '番茄 2个']
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **kw: example)
    first = send(client, h, '早餐吃什么？')
    tid = first['thread_id']; pick = first['data']['meal_pick']
    assert '早餐' in first['data']['messages'][0]['content']
    assert '正经吃一顿' in pick['options'] and '简单垫一口' in pick['options']
    bad = click(client, h, tid, pick, ['恶意选项'])
    assert '失效' in bad['data']['messages'][0]['content']
    second = click(client, h, tid, pick, ['简单垫一口'])
    assert second['data']['meal_pick']['multi'] is True
    assert '不代表家里已有' in second['data']['messages'][0]['content']
    stale = click(client, h, tid, pick, ['正经吃一顿'])
    assert '失效' in stale['data']['messages'][0]['content']
    monkeypatch.setattr(v1, 'now', lambda: datetime(2026, 11, 6, 22, 0))
    third = click(client, h, tid, second['data']['meal_pick'], ['鸡蛋'])
    card = third['data']['meal_card']
    assert card['meal'] == '早餐'
    assert '鸡蛋 2个' in card['recipe']['shopping']
    assert not card['pantry_notice']


def test_one_click_recommend_and_choice_owner_isolation(client, auth, monkeypatch):
    from datetime import datetime
    a, b = auth('meal-quick-a'), auth('meal-quick-b')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=a)
    monkeypatch.setattr(v1, 'now', lambda: datetime(2026, 11, 6, 22, 0))
    monkeypatch.setattr(v1, 'get_source', lambda *a: '菜谱做法' * 40)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **kw: kw.get('task') == 'chat')
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **kw: recipe())
    first = send(client, a, '今天吃什么？')
    assert '次日早餐' in first['data']['messages'][0]['content']
    pick = first['data']['meal_pick']; tid = first['thread_id']
    denied = client.post('/api/chat', json={'message': '都可以，直接推荐', 'thread_id': tid,
                         'meal_pick': {'card_id':pick['id'], 'choices':['都可以，直接推荐']}}, headers=b)
    assert denied.status_code == 404
    result = click(client, a, tid, pick, ['都可以，直接推荐'])
    assert result['data']['meal_card']['meal'] == '次日早餐'


def test_user_can_override_meal_during_choice(client, auth, monkeypatch):
    from datetime import datetime
    h = auth('meal-quick-meal-override')
    client.put('/api/meals/v1/profile', json={'household_size': 2}, headers=h)
    monkeypatch.setattr(v1, 'now', lambda: datetime(2026, 11, 6, 18))
    monkeypatch.setattr(v1, 'get_source', lambda *a: '菜谱做法' * 40)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **kw: kw.get('task') == 'chat')
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **kw: recipe())
    first = send(client, h, '今天吃什么')
    assert '晚餐' in first['data']['messages'][0]['content']
    assert first['data']['meal_pick']['options'] == ['正经吃一顿', '简单垫一口', '都可以，直接推荐']
    second = send(client, h, '改为早餐', first['thread_id'])
    assert '早餐' in second['data']['messages'][0]['content']
    result = click(client, h, first['thread_id'], second['data']['meal_pick'], ['都可以，直接推荐'])
    assert result['data']['meal_card']['meal'] == '早餐'


def test_known_dislike_is_not_suggested_as_a_button(client, auth):
    h = auth('meal-quick-no-egg')
    client.put('/api/meals/v1/profile', json={'household_size': 2, 'dislikes': ['鸡蛋']}, headers=h)
    first = send(client, h, '今天吃什么')
    next_ = click(client, h, first['thread_id'], first['data']['meal_pick'], ['正经吃一顿'])
    assert '鸡蛋' not in next_['data']['meal_pick']['options']
    assert '都可以，直接推荐' in next_['data']['meal_pick']['options']


def test_dislike_with_no_other_dislikes_is_not_lost():
    from app.meal.chat import _dislikes
    assert _dislikes('不吃香菜，没有其他忌口') == ['香菜']
    assert _dislikes('没有忌口') == []
    assert _dislikes('不吃花生、鸡蛋') == ['花生', '鸡蛋']


def test_busy_retries_automatically_at_most_once_and_recovers(client, auth, monkeypatch):
    import threading
    h = auth('meal-busy-test')
    client.put('/api/meals/v1/profile', json={'household_size':2}, headers=h)
    slots = threading.BoundedSemaphore(1)
    assert slots.acquire(blocking=False)
    monkeypatch.setattr(v1, '_recipe_slots', slots)
    first = send(client, h, '家里有鸡蛋，晚饭吃什么')
    assert '人有点多' in first['data']['messages'][0]['content']
    assert first['data']['meal_pick']['retry_after_seconds'] == 3
    second = click(client, h, first['thread_id'], first['data']['meal_pick'], ['再试一次'])
    assert second['data']['meal_pick']['retry_after_seconds'] == 0
    slots.release()
    monkeypatch.setattr(v1, 'get_source', lambda *a: '菜谱做法' * 40)
    monkeypatch.setattr(v1.llm_gateway, 'has_llm', lambda *a, **kw: kw.get('task') == 'chat')
    monkeypatch.setattr(v1.llm_gateway, 'chat_json', lambda *a, **kw: recipe())
    result = click(client, h, first['thread_id'], second['data']['meal_pick'], ['再试一次'])
    assert result['data']['meal_card']['recipe']['name'] == '番茄炒蛋'
