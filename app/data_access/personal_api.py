"""Account-owned model credentials for the public web application."""
import base64
import hashlib
import hmac
import json
import os
import re

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request
from pydantic import BaseModel, SecretStr

from app.data_access import IdentityRequired, current_user
from app.data_access.accounts import connect, is_registered_uid, router, _origin

PROVIDERS = {
    'deepseek': ('DeepSeek', 'https://api.deepseek.com/v1', 'deepseek-chat'),
    'qwen': ('通义千问（北京）', 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen-plus'),
    'kimi': ('Kimi', 'https://api.moonshot.cn/v1', 'kimi-k2.6'),
    'openai': ('OpenAI', 'https://api.openai.com/v1', 'gpt-4o-mini'),
    'siliconflow': ('硅基流动', 'https://api.siliconflow.cn/v1', 'Qwen/Qwen2.5-7B-Instruct'),
    'openrouter': ('OpenRouter', 'https://openrouter.ai/api/v1', 'openai/gpt-4o-mini'),
}


def required():
    return os.getenv('REQUIRE_PERSONAL_API', '1').strip().lower() not in {'0', 'false', 'off'}


def cipher():
    secret = os.getenv('AUTH_SECRET', '').strip().encode()
    if not secret:
        raise HTTPException(503, '账号服务未配置。')
    return Fernet(base64.urlsafe_b64encode(hmac.digest(secret, b'fanfan/account-api/v1', hashlib.sha256)))


def settings():
    try:
        uid = current_user()
    except IdentityRequired:
        return {}
    if not uid or not is_registered_uid(uid):
        return {}
    with connect() as db:
        row = db.execute('SELECT config FROM model_settings WHERE user_id=?', (uid,)).fetchone()
    if not row:
        return {}
    try:
        return json.loads(cipher().decrypt(row[0]))
    except InvalidToken:
        return {}  # The deployment secret changed. The owner can replace their key.


def owner():
    uid = current_user()
    if not uid or not is_registered_uid(uid):
        raise HTTPException(403, '请先登录饭饭之交账号。')
    return uid


class ModelSettings(BaseModel):
    provider: str
    model: str
    key: SecretStr
    image_key: SecretStr = SecretStr('')
    workspace: str = ''


@router.get('/model')
def read_model():
    owner()
    saved = settings()
    return {'providers': [{'id': k, 'label': v[0], 'model': v[2]} for k, v in PROVIDERS.items()],
            'provider': saved.get('provider'), 'model': saved.get('model'),
            'image_configured': bool(saved.get('image_key'))}


@router.put('/model')
def save_model(body: ModelSettings, request: Request):
    _origin(request)
    uid = owner()
    key = body.key.get_secret_value().strip()
    image_key = body.image_key.get_secret_value().strip()
    if body.provider not in PROVIDERS or not re.fullmatch(r'[A-Za-z0-9_./:+-]{1,160}', body.model):
        raise HTTPException(422, '请检查服务商和模型名称。')
    if not re.fullmatch(r'[!-~]{1,1024}', key):
        raise HTTPException(422, '请填写有效的 API Key。')
    if (image_key or body.workspace) and not (re.fullmatch(r'[!-~]{1,1024}', image_key)
                                              and re.fullmatch(r'[a-zA-Z0-9-]{1,80}', body.workspace)):
        raise HTTPException(422, '配图需要同时填写百炼 Key 和业务空间 ID。')
    payload = dict(provider=body.provider, model=body.model, key=key,
                   image_key=image_key, workspace=body.workspace)
    with connect() as db:
        db.execute('INSERT OR REPLACE INTO model_settings VALUES (?,?)',
                   (uid, cipher().encrypt(json.dumps(payload).encode())))
    return {'ok': True}


@router.delete('/model')
def delete_model(request: Request):
    _origin(request)
    uid = owner()
    with connect() as db:
        db.execute('DELETE FROM model_settings WHERE user_id=?', (uid,))
    return {'ok': True}
