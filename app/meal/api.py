"""Household meal planning API. All identities come from the session."""
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.data_access import current_user, NotFound
from app.data_access import meal as store
from app.gateway import llm_gateway
from app.privacy import redact_sensitive
from app.tools.prompt_data import UNTRUSTED_DATA_RULE, data_block
from app.agent.harness.guardrails import guard_text
from app.agent.harness.leak import register_system_prompt

router = APIRouter(prefix='/api/meals', tags=['meals'])
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Input(BaseModel):
    # SessionIdentityMiddleware supplies user_id; never use a client-provided identity.
    model_config = ConfigDict(extra='forbid')
    user_id: str = ''


class Profile(Input):
    household_size: int | None = Field(default=None, ge=1, le=30)
    preferences: list[Short] = Field(default_factory=list, max_length=30)
    dislikes: list[Short] = Field(default_factory=list, max_length=30)
    allergies: list[Short] = Field(default_factory=list, max_length=30)
    equipment: list[Short] = Field(default_factory=list, max_length=30)
    notes: str = Field(default='', max_length=1000)


class Request(Input):
    people: int = Field(ge=1, le=30)
    minutes: int = Field(ge=1, le=480)
    available: list[Short] = Field(default_factory=list, max_length=50)
    request: str = Field(default='', max_length=1000)


class Ingredient(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Short
    amount: str = Field(default='', max_length=80)
    category: str = Field(default='其他', max_length=40)


class Dish(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Short
    ingredients: list[Ingredient] = Field(min_length=1, max_length=30)
    steps: list[Short] = Field(min_length=1, max_length=30)


class Option(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: Short
    minutes: int = Field(ge=1, le=480)
    dishes: list[Dish] = Field(min_length=1, max_length=8)
    notes: str = Field(default='', max_length=500)


class Options(BaseModel):
    model_config = ConfigDict(extra='forbid')
    options: list[Option] = Field(min_length=1, max_length=3)


class Select(Input):
    option_index: int = Field(ge=0, le=2)


class ShoppingItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(default_factory=lambda: uuid.uuid4().hex, max_length=64)
    name: Short
    amount: str = Field(default='', max_length=200)
    category: str = Field(default='其他', max_length=40)
    checked: bool = False


class ShoppingUpdate(Input):
    items: list[ShoppingItem] = Field(max_length=100)


def clean(data):
    raw = json.dumps(data, ensure_ascii=False)
    if redact_sensitive(raw)[1]:
        raise HTTPException(422, '请勿在饮食信息中填写密码、联系方式或身份证号。')
    return data


def response(data):
    return {'status': 'meals', 'data': data}


def conflicts(option, profile):
    allergies = [x.strip().casefold() for x in profile.get('allergies', []) if x.strip()]
    return any(allergen in ingredient['name'].casefold()
               for dish in option['dishes'] for ingredient in dish['ingredients']
               for allergen in allergies)


@router.get('/profile')
def get_profile():
    return response({'profile': store.read(current_user()).get('profile', {})})


@router.put('/profile')
def put_profile(body: Profile):
    profile = clean(body.model_dump(exclude={'user_id'}))
    return response(store.update(current_user(), lambda s: (s.update(profile=profile) or {'profile': profile})))


@router.post('/plans')
def create_plan(body: Request):
    uid = current_user()
    request = clean(body.model_dump(exclude={'user_id'}))
    profile = store.read(uid).get('profile', {})
    if not llm_gateway.has_llm(task='chat'):
        raise HTTPException(503, '尚未配置可用模型，无法生成菜单。请先配置模型密钥。')
    system = ("你是家庭菜谱助手。根据输入提出一至三个一餐菜单，优先利用现有食材。"
              "过敏和忌口必须严格避开，包括调味品和复合食材；不确定时不要推荐。"
              "给出每道菜食材用量和清楚的步骤。不要声称已核实库存或过敏安全。"
              "只输出JSON，结构为 {\"options\":[{\"title\":\"\",\"minutes\":30,"
              "\"dishes\":[{\"name\":\"\",\"ingredients\":[{\"name\":\"\",\"amount\":\"\","
              "\"category\":\"\"}],\"steps\":[\"\"]}],\"notes\":\"\"}]}。\n" + UNTRUSTED_DATA_RULE)
    register_system_prompt('meal.plan', system)
    user = data_block('request', json.dumps(request, ensure_ascii=False)) + '\n' + data_block('profile', json.dumps(profile, ensure_ascii=False))
    try:
        raw = llm_gateway.chat_json(system, user, task='chat', fallback=None, timeout=60, max_tokens=3000, response_model=Options)
        if not isinstance(raw, dict) or raw.get('_parse') or raw.get('error') or str(raw.get('_mode', '')).startswith('mock'):
            raise ValueError('model unavailable')
        result = Options.model_validate({k: v for k, v in raw.items() if not k.startswith('_')}).model_dump()
        if any(conflicts(option, profile) for option in result['options']):
            raise ValueError('allergen conflict')
        # Apply the existing outbound guard to model-produced text before saving it.
        inputs = (json.dumps(request, ensure_ascii=False), json.dumps(profile, ensure_ascii=False))
        def check(value):
            if isinstance(value, str):
                if guard_text(value, user_id=uid, inputs=inputs) != value:
                    raise ValueError('unsafe model output')
            elif isinstance(value, list):
                for item in value:
                    check(item)
            elif isinstance(value, dict):
                for item in value.values():
                    check(item)
        check(result)
    except (ValueError, ValidationError, llm_gateway.OutputSchemaError):
        raise HTTPException(502, '菜单生成失败，请重试或调整要求。') from None
    plan = {'id': uuid.uuid4().hex, 'request': request, **result, 'selected': None,
            'notice': '请核对所有食材、调味品和库存；如有过敏，请确认适合用餐者。'}
    def save(state):
        plans = state.setdefault('plans', [])
        plans.insert(0, plan)
        del plans[20:]
        return {'plan': plan}
    return response(store.update(uid, save))


@router.get('/plans')
def list_plans():
    return response({'plans': store.read(current_user()).get('plans', [])})


@router.post('/plans/{plan_id}/select')
def select_plan(plan_id: str, body: Select):
    def select(state):
        plan = next ( (p for p in state.get('plans', []) if p['id'] == plan_id), None )
        if plan is None:
            raise NotFound()
        if body.option_index >= len(plan['options']):
            raise HTTPException(422, '菜单选项不存在')
        option = plan['options'][body.option_index]
        if conflicts(option, state.get('profile', {})):
            raise HTTPException(409, '菜单与当前过敏信息冲突，请重新生成菜单。')
        # Exact-name duplicates only; keep all quantities when units cannot safely be added.
        combined = {}
        for dish in option['dishes']:
            for ingredient in dish['ingredients']:
                key = ingredient['name'].strip().casefold()
                if key not in combined:
                    combined[key] = {'id': uuid.uuid4().hex, **ingredient, 'checked': False}
                elif ingredient['amount']:
                    old = combined[key]['amount']
                    combined[key]['amount'] = ' + '.join(x for x in (old, ingredient['amount']) if x)
        plan['selected'] = body.option_index
        shopping = {'id': uuid.uuid4().hex, 'plan_id': plan_id, 'items': list(combined.values()),
                    'notice': '清单列出菜单所需食材，请自行勾选或删除家中已有的食材。'}
        state['shopping'] = shopping
        return {'plan': plan, 'shopping': shopping}
    try:
        return response(store.update(current_user(), select))
    except NotFound:
        raise HTTPException(404, '菜单不存在') from None


@router.get('/shopping')
def get_shopping():
    return response({'shopping': store.read(current_user()).get('shopping')})


@router.put('/shopping')
def put_shopping(body: ShoppingUpdate):
    items = clean([item.model_dump() for item in body.items])
    if len({item['id'] for item in items}) != len(items):
        raise HTTPException(422, '清单项目 ID 不能重复')
    def save(state):
        shopping = state.get('shopping')
        if shopping is None:
            raise NotFound()
        shopping['items'] = items
        return {'shopping': shopping}
    try:
        return response(store.update(current_user(), save))
    except NotFound:
        raise HTTPException(404, '请先选择菜单') from None
