"""Conversation adapter for the existing meal service.

Pending conversational context is process-local and expires; pantry text is never
written to long-term household preferences or the recipe ledger.
"""
from __future__ import annotations
import re
import threading
import time
import uuid
from fastapi import HTTPException
from app.meal import v1

_TTL = 30 * 60
_lock = threading.RLock()
_contexts = {}
_TRIGGER = re.compile(r'吃什么|吃啥|吃点什么|吃点啥|做什么(饭|菜)|做啥(饭|菜)|做点什么(饭|菜)?|有.{1,40}(能做什么|做什么好|做啥好)|做饭推荐|推荐.{0,8}(菜|餐|饭)|(?:想吃|想做|想喝|吃点|做点|来点).{0,15}(?:饭|面|汤|菜|蛋|肉|粥|饺子)|(?:菜|蛋|肉|鱼|汤|面|豆腐|蔬菜).{0,8}(?:怎么做|怎么炒|怎么煮)|(?:做|想|准备|推荐|安排).{0,12}(?:早餐|早饭|午餐|午饭|晚餐|晚饭|家常菜)|(?:菜谱|食谱|家常菜).{0,8}(推荐|做|来|给|想)|(?:推荐|给|来|想).{0,8}(菜谱|食谱|家常菜)|买菜清单|今晚.{0,8}(吃|做)|午饭.{0,8}(吃|做)|晚饭.{0,8}(吃|做)')
_SPECIFIC_FOOD = re.compile(r'(?<!不)(?<!没)(?:想吃|想做|想来|要吃|要做|吃点|做点|来点|推荐|给我做|给我来|想喝|喝点).{0,16}(?:面条|面|米粉|米线|粉丝|饺子|馄饨|包子|粥|炒饭|盖饭|寿司|豆腐|鸡蛋|牛肉|猪肉|鸡肉|排骨|鱼|虾|土豆|番茄|西红柿|茄子|白菜|青菜|汤)')


def _specific_food(text):
    return any(not re.search(r'(?:不想|不要|不能|不|别|没)$', text[max(0, match.start()-3):match.start()])
               for match in _SPECIFIC_FOOD.finditer(text))
_SETTINGS = re.compile(r'(修改|更改|设置|调整).{0,8}(饮食|忌口|用餐人数|口味|人数)|(口味).{0,4}(改成|改为|设置为|设为)')
_WRITING = re.compile(r'(写|润色|翻译|改写|起草).{0,12}(文案|文章|消息|邮件|故事|广告|诗)')
_NUMBERS = {'一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
_CHANGE = {'换一道', '换一个', '换个菜', '换菜', '再换一道'}
_ACCEPT = {'就这道', '就这个', '就这道菜', '选这道'}
_CANCEL = {'取消', '算了', '先不做了', '不需要了'}
_RESTART = '重新开始推荐'
_QUICK_STARTS = {'今天吃啥': '今天吃什么', '来点快手菜': '推荐一道快手菜', '想吃碗面': '想吃碗面'}
_HISTORY = re.compile(r'最近(?:推荐|的菜|吃什么)|(?:看看|查看|回顾|我的|之前的|上次的|上次|刚才的)(?:推荐记录|推荐菜谱|菜谱记录|菜谱|推荐的菜)|推荐历史')
_PROFILE_READ = re.compile(r'(?:我的|我有什么|我有啥|我有哪些|查看|看看|记得).{0,8}(?:忌口|口味|用餐人数|几个人吃饭)|我(?:忌口|口味)(?:是什么|什么|有哪些|啥)')
_SHOPPING = re.compile(r'(?:看看|查看|我的|之前的|上次的|刚才的|再看|显示).{0,8}(?:买菜清单|购物清单|购买清单)|(?:刚才|之前|上次).{0,8}(?:要买什么|买什么菜)')
_FIND_METHOD = re.compile(r'(?:没看到|看不到|没看见|找不到|没找到|没有看到|没显示|不见了).{0,12}(?:做法|步骤|怎么做)|(?:做法|步骤).{0,12}(?:没看到|看不到|没看见|找不到|没找到|没有看到|没显示|不见了|在哪里|在哪|在哪儿|怎么(?:看|打开|展开)|呢)|(?:这道菜|这道|这盘|这个菜|这份菜谱|上次的菜|刚才的菜).{0,8}(?:怎么做|怎么煮|怎么炒|做法|步骤)|(?:查看|看看|再看|打开|展开|显示).{0,6}(?:做法|步骤)')
_STYLES = ('正经吃一顿', '简单垫一口', '都可以，直接推荐')
_FOODS = ('鸡蛋', '青菜', '豆腐', '鸡肉', '面条', '米饭')
_SKIP = '都可以，直接推荐'
_NO_DISLIKES = '没有忌口'
_OTHER_DISLIKES = '其他忌口（手动填写）'
_DISLIKE_OPTIONS = ('香菜', '葱', '蒜', '辣椒', '花生', '海鲜', _OTHER_DISLIKES, _NO_DISLIKES)
_COMPANION = re.compile(r'陪我聊|陪陪我|聊聊天|聊会儿|聊会天|想找人说话|说说话|心情.{0,8}(不好|低落|糟|难受)|(?:上班|工作).{0,8}(好累|很累|太累|压力大)')


def _context(key):
    with _lock:
        now = time.monotonic()
        for k, value in list(_contexts.items()):
            if now - value['at'] > _TTL:
                del _contexts[k]
        return _contexts.get(key)


def _set(key, **values):
    with _lock:
        _contexts[key] = {**values, 'at': time.monotonic()}
        # A bounded process-local cache, never user identity supplied by the model.
        if len(_contexts) > 1000:
            _contexts.pop(min(_contexts, key=lambda k: _contexts[k]['at']), None)


def _clear(key):
    with _lock:
        _contexts.pop(key, None)


def clear_user_contexts(uid):
    with _lock:
        for key in [k for k in _contexts if k[0] == uid]:
            del _contexts[key]


def wants_meal(uid, tid, message):
    from app.agent.crisis_rules import has_crisis_signal
    from app.meal.history import RECALL
    if has_crisis_signal(message):
        return False
    if RECALL.search(message):
        return True
    ctx = _context((uid, tid))
    text = message.strip().rstrip('。！!')
    if text == _RESTART or text in _QUICK_STARTS:
        return True
    if _HISTORY.search(text) or _SHOPPING.search(text) or _PROFILE_READ.search(text) or _FIND_METHOD.search(text):
        return True
    if ctx and re.search(r'难受|绝望|崩溃|抑郁|不想活|心情.{0,4}(差|糟|低落)', text):
        return False
    if ctx and _COMPANION.search(text) and not _TRIGGER.search(text):
        return False
    if ctx and (text in _CANCEL or text in _CHANGE or text in _ACCEPT or (ctx['phase'] == 'retry' and text in ('再试一次', '重试')) or ctx['phase'] in ('people', 'dislikes', 'dislikes_text', 'confirm', 'taste_confirm', 'pantry', 'meal_style', 'ingredient_choice')):
        return not bool(_WRITING.search(text))
    return bool(_TRIGGER.search(text) or _specific_food(text) or _SETTINGS.search(text)) and not bool(_WRITING.search(text))


def is_current_card(uid, tid, action):
    ctx = _context((uid, tid))
    return bool(ctx and ctx.get('phase') == 'choice' and
                action.get('round_id') == ctx.get('round_id') and
                action.get('recommendation_id') == ctx.get('recommendation_id'))


def consume_pick(uid, tid, pick, message):
    """Bind a one-use, server-authored selection to its owner and chat thread."""
    if not isinstance(pick, dict) or set(pick) != {'card_id', 'choices'}:
        return False
    selected = pick.get('choices')
    with _lock:
        ctx = _context((uid, tid))
        if not ctx or ctx.get('pick_used') or ctx.get('pick_id') != pick.get('card_id'):
            return False
        allowed = ctx.get('pick_options', [])
        if (not isinstance(selected, list) or not 1 <= len(selected) <= 4 or
                any(not isinstance(x, str) or x not in allowed for x in selected) or
                len(set(selected)) != len(selected) or
                (ctx.get('pick_skip') in selected and len(selected) != 1) or
                (not ctx.get('pick_multi') and len(selected) != 1) or
                message != '、'.join(selected)):
            return False
        ctx['pick_used'] = True
        return True


def _reply(text, card=None, pick=None):
    out = {'messages': [{'role': 'assistant', 'content': text}]}
    if card is not None:
        out['meal_card'] = card
    if pick is not None:
        out['meal_pick'] = pick
    return out


def _question(key, phase, text, options, *, multi=False, auto_retry=0, skip_label=None, title='', hint='', **state):
    card_id = uuid.uuid4().hex
    skip = skip_label if skip_label is not None else (_SKIP if _SKIP in options else '')
    _set(key, phase=phase, pick_id=card_id, pick_options=list(options), pick_multi=multi, pick_skip=skip, **state)
    return _reply(text, pick={'id': card_id, 'options': list(options), 'multi': multi,
                              'skip': skip, 'title': title, 'hint': hint, 'retry_after_seconds': auto_retry})


def _ask_dislikes(key, *, request, people, purpose='meal', taste='不辣'):
    return _question(key, 'dislikes', '小碗数记下啦！有什么忌口吗？可以选常见食材，也可以自己补充。',
                     _DISLIKE_OPTIONS, multi=True, skip_label=_NO_DISLIKES, title='有什么食材要避开？', hint='最多选 4 项；没有忌口可直接选择',
                     request=request, people=people, purpose=purpose, taste=taste)


def _confirm_dislikes(key, ctx, dislikes):
    return _question(key, 'confirm', f"米粒的小本本写好啦：{ctx['people']} 人用餐；忌口：{'、'.join(dislikes) if dislikes else '无'}；口味：{ctx.get('taste', '不辣')}。确认保存吗？",
                     ('确认', '取消'), request=ctx['request'], people=ctx['people'], dislikes=dislikes,
                     purpose=ctx.get('purpose', 'meal'), taste=ctx.get('taste', '不辣'))


def _number(text):
    found = re.search(r'(\d{1,2}|[一二两三四五六七八九十])\s*(?:个)?(?:人|口)', text)
    token = found.group(1) if found else (text.strip() if re.fullmatch(r'\s*(\d{1,2}|[一二两三四五六七八九十])\s*', text) else '')
    if not token:
        return None
    result = _NUMBERS.get(token) if token in _NUMBERS else int(token)
    return result if 1 <= result <= 30 else None


def _dislikes(text):
    text = text.strip()
    if re.fullmatch(r'(?:没有忌口|没忌口|不忌口|都可以|没有|无|随便)[。！!\s]*', text):
        return []
    match = re.search(r'(?:不能吃|不喜欢吃|不吃|忌口)\s*[:：是]?\s*(.+)', text)
    value = match.group(1) if match else text
    value = re.split(r'[，,、；;]\s*(?:没有|没|无)(?:其他|别的|其它)', value, maxsplit=1)[0]
    value = re.split(r'[。！？!\n]', value)[0].strip(' ，,、')
    return [s.strip() for s in re.split(r'[,，、和]', value) if s.strip()][:30]


def _generate(uid, tid, request, round_id=None, meal=None, retry_used=False):
    key = uid, tid
    request = request[:1000]
    try:
        payload = v1.recommend(v1.Recommend(request=request, round_id=round_id, meal=meal))['data']
    except HTTPException as exc:
        message = exc.detail if isinstance(exc.detail, str) else '这次没能生成菜谱，请稍后再试。'
        auto_retry = 3 if exc.status_code == 429 and not retry_used else 0
        hint = '我会等几秒自动再试一次；你也可以取消。' if auto_retry else '可以点“再试一次”，也可以先取消。'
        return _question(key, 'retry', message + hint, ('再试一次', '取消'), auto_retry=auto_retry,
                         request=request, round_id=round_id, meal=meal, retry_used=retry_used or bool(auto_retry))
    if payload.get('finished'):
        _clear(key)
        return _reply(payload['message'])
    _set(key, phase='choice', request=request, round_id=payload['round_id'], recommendation_id=payload['recommendation_id'], meal=payload['meal'])
    return _reply('米粒端上一道，看看合不合你的胃口？', payload)


def _begin(uid, tid, request, client_timezone=None):
    meal = v1.infer_slot(request) or v1.meal_slot(v1.local_now(client_timezone))
    if _specific_food(request) or re.search(r'冰箱|家里(?:有|还|剩|只有)|(?:有|剩下|现成).{1,20}(鸡蛋|蔬菜|肉|米饭|豆腐|食材|西红柿|番茄|菜)|没有食材|什么都没有|(?:菜|蛋|肉|鱼|汤|面|豆腐|蔬菜).{0,8}(?:怎么做|怎么炒|怎么煮)', request):
        return _generate(uid, tid, request, meal=meal)
    return _question((uid, tid), 'meal_style', f'米粒先按现在的时间安排{meal}，人数和忌口也记着呢。这顿想怎么吃？', _STYLES, request=request, meal=meal)


def _append_request(request, detail):
    detail = str(detail)[:400]
    return str(request)[:max(0, 999 - len(detail))] + '\n' + detail


def _recent(uid, shopping=False):
    rounds = v1.get_v1(uid).get('rounds', [])
    recommendations = sorted(
        ((round_, item) for round_ in rounds for item in round_.get('recommendations', [])),
        key=lambda pair: pair[1].get('created_at', ''), reverse=True,
    )
    if not recommendations:
        return _reply('还没有推荐记录。你可以问我“今天吃什么？”。')
    if shopping:
        round_, item = recommendations[0]
        recipe = item.get('recipe') or {}
        lines = recipe.get('shopping') or []
        body = '\n'.join('· ' + str(line) for line in lines) if lines else '暂无需要购买的食材，请自行核对。'
        return _reply(f"上次推荐的{recipe.get('name', '菜谱')}，买菜清单是：\n{body}\n\n{v1.NOTICE}")
    lines = []
    for round_, item in recommendations[:5]:
        name = (item.get('recipe') or {}).get('name') or '菜谱'
        selected = '（已选）' if round_.get('accepted') == item.get('id') else ''
        lines.append(f"· {round_.get('meal', '用餐')}：{name}{selected}")
    return _reply('最近推荐过这些：\n' + '\n'.join(lines) + '\n\n想安排下一顿，直接告诉我就好。')


def _find_recent_method(uid):
    rounds = v1.get_v1(uid).get('rounds', [])
    recommendations = sorted(
        ((round_, item) for round_ in rounds for item in round_.get('recommendations', [])),
        key=lambda pair: pair[1].get('created_at', ''), reverse=True,
    )
    if not recommendations:
        return _reply('米粒还没找到最近的菜谱。问我“今天吃什么”，我们先挑一道吧。')
    round_, item = recommendations[0]
    recipe = item.get('recipe') or {}
    card = {'round_id': round_['id'], 'recommendation_id': item['id'], 'meal': round_.get('meal', ''),
            'recipe': recipe, 'ingredient_notice': '配料请自己核对', 'notice': v1.NOTICE,
            'allergen_notice': '有食材没认出来，过敏原可能没标全' if recipe.get('unknown_ingredients') else ''}
    out = _reply(f"找到啦！米粒带你去看{recipe.get('name', '这道菜')}的食材和做法。")
    out['meal_method'] = {'round_id': round_['id'], 'recommendation_id': item['id'], 'card': card,
                          'selected': round_.get('accepted') == item['id']}
    return out


def respond(uid, tid, message, client_timezone=None):
    key = uid, tid
    ctx = _context(key)
    text = message.strip().rstrip('。！!')
    from app.meal.history import RECALL, recall
    if RECALL.search(text):
        return _reply(recall(uid, text, client_timezone))
    if (text in _QUICK_STARTS and ctx and ctx.get('purpose', 'meal') == 'meal' and
            ctx['phase'] in ('people', 'dislikes', 'dislikes_text', 'confirm')):
        with _lock:
            if _contexts.get(key) is ctx:
                ctx['request'] = _QUICK_STARTS[text]
                ctx['at'] = time.monotonic()
        return _reply('好呀，米粒记下这顿想吃的啦！先完成上面的人数和忌口选择，再帮你推荐。')
    if text == _RESTART or text in _QUICK_STARTS:
        _clear(key)
        ctx = None
        text = _QUICK_STARTS.get(text, '今天吃什么')
    if _FIND_METHOD.search(text):
        return _find_recent_method(uid)
    if _SHOPPING.search(text):
        return _recent(uid, shopping=True)
    if _HISTORY.search(text):
        return _recent(uid)
    if _PROFILE_READ.search(text) and not _SETTINGS.search(text):
        profile = v1.get_v1(uid).get('profile')
        if not profile:
            return _reply('米粒的小本本还空着呢。你可以在饮食设置里填写，或者问我“今天吃什么”，我陪你一步步设置。')
        dislikes = '、'.join(profile.get('dislikes') or []) or '没有填写'
        return _reply(f"米粒记着呢：通常 {profile['household_size']} 人吃饭；忌口：{dislikes}；口味：{profile.get('taste', '不辣')}。想改的话，在饮食设置里就可以调整。")
    if ctx and text in _CANCEL:
        _clear(key)
        return _reply('好，先不安排这顿饭。')
    if ctx and ctx['phase'] == 'taste_confirm':
        if text not in ('确认', '确定', '好的', '好', '可以'):
            return _reply('请回复“确认”保存口味，或回复“取消”。')
        latest = v1.get_v1(uid).get('profile')
        if latest != ctx['previous']:
            _clear(key)
            return _reply('饮食偏好已经发生变化，请重新设置口味。')
        v1.profile_put(v1.Preferences(**{**latest, 'taste': ctx['taste']}))
        _clear(key)
        return _reply('口味已经更新。')
    if ctx and ctx['phase'] == 'pantry':
        pantry = '没有可用的食材' if text in ('没有', '没有了', '无', '不知道', '没有食材') else text
        meal = v1.infer_slot(ctx['request']) or v1.meal_slot(v1.local_now(client_timezone))
        return _generate(uid, tid, _append_request(ctx['request'], '家里现有食材：' + pantry), meal=meal)
    if ctx and ctx['phase'] == 'meal_style':
        if _specific_food(text):
            return _generate(uid, tid, _append_request(ctx['request'], text), meal=v1.infer_slot(text) or ctx['meal'])
        explicit_meal = v1.infer_slot(text)
        meal = explicit_meal or ctx['meal']
        if explicit_meal and re.fullmatch(r'(?:我想吃|我想|我要|改为|改成|换成|就吃|吃)?(?:明天早饭|明天早餐|早餐|早饭|午餐|午饭|晚餐|晚饭|今晚)', text):
            return _question(key, 'meal_style', f'好嘞，换成{meal}！这顿想怎么吃？', _STYLES, request=ctx['request'], meal=meal)
        if text in (_SKIP, '直接推荐', '都可以', '随便', '没有', '没有了'):
            return _generate(uid, tid, _append_request(ctx['request'], '本餐无需指定食材；用户未说明库存，不能假定家里已有。'), meal=meal)
        style = text[:120]
        dislikes = (v1.get_v1(uid).get('profile') or {}).get('dislikes', [])
        options = tuple(food for food in _FOODS if not any(
            str(item).strip() and (str(item).strip() in food or food in str(item).strip()) for item in dislikes))
        return _question(key, 'ingredient_choice', '给米粒一点灵感：想吃什么食材？最多选四种，也可以直接让我推荐。选的是偏好，不代表家里已有。',
                         (*options, _SKIP), multi=True, request=ctx['request'], meal=meal, style=style)
    if ctx and ctx['phase'] == 'ingredient_choice':
        if _specific_food(text):
            return _generate(uid, tid, _append_request(ctx['request'], text), meal=v1.infer_slot(text) or ctx['meal'])
        if text in (_SKIP, '直接推荐', '都可以', '随便', '没有'):
            preference = '无需指定食材'
        else:
            preference = '偏好食材：' + text[:300]
        detail = f"用餐方式：{ctx['style']}；{preference}。用户未说明库存，不能假定家里已有。"
        return _generate(uid, tid, _append_request(ctx['request'], detail), meal=v1.infer_slot(text) or ctx['meal'])
    if ctx and ctx['phase'] == 'people':
        number = _number(text)
        if number is None:
            return _reply('米粒先数数小碗：平时几个人吃饭？比如“两个人”。')
        return _ask_dislikes(key, request=ctx['request'], people=number, purpose=ctx.get('purpose', 'meal'), taste=ctx.get('taste', '不辣'))
    if ctx and ctx['phase'] == 'dislikes':
        chosen = text.split('、')
        if _OTHER_DISLIKES in chosen:
            preset = [item for item in chosen if item != _OTHER_DISLIKES]
            _set(key, phase='dislikes_text', request=ctx['request'], people=ctx['people'],
                 purpose=ctx.get('purpose', 'meal'), taste=ctx.get('taste', '不辣'), preset=preset)
            return _reply('还有什么要避开的食材？直接告诉米粒，多个可以用逗号分开。')
        dislikes = _dislikes(text)
        if any(len(x) > 100 for x in dislikes):
            return _reply('忌口有点长，请用食材名称简短告诉我。')
        return _confirm_dislikes(key, ctx, dislikes)
    if ctx and ctx['phase'] == 'dislikes_text':
        extra = [] if text in ('没有', '没有了', '无', '都没有') else _dislikes(text)
        dislikes = list(dict.fromkeys([*ctx.get('preset', []), *extra]))[:30]
        if any(len(x) > 100 for x in dislikes):
            return _reply('忌口有点长，请用食材名称简短告诉我。')
        return _confirm_dislikes(key, ctx, dislikes)
    if ctx and ctx['phase'] == 'confirm':
        if text not in ('确认', '确定', '好的', '好', '可以'):
            return _reply('请回复“确认”保存饮食偏好，或回复“取消”重新开始。')
        v1.profile_put(v1.Preferences(household_size=ctx['people'], dislikes=ctx['dislikes'], taste=ctx.get('taste', '不辣')))
        if ctx.get('purpose') == 'settings':
            _clear(key)
            return _reply('米粒的小本本更新好啦！想吃什么时，随时来问我。')
        return _begin(uid, tid, ctx['request'], client_timezone)
    if ctx and ctx['phase'] in ('choice', 'retry'):
        if text in _ACCEPT and ctx['phase'] == 'choice':
            try:
                v1.accept(v1.Decision(round_id=ctx['round_id'], recommendation_id=ctx['recommendation_id'], client_timezone=client_timezone))
            except HTTPException as exc:
                return _reply(str(exc.detail))
            chosen = {'round_id': ctx['round_id'], 'recommendation_id': ctx['recommendation_id']}
            _clear(key)
            reply = _reply('好嘞，就这道！米粒带你去看食材和做法，买菜清单也在菜谱卡里。')
            reply['meal_accepted'] = chosen
            return reply
        if text in _CHANGE and ctx['phase'] == 'choice':
            return _generate(uid, tid, ctx['request'], ctx['round_id'], meal=ctx.get('meal'))
        if text in ('再试一次', '重试') and ctx['phase'] == 'retry':
            return _generate(uid, tid, ctx['request'], ctx.get('round_id'), meal=ctx.get('meal'), retry_used=ctx.get('retry_used', False))
    if _SETTINGS.search(text):
        profile = v1.get_v1(uid).get('profile') or {}
        taste_match = re.search(r'口味\s*(?:改成|改为|设置为|设为|为|是)\s*([^，。！？!]{1,100})', text)
        if taste_match and profile:
            taste = taste_match.group(1).strip()
            _set(key, phase='taste_confirm', previous=profile, taste=taste)
            return _reply(f'要把口味改为“{taste}”吗？回复“确认”保存，或回复“取消”。')
        _set(key, phase='people', request='', purpose='settings', taste=profile.get('taste', '不辣'))
        return _reply('可以。现在通常几个人吃饭？接下来我会再问忌口，确认后才保存。')
    if _TRIGGER.search(text) or _specific_food(text):
        profile = v1.get_v1(uid).get('profile')
        if not profile:
            number = _number(text)
            if number:
                return _ask_dislikes(key, request=text, people=number)
            return _question(key, 'people', '交给米粒！先帮我数数小碗：平时几个人吃饭？', ('1人', '2人', '3人', '4人'), request=text)
        return _begin(uid, tid, text, client_timezone)
    return None
