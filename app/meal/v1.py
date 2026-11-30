"""Single-dish recipe recommendations built on the existing crawl and model gateways."""
from datetime import datetime, timezone, timedelta
import json
import re
import uuid
import threading
import logging
import os
import random
import hashlib
from urllib.parse import quote
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, StrictBool
from typing import Annotated

from app.data_access import current_user, NotFound
from app.data_access import meal as store
from app.crawl import crawl_router
from app.gateway import llm_gateway
from app.agent.harness.guardrails import guard_text
from app.agent.harness.leak import register_system_prompt
from app.privacy import redact_sensitive
from app.tools.prompt_data import data_block, UNTRUSTED_DATA_RULE

router = APIRouter(prefix='/api/meals/v1', tags=['meal-v1'])
_stop = threading.Event()
_worker = None


def _concurrency_limit():
    try:
        return min(100, max(1, int(os.getenv('MEAL_MAX_CONCURRENT', '8'))))
    except ValueError:
        return 8


_recipe_slots = threading.BoundedSemaphore(_concurrency_limit())
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
ALLERGENS = ('牛奶', '鸡蛋', '鱼', '虾蟹', '花生', '大豆', '坚果', '小麦')
NOTICE = '标注仅供参考，吃前请自己确认，拿不准问医生'
PROMPT = '''你是米粒，是「饭饭之交」里的吃饭搭子。依据给定的公开菜谱参考资料，给家庭推荐一道菜。只用资料中有依据的食材和做法，不要照抄原文。用户已经说出想吃的菜或主食时，优先推荐符合其意愿的菜，别改成不相关的饭菜。用户人数用于估算食材数量，考虑口味和忌口，尽量避开已推荐菜名。用户选“简单垫一口”时优先选省时省力、能充饥的一道；选“正经吃一顿”时选择适合作为一餐的一道。用户选择的偏好食材只表示想吃，不代表家里已有；除非用户明确说已有，必须放入买菜清单。默认优先推荐常见、普通家庭容易做的家常菜，食材常见、工序简单、尽量少用特殊厨具和复杂调味；不要为了花样叠加不必要的食材或步骤。用户明确要求特殊菜品、风味、复杂做法或其他具体偏好时，优先遵循其要求，不强行改成普通家常菜。遵守用户明确提出的时间、已有食材和是否购买的限制，不假设用户有未提及的主食或关键食材；资料不足时不要编造。只给一道菜，3到5条简明步骤。给出包含准备和烹饪的预计总分钟数，仅在资料足以合理估计时填写，无法合理判断时填null，不要为了满足用户时间而低估。清单只列仍需购买的食材和大概数量，不分组。食材和调料优先使用容易目测的家常约量，例如1个、半根、1小把、1碗、半勺或1勺；勺以普通家用汤勺为准，明确写约量。做法需要精确比例时保留必要的克数或毫升数，不要牺牲准确性或凭空换算。按牛奶、鸡蛋、鱼、虾蟹、花生、大豆、坚果、小麦八项逐条判断，只将有明确依据含有的标为true，其余标false；不确定的食材列在unknown_ingredients，不对个人能否食用作判断，不提供食疗或药物建议。返回JSON：{"name":"菜名","estimated_minutes":null,"ingredients":["食材及大致数量"],"steps":["步骤"],"shopping":["食材 大致数量"],"allergens":{"牛奶":false,"鸡蛋":false,"鱼":false,"虾蟹":false,"花生":false,"大豆":false,"坚果":false,"小麦":false},"unknown_ingredients":[],"dietary_notice":""}。''' + '\n' + UNTRUSTED_DATA_RULE
register_system_prompt('meal.v1', PROMPT)


class BaseInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    user_id: str = ''


class Preferences(BaseInput):
    household_size: int = Field(ge=1, le=30)
    dislikes: list[Text] = Field(default_factory=list, max_length=30)
    taste: Text = '不辣'


class Recommend(BaseInput):
    request: str = Field(default='', max_length=1000)
    available: list[Text] = Field(default_factory=list, max_length=40)
    meal: Literal['早餐', '午餐', '晚餐', '次日早餐'] | None = None
    round_id: str | None = Field(default=None, max_length=32)
    client_timezone: str | None = Field(default=None, max_length=64)


class Recipe(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Text
    estimated_minutes: int | None = Field(default=None, ge=1, le=480)
    ingredients: list[Text] = Field(min_length=1, max_length=30)
    steps: list[Text] = Field(min_length=3, max_length=5)
    shopping: list[Text] = Field(max_length=30)
    allergens: dict[str, StrictBool]
    unknown_ingredients: list[Text] = Field(default_factory=list, max_length=30)
    dietary_notice: str = Field(default='', max_length=200)


class Decision(BaseInput):
    round_id: str = Field(min_length=1, max_length=32)
    recommendation_id: str = Field(min_length=1, max_length=32)
    client_timezone: str | None = Field(default=None, max_length=64)


class ClearData(BaseInput):
    confirmed: StrictBool = False


class ChatImport(BaseInput):
    epoch: str = Field(default='', max_length=64)
    entries: list[dict] = Field(default_factory=list, max_length=160)


def now():
    return datetime.now().astimezone()


def local_now(client_timezone=None):
    """Use the device time zone with the server clock; do not request location."""
    current = now()
    if not client_timezone:
        return current
    try:
        return current.astimezone(ZoneInfo(client_timezone))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return current


def meal_slot(at, explicit=None):
    if explicit:
        return explicit
    hour = at.hour
    if 5 <= hour < 10:
        return '早餐'
    if 10 <= hour < 15:
        return '午餐'
    if 15 <= hour < 21:
        return '晚餐'
    return '次日早餐'


def infer_slot(text):
    if re.search(r'明(天|早|日).{0,3}(早餐|早饭|早上|早晨)', text):
        return '次日早餐'
    for word, slot in (('早餐', '早餐'), ('早饭', '早餐'), ('午餐', '午餐'), ('午饭', '午餐'), ('中午', '午餐'), ('晚餐', '晚餐'), ('晚饭', '晚餐'), ('今晚', '晚餐')):
        if word in text:
            return slot
    return None


def validate_private(data):
    if redact_sensitive(json.dumps(data, ensure_ascii=False))[1]:
        raise HTTPException(422, '请不要填写密码、联系方式或身份证号。')


def ok(data):
    return {'status': 'meals', 'data': data}


def prune(state):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    # This namespace contains only timestamped V1 records; preserve unrelated legacy data.
    v1 = state.setdefault('v1', {})
    from app.meal.history import archive_records
    archive_records(v1)
    v1['rounds'] = [r for r in v1.get('rounds', []) if r.get('created_at', '') >= cutoff]
    v1['chat'] = [r for r in v1.get('chat', []) if r.get('at', '') >= cutoff]
    v1['chat_requests'] = [r for r in v1.get('chat_requests', []) if r.get('at', '') >= cutoff]
    return v1


def start_retention():
    """Remove expired V1 records even when their owners do not revisit."""
    global _worker
    if _worker and _worker.is_alive():
        return
    _stop.clear()
    def run():
        from app.data_access import system_scope
        while not _stop.is_set():
            try:
                with system_scope():
                    store.prune_all(prune)
            except Exception:
                logging.getLogger(__name__).exception('Meal retention cleanup failed')
            try:
                from app.turn_results import prune_expired
                with system_scope():
                    prune_expired()
            except Exception:
                logging.getLogger(__name__).exception('Turn response retention cleanup failed')
            if _stop.wait(12 * 60 * 60):
                break
    _worker = threading.Thread(target=run, name='meal-retention', daemon=True)
    _worker.start()


def stop_retention():
    _stop.set()
    if _worker and _worker.is_alive():
        _worker.join(timeout=2)


def get_v1(uid):
    # Persist pruning, so deleted V1 histories do not survive subsequent reads.
    return store.update(uid, lambda state: dict(prune(state)))


def chat_epoch(uid):
    return store.read(uid).get('_fanfan_chat_epoch', '')


def track_chat_request(uid, epoch, request_id):
    def add(state):
        if state.get('_fanfan_chat_epoch', '') != epoch:
            return False
        if request_id:
            prune(state).setdefault('chat_requests', []).append(
                {'id': request_id, 'at': datetime.now(timezone.utc).isoformat()})
        return True
    return store.update(uid, add)


def record_chat(uid, epoch, message, response, client_timezone=None):
    """Save a redacted, display-only copy; in-flight turns cannot undo a clear."""
    from app.main import _privacy_gate
    safe_text, hits = _privacy_gate(message)
    if hits:
        safe_text = '[敏感信息已隐藏]'
    def safe(value):
        if isinstance(value, str):
            return redact_sensitive(value)[0]
        if isinstance(value, list):
            return [safe(item) for item in value]
        if isinstance(value, dict):
            return {key: safe(item) for key, item in value.items()}
        return value
    at = datetime.now(timezone.utc).isoformat()
    entries = []
    def add(kind, data):
        entries.append({'id': 'server-' + uuid.uuid4().hex, 'type': kind, 'at': at, 'timezone': client_timezone or '', 'thread_id': response.thread_id or '', 'data': safe(data)})
    if message:
        add('user', {'text': safe_text[:4000]})
    for item in response.data.get('messages', []):
        if item.get('role') == 'assistant' and item.get('content'):
            add('assistant', {'text': str(item['content'])[:10000]})
    card = response.data.get('meal_card')
    if isinstance(card, dict):
        add('meal', {'card': card, 'result': '历史菜谱，可重新发起推荐。'})
    def save(state):
        if state.get('_fanfan_chat_epoch', '') != epoch:
            return
        prune(state).setdefault('chat', []).extend(entries)
    store.update(uid, save)


@router.get('/chat-history')
def chat_history():
    uid = current_user()
    def read(state):
        data = prune(state)
        chosen = {r.get('accepted') for r in data.get('rounds', []) if r.get('accepted')}
        chosen.update(f['recommendation_id'] for f in data.get('favorites', []))
        entries = []
        for item in data.get('chat', []):
            card = (item.get('data') or {}).get('card') or {}
            if item.get('type') == 'meal' and card.get('recommendation_id') in chosen:
                item = {**item, 'data': {**item['data'], 'result': '已选择'}}
            entries.append(item)
        return {'epoch': state.get('_fanfan_chat_epoch', ''), 'entries': entries, 'meal_archive': data.get('meal_archive', [])}
    return ok(store.update(uid, read))


@router.post('/chat-history/import')
def import_chat_history(body: ChatImport):
    """One-time import of the current browser's existing display transcript."""
    from app.main import _privacy_gate
    if len(json.dumps(body.entries, ensure_ascii=False)) > 500_000:
        raise HTTPException(413, '本机聊天记录过大，无法一次导入。')
    now_utc = datetime.now(timezone.utc)
    def clean(value):
        if isinstance(value, str):
            return redact_sensitive(value)[0][:10000]
        if isinstance(value, list):
            return [clean(x) for x in value[:100]]
        if isinstance(value, dict):
            return {str(k)[:100]: clean(v) for k, v in list(value.items())[:100]}
        return value if isinstance(value, (bool, int, float)) or value is None else ''
    entries = []
    for item in body.entries:
        if not isinstance(item, dict) or item.get('type') not in ('user', 'assistant', 'meal'):
            continue
        try:
            at = datetime.fromisoformat(str(item.get('at', '')).replace('Z', '+00:00'))
            if at.tzinfo is None or not now_utc - timedelta(days=90) <= at <= now_utc + timedelta(minutes=1):
                continue
        except (ValueError, TypeError):
            continue
        data = item.get('data') if isinstance(item.get('data'), dict) else {}
        if item['type'] == 'meal':
            if not isinstance(data.get('card'), dict):
                continue
            data = {'card': clean(data['card']), 'result': '历史菜谱，可重新发起推荐。'}
        else:
            text = data.get('text')
            if not isinstance(text, str):
                continue
            text, hits = _privacy_gate(text)
            data = {'text': '[敏感信息已隐藏]' if hits else redact_sensitive(text)[0][:4000]}
        token = hashlib.sha256((str(item.get('id', '')) + str(item.get('at', '')) + item['type']).encode()).hexdigest()[:32]
        entries.append({'id':'legacy-' + token, 'type':item['type'], 'at':at.astimezone(timezone.utc).isoformat(), 'data':data})
    def save(state):
        if state.get('_fanfan_chat_epoch', '') != body.epoch or body.epoch:
            raise HTTPException(409, '聊天记录已经清空，请刷新页面。')
        chat = prune(state).setdefault('chat', [])
        ids = {item.get('id') for item in chat}
        chat.extend(item for item in entries if item['id'] not in ids)
        return {'imported': len(entries)}
    return ok(store.update(current_user(), save))


@router.get('/profile')
def profile_get():
    return ok({'profile': get_v1(current_user()).get('profile')})


@router.put('/profile')
def profile_put(body: Preferences):
    data = body.model_dump(exclude={'user_id'})
    validate_private(data)
    def save(state):
        prune(state)['profile'] = data
        return {'profile': data}
    uid = current_user()
    result = store.update(uid, save)
    from app.meal.chat import clear_user_contexts
    clear_user_contexts(uid)
    return ok(result)


def _recipe_key(value):
    return re.sub(r'[\s\W_]+', '', str(value).lower()).replace('番茄', '西红柿').replace('鸡蛋', '蛋')


def _recipe_candidates(paths, request='', seen=(), dislikes=()):
    """Rank public recipe titles locally; never send household text to GitHub."""
    def normalize(value):
        return str(value).replace('番茄', '西红柿').replace('鸡蛋', '蛋').lower()
    query = normalize(request)
    excluded = {_recipe_key(x) for x in seen}
    blocked = [normalize(x).strip() for x in dislikes if str(x).strip()]
    ranked = []
    for path in paths:
        name = path.rsplit('/', 1)[-1].removesuffix('.md')
        norm = normalize(name)
        if not norm or _recipe_key(name) in excluded or any(item in norm for item in blocked):
            continue
        chunks = {norm[i:j] for i in range(len(norm)) for j in range(i + 2, min(len(norm), i + 5) + 1)}
        score = sum(len(chunk) for chunk in chunks if chunk in query)
        if '鸡蛋' in request and '蛋' in norm:
            score += 6
        if norm in query:
            score += 20
        ranked.append((score, random.random(), path))
    ranked.sort(reverse=True)
    return ranked


def _reconcile_pantry(shopping, request, available):
    """Move only explicitly mentioned pantry items out of the shopping list.

    Quantities are not assumed: the caller shows a reminder to check them.
    Ambiguous or negated text is left on the list for the user to review.
    """
    items = list(available or [])
    for match in re.finditer(r'(?:家里(?:现有食材\s*[:：]|(?:还)?有|只有|只剩|还剩|剩下)|冰箱(?:里)?(?:有|只有|只剩|还剩|剩下)|我(?:有|只有|只剩))([^。！？!；;\n]+)', request):
        part = re.split(r'，\s*(?:想|希望|今晚|今天|麻烦|请|需要)', match.group(1), maxsplit=1)[0]
        if re.search(r'没有|没有了|不够|没了|用完|不吃|忌口|过敏', part):
            continue
        items.extend(re.split(r'[、,，和及]', part))
    clean = []
    for item in items:
        value = re.sub(r'^\s*(?:还有|只有|只剩|有|是|大概|一些|少量|[一二两三四五六七八九十\d]+\s*[个颗只块把袋斤盒根])', '', str(item).strip())
        value = re.sub(r'\s*[一二两三四五六七八九十\d]+\s*[个颗只块把袋斤盒根]$', '', value)
        value = re.sub(r'(?:等食材|等|这些)$', '', value).strip()
        if 2 <= len(value) <= 12:
            clean.append(value)
    def norm(value):
        return str(value).replace('番茄', '西红柿').replace('鸡蛋', '鸡蛋').strip()
    remaining, already = [], []
    for line in shopping:
        normalized = norm(line)
        match = next((item for item in clean if normalized.startswith(norm(item))), None)
        if match:
            if match not in already:
                already.append(match)
        else:
            remaining.append(line)
    return remaining, already


def get_source(uid, slot, request='', seen=(), dislikes=()):
    # Never send personal preferences or the user's available food to search providers.
    source_mode = os.getenv('MEAL_RECIPE_SOURCE', '').strip().lower()
    web_text = ''
    from app.data_access import personal_api
    if personal_api.required() and personal_api.settings().get('provider') != 'deepseek':
        source_mode = 'github'
    if source_mode == 'deepseek':
        search = crawl_router.route('search.deepseek', query=f'{slot} 家常菜 菜谱 做法', user_id=uid)
        contents = [item.get('markdown', '') for item in search.get('items', []) if len(item.get('markdown', '').strip()) >= 80]
        if contents:
            web_text = '\n\n'.join(contents[:3])[:8000]
    search = ({'items': []} if source_mode in ('github', 'deepseek') else
              crawl_router.route('search', query=f'{slot} 家常菜 菜谱 做法', user_id=uid))
    for item in search.get('items', [])[:3]:
        page = crawl_router.route('web', url=item.get('url', ''), user_id=uid)
        for source in page.get('items', []):
            content = source.get('markdown') or source.get('snippet') or ''
            if len(content.strip()) >= 80:
                return content[:8000]
    catalog = crawl_router.route('recipe.github_catalog', user_id=uid)
    entries = catalog.get('items', [])
    paths = (entries[0].get('markdown', '').splitlines() if entries else [])
    ranked = _recipe_candidates(paths, request=request, seen=seen, dislikes=dislikes)
    examples = []
    for _, _, path in ranked[:3]:
        url = 'https://github.com/Anduin2017/HowToCook/blob/master/' + quote(path, safe='/')
        page = crawl_router.route('recipe.github_page', url=url, user_id=uid)
        examples.extend(item.get('markdown', '') for item in page.get('items', []) if item.get('markdown'))
        if len(examples) >= 2:
            break
    if examples:
        if web_text:
            return ('\n\n'.join(examples)[:6000] + '\n\n' + web_text)[:12000]
        notice = '目前联网搜索不可用，本次参考公开菜谱库，资料覆盖范围有限。'
        if request and ranked and ranked[0][0] == 0:
            notice += '没有在菜名中找到明确匹配的食材，请核对是否合适。'
        return ('\n\n'.join(examples)[:12000], notice)
    return web_text


def verify_output(value, uid, inputs):
    if isinstance(value, str):
        if guard_text(value, user_id=uid, inputs=inputs) != value:
            raise ValueError('unsafe output')
    elif isinstance(value, list):
        for v in value:
            verify_output(v, uid, inputs)
    elif isinstance(value, dict):
        for v in value.values():
            verify_output(v, uid, inputs)


def make_recipe(uid, body, profile, slot, seen):
    if not llm_gateway.has_llm(task='chat'):
        raise HTTPException(503, '尚未配置可用模型，无法生成菜谱。')
    source = get_source(uid, slot, body.request, seen, profile.get('dislikes', []))
    if not source:
        raise HTTPException(503, '这道菜的资料没查到，换一道')
    source_notice = ''
    if isinstance(source, tuple):
        source, source_notice = source
    user_data = {'request': body.request, 'available': body.available, 'meal': slot,
                 'profile': profile, 'exclude': seen}
    user = data_block('request', json.dumps(user_data, ensure_ascii=False)) + '\n' + data_block('source', source)
    try:
        for attempt in range(2):
            instruction = PROMPT if not attempt else PROMPT + '\n上次菜谱重复或包含明确忌口。请从已有资料中换一道，严格避开忌口和已推荐的菜名；资料不够时不要编造。'
            raw = llm_gateway.chat_json(instruction, user, task='chat', timeout=20, max_tokens=1600, response_model=Recipe)
            if not isinstance(raw, dict) or raw.get('error') or str(raw.get('_mode', '')).startswith('mock'):
                if isinstance(raw, dict) and re.search(r'timeout|timed out|deadline', str(raw.get('error', '')), re.I):
                    raise HTTPException(504, '卡住了，再点一次')
                raise ValueError('model unavailable')
            recipe = Recipe.model_validate({k: v for k, v in raw.items() if not k.startswith('_')}).model_dump()
            if set(recipe['allergens']) != set(ALLERGENS):
                raise ValueError('invalid allergen list')
            verify_output(recipe, uid, (json.dumps(user_data, ensure_ascii=False),))
            duplicate = _recipe_key(recipe['name']) in {_recipe_key(name) for name in seen}
            food_text = ' '.join([recipe['name'], *recipe['ingredients'], *recipe['shopping'], *recipe['steps']])
            conflicts = any(str(item).strip() and str(item).strip() in food_text for item in profile.get('dislikes', []))
            if duplicate or conflicts:
                if not attempt:
                    continue
                raise ValueError('duplicate or excluded ingredient')
            if source_notice:
                recipe['_source_notice'] = source_notice
            return recipe
    except TimeoutError:
        raise HTTPException(504, '卡住了，再点一次') from None
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(502, '菜谱暂时不合适，请换一道。') from None


@router.post('/recommend')
def recommend(body: Recommend):
    uid = current_user()
    validate_private(body.model_dump(exclude={'user_id'}))
    if re.search(r'孕妇|怀孕|孕期|婴儿|婴幼儿|儿童|小孩|宝宝|过敏|替代.{0,3}(药|治疗)|食疗', body.request):
        raise HTTPException(422, '涉及孕妇、儿童、过敏或食疗用药的问题，请咨询医生。')
    data = get_v1(uid)
    profile = data.get('profile')
    if not profile:
        raise HTTPException(409, '请先填写家庭人数和忌口。')
    round_data = None
    if body.round_id:
        round_data = next((r for r in data.get('rounds', []) if r['id'] == body.round_id), None)
        if round_data is None:
            raise HTTPException(404, '这一轮推荐不存在或已过期。')
        if round_data.get('accepted'):
            raise HTTPException(409, '这一轮已选择菜谱，请开始新一轮。')
        if len(round_data['recommendations']) >= 4:
            return ok({'finished': True, 'message': '今天先随便做点'})
    slot = body.meal or infer_slot(body.request) or (round_data or {}).get('meal') or meal_slot(local_now(body.client_timezone))
    seen = [r['recipe']['name'] for r in (round_data or {}).get('recommendations', [])]
    if not _recipe_slots.acquire(blocking=False):
        raise HTTPException(429, '现在人有点多，稍等几秒再试。', headers={'Retry-After': '3'})
    try:
        recipe = make_recipe(uid, body, profile, slot, seen)
    finally:
        _recipe_slots.release()
    source_notice = recipe.pop('_source_notice', '')
    recipe['shopping'], pantry_items = _reconcile_pantry(recipe['shopping'], body.request, body.available)
    pantry_notice = ('家里已有' + '、'.join(pantry_items) + '，请核对数量，不足再补买。') if pantry_items else ''
    rid = body.round_id or uuid.uuid4().hex
    entry = {'id': uuid.uuid4().hex, 'recipe': recipe, 'created_at': datetime.now(timezone.utc).isoformat()}
    def save(state):
        v1 = prune(state)
        if v1.get('profile') != profile:
            raise HTTPException(409, '家庭偏好已更新，请重新生成菜谱。')
        rounds = v1.setdefault('rounds', [])
        if body.round_id:
            target = next((r for r in rounds if r['id'] == rid), None)
            if not target or target.get('accepted') or len(target['recommendations']) != len(seen):
                raise HTTPException(409, '推荐状态已改变，请刷新后重试。')
        else:
            target = {'id': rid, 'meal': slot, 'created_at': entry['created_at'], 'recommendations': [], 'accepted': None}
            rounds.insert(0, target)
        target['recommendations'].append(entry)
        return {'round_id': rid, 'recommendation_id': entry['id'], 'meal': slot, 'recipe': recipe,
                'remaining_changes': 4 - len(target['recommendations']), 'ingredient_notice': '配料请自己核对',
                'source_notice': source_notice,
                'pantry_notice': pantry_notice,
                'allergen_notice': '有食材没认出来，过敏原可能没标全' if recipe['unknown_ingredients'] else '',
                'notice': NOTICE}
    return ok(store.update(uid, save))


@router.post('/accept')
def accept(body: Decision):
    def save(state):
        v1 = prune(state)
        target = next((r for r in v1.get('rounds', []) if r['id'] == body.round_id), None)
        if not target or not target['recommendations'] or target['recommendations'][-1]['id'] != body.recommendation_id:
            raise NotFound()
        if target.get('accepted') and target['accepted'] != body.recommendation_id:
            raise HTTPException(409, '这一轮已经选择了菜谱。')
        if not target.get('accepted'):
            target['accepted'] = body.recommendation_id
            target['accepted_at'] = datetime.now(timezone.utc).isoformat()
            target['timezone'] = body.client_timezone or ''
        return {'accepted': True}
    try:
        return ok(store.update(current_user(), save))
    except NotFound:
        raise HTTPException(404, '菜谱不存在或已被替换。') from None


@router.get('/history')
def history():
    return ok({'rounds': get_v1(current_user()).get('rounds', [])})


@router.get('/favorites')
def list_favorites():
    return ok({'favorites': get_v1(current_user()).get('favorites', [])})


@router.post('/favorites')
def add_favorite(body: Decision):
    def save(state):
        data = prune(state)
        favorites = data.setdefault('favorites', [])
        existing = next((x for x in favorites if x['recommendation_id'] == body.recommendation_id), None)
        if existing:
            return {'favorite': existing}
        round_ = next((r for r in data.get('rounds', []) if r['id'] == body.round_id), None)
        if not round_ or round_.get('accepted') != body.recommendation_id:
            raise NotFound()
        item = next((r for r in round_.get('recommendations', []) if r['id'] == body.recommendation_id), None)
        if not item:
            raise NotFound()
        favorite = {'round_id': round_['id'], 'recommendation_id': item['id'],
                    'meal': round_.get('meal', ''), 'recipe': item['recipe'],
                    'saved_at': datetime.now(timezone.utc).isoformat()}
        favorites.insert(0, favorite)
        return {'favorite': favorite}
    try:
        return ok(store.update(current_user(), save))
    except NotFound:
        raise HTTPException(404, '请先选择有效的菜谱，再收藏。') from None


@router.delete('/favorites/{recommendation_id}')
def remove_favorite(recommendation_id: str):
    if not re.fullmatch(r'[0-9a-f]{32}', recommendation_id):
        raise HTTPException(404, '没有找到这条收藏。')
    def remove(state):
        data = prune(state)
        old = data.get('favorites', [])
        data['favorites'] = [item for item in old if item['recommendation_id'] != recommendation_id]
        if len(data['favorites']) == len(old):
            raise NotFound()
        return {'removed': True}
    try:
        return ok(store.update(current_user(), remove))
    except NotFound:
        raise HTTPException(404, '没有找到这条收藏。') from None


@router.post('/clear')
def clear(body: ClearData):
    if not body.confirmed:
        raise HTTPException(400, '删了就找不回，确定吗？')
    def remove(state):
        from app.turn_results import delete_owned
        request_ids = [item['id'] for item in state.get('v1', {}).get('chat_requests', []) if item.get('id')]
        delete_owned(request_ids)
        state.pop('v1', None)
        state['_fanfan_chat_epoch'] = uuid.uuid4().hex
        return {'cleared': True, 'epoch': state['_fanfan_chat_epoch']}
    uid = current_user()
    result = store.update(uid, remove)
    from app.meal.images import clear_user_images
    clear_user_images(uid)
    from app.meal.chat import clear_user_contexts
    clear_user_contexts(uid)
    return ok(result)
