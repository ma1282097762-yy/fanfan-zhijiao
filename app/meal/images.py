"""Optional, owner-scoped recipe image generation with a bounded background queue."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from app.data_access import current_user, user_scope
from app.data_access import meal as store

router = APIRouter(prefix='/api/meals/v1/images', tags=['meal-images'])
_lock = threading.RLock()
_slots = threading.BoundedSemaphore(2)
_jobs = {}
_ID = re.compile(r'^[0-9a-f]{32}$')
_WORKSPACE = re.compile(r'^[a-zA-Z0-9-]{1,80}$')
_MAX_BYTES = 8 * 1024 * 1024


def _config():
    # Separate opt-in avoids unexpectedly billing an existing text-model key.
    from app.data_access import personal_api
    if personal_api.required():
        saved = personal_api.settings()
        key, workspace = saved.get('image_key', ''), saved.get('workspace', '')
    else:
        key = os.getenv('MEAL_IMAGE_API_KEY', '').strip()
        workspace = os.getenv('MEAL_IMAGE_WORKSPACE_ID', '').strip()
    if not key or not _WORKSPACE.fullmatch(workspace):
        return None
    model = os.getenv('MEAL_IMAGE_MODEL', 'qwen-image-2.1-turbo').strip()
    if model not in {'qwen-image-2.1-turbo', 'qwen-image-2.1-pro', 'qwen-image-3.0', 'qwen-image-3.0-pro'}:
        return None
    base = f'https://{workspace}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1'
    return key, base, model


def _lookup(uid, recommendation_id):
    if not _ID.fullmatch(recommendation_id):
        raise HTTPException(404, '菜谱不存在。')
    state = store.read(uid)
    data = state.get('v1', {})
    for round_ in data.get('rounds', []):
        for item in round_.get('recommendations', []):
            if item.get('id') == recommendation_id and isinstance(item.get('recipe'), dict):
                return item['recipe'], state.get('_fanfan_chat_epoch', '')
    for item in data.get('favorites', []):
        if item.get('recommendation_id') == recommendation_id and isinstance(item.get('recipe'), dict):
            return item['recipe'], state.get('_fanfan_chat_epoch', '')
    raise HTTPException(404, '菜谱不存在或已过期。')


def _cache(uid, recipe):
    owner = hashlib.sha256(uid.encode('utf-8')).hexdigest()
    spec = json.dumps({'name': recipe.get('name', ''), 'ingredients': recipe.get('ingredients', [])}, ensure_ascii=False, sort_keys=True)
    key = hashlib.sha256(spec.encode('utf-8')).hexdigest()
    return Path(os.getenv('DATA_DIR', './data')).resolve() / 'meal_images' / owner / (key + '.image'), key


def _mime(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        return 'image/webp'
    return None


def _generate(config, recipe):
    key, base, model = config
    name = str(recipe.get('name', '家常菜'))[:100]
    ingredients = [str(x)[:100] for x in recipe.get('ingredients', [])[:15]]
    prompt = ('为家庭菜谱生成一张食物照片，菜名：' + name + '。可见主要食材：' + '、'.join(ingredients)
              + '。写实家常美食摄影：真实烹饪完成的单份成品，食材形状和分量自然可信，'
              + '普通家庭餐具与餐桌，柔和自然窗光，近距离拍摄，保留食物真实纹理与自然色泽。'
              + '画面符合菜名及食材，不添加菜谱中没有的主要食材。不要插画、卡通、塑料质感、过度磨皮，画面无文字无水印。图片仅为示意。')
    with httpx.Client(timeout=120, follow_redirects=False) as client:
        response = client.post(base + '/images/generations', headers={'Authorization': 'Bearer ' + key},
                               json={'model': model, 'prompt': prompt, 'size': '1024x1024', 'n': 1})
        response.raise_for_status()
        url = response.json()['data'][0]['url']
        parsed = urlsplit(url)
        host = (parsed.hostname or '').lower()
        if parsed.scheme != 'https' or not host.endswith('.aliyuncs.com') or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ValueError('unexpected image source')
        with client.stream('GET', url) as image:
            image.raise_for_status()
            chunks, size = [], 0
            for chunk in image.iter_bytes():
                size += len(chunk)
                if size > _MAX_BYTES:
                    raise ValueError('image too large')
                chunks.append(chunk)
        body = b''.join(chunks)
        if not _mime(body):
            raise ValueError('unsupported image format')
        return body


def _run(uid, recommendation_id, recipe, epoch, path, job_key, config):
    try:
        body = _generate(config, recipe)
        with _lock:
            try:
                with user_scope(uid):
                    _, current_epoch = _lookup(uid, recommendation_id)
            except HTTPException:
                current_epoch = None
            if current_epoch != epoch:
                _jobs.pop(job_key, None)
                return
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
            try:
                tmp.write_bytes(body)
                os.chmod(tmp, 0o600)
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
            _jobs[job_key] = 'ready'
    except Exception:
        with _lock:
            _jobs[job_key] = 'failed'
    finally:
        _slots.release()


def _state(uid, recommendation_id):
    recipe, epoch = _lookup(uid, recommendation_id)
    path, digest = _cache(uid, recipe)
    job_key = (uid, epoch, digest)
    if path.is_file():
        return recipe, epoch, path, job_key, 'ready'
    if not _config():
        return recipe, epoch, path, job_key, 'not_configured'
    with _lock:
        status = _jobs.get(job_key, 'not_started')
    return recipe, epoch, path, job_key, status


def _result(recommendation_id, state):
    result = {'state': state}
    if state == 'ready':
        result['url'] = f'/api/meals/v1/images/{recommendation_id}/content'
    return {'data': result}


@router.get('/{recommendation_id}')
def image_status(recommendation_id: str):
    uid = current_user()
    *_, state = _state(uid, recommendation_id)
    return _result(recommendation_id, state)


@router.post('/{recommendation_id}')
def request_image(recommendation_id: str, request: Request):
    # This request can incur provider charges: reject cross-origin form posts.
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise HTTPException(415, '请从菜谱卡片请求配图。')
    origin = request.headers.get('origin')
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme not in ('http', 'https') or parsed.netloc != request.headers.get('host'):
            raise HTTPException(403, '请求来源不匹配。')
    uid = current_user()
    recipe, epoch, path, job_key, state = _state(uid, recommendation_id)
    if state in ('ready', 'pending', 'not_configured'):
        return _result(recommendation_id, state)
    with _lock:
        if _jobs.get(job_key) == 'pending':
            return _result(recommendation_id, 'pending')
        if not _slots.acquire(blocking=False):
            return _result(recommendation_id, 'busy')
        config = _config()
        if not config:
            _slots.release()
            return _result(recommendation_id, 'not_configured')
        _jobs[job_key] = 'pending'
        thread = threading.Thread(target=_run, args=(uid, recommendation_id, recipe, epoch, path, job_key, config), daemon=True)
        try:
            thread.start()
        except Exception:
            _jobs[job_key] = 'failed'
            _slots.release()
            return _result(recommendation_id, 'failed')
    return _result(recommendation_id, 'pending')


@router.get('/{recommendation_id}/content')
def image_content(recommendation_id: str):
    uid = current_user()
    _, _, path, _, state = _state(uid, recommendation_id)
    if state != 'ready':
        raise HTTPException(404, '图片暂不可用。')
    try:
        body = path.read_bytes()
    except OSError:
        raise HTTPException(404, '图片暂不可用。') from None
    media = _mime(body)
    if not media or len(body) > _MAX_BYTES:
        raise HTTPException(404, '图片暂不可用。')
    return Response(body, media_type=media, headers={'Cache-Control':'private, max-age=3600', 'X-Content-Type-Options':'nosniff'})


def clear_user_images(uid):
    owner = hashlib.sha256(uid.encode('utf-8')).hexdigest()
    directory = Path(os.getenv('DATA_DIR', './data')).resolve() / 'meal_images' / owner
    with _lock:
        for key in [k for k in _jobs if k[0] == uid]:
            _jobs.pop(key, None)
        shutil.rmtree(directory, ignore_errors=True)
