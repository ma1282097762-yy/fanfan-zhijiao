"""User-scoped pet preferences and one-time local desktop pairing."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import platform
import secrets
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.auth import SESSION_COOKIE, auth_configured, mint_user_token
from app.data_access import current_user
from app.data_access import meal as store

router = APIRouter(prefix='/api/pet', tags=['pet'])
_lock = threading.RLock()
_codes = {}
_attempts = deque()
_desktop_seen = {}
_CODE_TTL = 180


class Settings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    user_id: str = ''
    page_visible: StrictBool | None = None
    desktop_visible: StrictBool | None = None


class PairCode(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(pattern=r'^\d{6}$')


def _local(request):
    try:
        if not ipaddress.ip_address(request.client.host).is_loopback:
            raise ValueError()
    except (ValueError, AttributeError):
        raise HTTPException(403, '桌宠连接仅支持本机。') from None
    origin = request.headers.get('origin')
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme != request.url.scheme or parsed.netloc != request.url.netloc:
            raise HTTPException(403, '请求来源不匹配。')


def _digest(code):
    return hmac.new(os.environ['AUTH_SECRET'].encode(), code.encode(), hashlib.sha256).hexdigest()


@router.get('/settings')
def get_settings():
    state = store.read(current_user())
    pet = state.get('pet', {})
    return {'data': {'page_visible': pet.get('page_visible', True), 'desktop_visible': pet.get('desktop_visible', False)}}


@router.get('/context')
def get_context():
    """Return only this owner's current epoch and a resumable conversation."""
    from app.graph import get_thread_snapshot
    from datetime import datetime, timedelta, timezone
    uid = current_user()
    state = store.read(uid)
    data = state.get('v1', {})
    thread = ''
    seen = set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=90)
    for item in reversed(data.get('chat', [])):
        candidate = item.get('thread_id') or ''
        if not candidate or candidate in seen:
            continue
        try:
            timestamp = datetime.fromisoformat(str(item.get('at', '')).replace('Z','+00:00'))
            if timestamp.tzinfo is None or timestamp < cutoff:
                continue
        except (ValueError, TypeError):
            continue
        seen.add(candidate)
        if len(seen) > 20:
            break
        try:
            snapshot = get_thread_snapshot(candidate)
            if snapshot.get('exists') and snapshot.get('user_id') == uid:
                thread = candidate
                break
        except Exception:
            continue
    return JSONResponse({'data': {'user_id':uid, 'epoch':state.get('_fanfan_chat_epoch',''), 'thread_id':thread}},
                        headers={'Cache-Control':'no-store'})


@router.put('/settings')
def update_settings(body: Settings, request: Request):
    updates = body.model_dump(exclude={'user_id'}, exclude_none=True)
    if not updates:
        raise HTTPException(400, '请选择需要更改的设置。')
    def update(state):
        pet = state.setdefault('pet', {})
        pet.update(updates)
        return {'page_visible': pet.get('page_visible', True), 'desktop_visible': pet.get('desktop_visible', False)}
    result = store.update(current_user(), update)
    launch = 'not_requested'
    if updates.get('desktop_visible') is True:
        launch = _launch_local_desktop(request)
    return {'data': result, 'desktop_launch': launch}


def _launch_local_desktop(request):
    """Open only this project's fixed local Mac application on an explicit opt-in."""
    try:
        _local(request)
    except HTTPException:
        return 'unavailable'
    app = Path(__file__).resolve().parents[2] / 'desktop/macos/米粒桌宠.app'
    if platform.system() != 'Darwin' or not (app / 'Contents/MacOS/MiliPet').is_file():
        return 'unavailable'
    try:
        subprocess.Popen(['/usr/bin/open', str(app)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return 'started'
    except OSError:
        return 'unavailable'


@router.post('/heartbeat')
def desktop_heartbeat(request: Request):
    _local(request)
    uid = current_user()
    with _lock:
        now = time.monotonic()
        for owner, seen in list(_desktop_seen.items()):
            if now - seen > 30:
                _desktop_seen.pop(owner, None)
        _desktop_seen[uid] = now
    return JSONResponse({'data': {'ok': True}}, headers={'Cache-Control': 'no-store'})


@router.get('/desktop-status')
def desktop_status():
    uid = current_user()
    with _lock:
        connected = time.monotonic() - _desktop_seen.get(uid, -1000) < 5
    return JSONResponse({'data': {'connected': connected}}, headers={'Cache-Control': 'no-store'})


@router.post('/pair')
def create_pair(request: Request):
    _local(request)
    if not auth_configured():
        raise HTTPException(503, '账号服务未配置。')
    uid = current_user()
    with _lock:
        now = time.monotonic()
        for digest, (owner, expires) in list(_codes.items()):
            if expires <= now or owner == uid:
                _codes.pop(digest, None)
        for _ in range(20):
            code = f'{secrets.randbelow(1_000_000):06d}'
            digest = _digest(code)
            if digest not in _codes:
                _codes[digest] = (uid, now + _CODE_TTL)
                break
        else:
            raise HTTPException(503, '暂时无法生成连接码，请稍后再试。')
    return JSONResponse({'data': {'code': code, 'expires_in': _CODE_TTL}}, headers={'Cache-Control':'no-store'})


@router.post('/pair/redeem')
def redeem_pair(body: PairCode, request: Request):
    _local(request)
    if not auth_configured():
        raise HTTPException(503, '账号服务未配置。')
    with _lock:
        now = time.monotonic()
        while _attempts and _attempts[0] < now - 600:
            _attempts.popleft()
        if len(_attempts) >= 10:
            raise HTTPException(429, '尝试次数太多，请稍后再试。')
        _attempts.append(now)
        pair = _codes.pop(_digest(body.code), None)
        if not pair or pair[1] <= now:
            raise HTTPException(400, '连接码无效或已过期，请重新获取。')
        uid = pair[0]
        from app.data_access import accounts
        if accounts.is_registered_uid(uid):
            with accounts.connect() as db:
                token = accounts.new_session(db, uid)
        else:
            token = mint_user_token(uid)
    response = JSONResponse({'data': {'user_id': uid}}, headers={'Cache-Control':'no-store'})
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite='lax',
                        secure=request.url.scheme == 'https', max_age=30 * 24 * 3600, path='/')
    return response
