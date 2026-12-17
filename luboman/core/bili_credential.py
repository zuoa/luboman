"""B 站 TV OAuth 凭证管理（纯 Python 实现，兼容 biliup-rs 的 cookies.json 格式）。

提供：
- 申请 TV 扫码二维码 (``request_tv_qrcode``)
- 轮询扫码结果 (``poll_tv_qrcode``)
- 刷新 token 并原子写回 cookies.json (``renew_cookie_file``)
- 原子写入 cookies.json (``save_login_info``)

协议与落盘格式严格对齐 biliup-rs ``crates/biliup/src/uploader/credential.rs``：
``{"cookie_info": ..., "sso": [...], "token_info": {...}, "platform": "BiliTV"}``，
因此生成的 cookies.json 可直接交给 ``biliup -u <cookie> upload`` 使用。
"""

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
import urllib.parse
from typing import Any, Dict, Optional, Tuple

import requests

logger = logging.getLogger('luboman')

# 与 biliup-rs AppKeyStore 完全一致
_KEYPAIRS: Dict[str, Tuple[str, str]] = {
    'BiliTV': ('4409e2ce8ffd12b8', '59b43e04ad6965f34319062b478f83dd'),
    'Android': ('783bbb7264451d82', '2653583c8873dea268ab9386918b1d65'),
}

_QRCODE_AUTH_URL = 'https://passport.bilibili.com/x/passport-tv-login/qrcode/auth_code'
_QRCODE_POLL_URL = 'https://passport.bilibili.com/x/passport-tv-login/qrcode/poll'
_REFRESH_TOKEN_URL = 'https://passport.bilibili.com/x/passport-login/oauth2/refresh_token'

_DEFAULT_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Referer': 'https://www.bilibili.com/',
}

# 按规范化路径加进程内锁，避免并发刷新/登录覆盖同一个 cookies.json
_FILE_LOCKS_GUARD = threading.Lock()
_FILE_LOCKS: Dict[str, threading.Lock] = {}


def _get_file_lock(path: str) -> threading.Lock:
    normalized = os.path.realpath(os.path.abspath(path))
    with _FILE_LOCKS_GUARD:
        lock = _FILE_LOCKS.get(normalized)
        if lock is None:
            lock = threading.Lock()
            _FILE_LOCKS[normalized] = lock
        return lock


def resolve_keypair(platform: Optional[str]) -> Tuple[str, str]:
    """根据 cookies.json 的 platform 字段返回 (app_key, appsec)。"""
    if not platform or platform == 'Android':
        return _KEYPAIRS['Android']
    if platform == 'BiliTV':
        return _KEYPAIRS['BiliTV']
    raise ValueError(f'不支持的凭证平台: {platform}')


def sign_params(params: Dict[str, Any], appsec: str) -> Dict[str, str]:
    """按 key 字典序 URL 编码后拼接 appsec 计算 MD5 sign。"""
    ordered = sorted((str(k), str(v)) for k, v in params.items() if v is not None)
    encoded = urllib.parse.urlencode(ordered)
    sign = hashlib.md5(f'{encoded}{appsec}'.encode('utf-8')).hexdigest()
    result = dict(ordered)
    result['sign'] = sign
    return result


def build_login_info(
    data: Dict[str, Any],
    platform: Optional[str] = 'BiliTV',
    fallback_sso: Optional[list] = None,
) -> Dict[str, Any]:
    """从 B 站登录/续期响应 data 构造与 biliup-rs 兼容的 LoginInfo dict。"""
    if not isinstance(data, dict):
        raise ValueError('B站返回的登录数据格式无效')

    cookie_info = data.get('cookie_info')
    if not isinstance(cookie_info, dict) or not isinstance(cookie_info.get('cookies'), list):
        raise ValueError('B站返回数据缺少有效的 cookie_info')

    token_info = data.get('token_info')
    if not isinstance(token_info, dict):
        raise ValueError('B站返回数据缺少有效的 token_info')

    access_token = token_info.get('access_token')
    refresh_token = token_info.get('refresh_token')
    mid = token_info.get('mid')
    if not access_token or not refresh_token or mid is None:
        raise ValueError('B站返回数据缺少 access_token / refresh_token / mid')

    sso = data.get('sso')
    if not isinstance(sso, list):
        sso = fallback_sso if isinstance(fallback_sso, list) else []

    info: Dict[str, Any] = {
        'cookie_info': cookie_info,
        'sso': sso,
        'token_info': {
            'access_token': str(access_token),
            'expires_in': int(token_info.get('expires_in', 0)),
            'mid': int(mid),
            'refresh_token': str(refresh_token),
        },
        'platform': platform,
    }
    return info


def _write_login_info_unlocked(path: str, login_info: Dict[str, Any]) -> None:
    target = os.path.realpath(path) if os.path.islink(path) else os.path.abspath(path)
    parent = os.path.dirname(target) or '.'
    os.makedirs(parent, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(prefix='.bili-cookie-', suffix='.tmp', dir=parent)
    try:
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(login_info, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def save_login_info(path: str, login_info: Dict[str, Any]) -> None:
    """带路径锁原子写入 cookies.json（权限 0o600，保留软链目标）。"""
    lock = _get_file_lock(path)
    with lock:
        _write_login_info_unlocked(path, login_info)


def request_tv_qrcode(timeout: float = 15.0) -> Dict[str, str]:
    """向 B 站 TV 登录接口申请二维码，返回 {'url': ..., 'auth_code': ...}。"""
    app_key, appsec = _KEYPAIRS['BiliTV']
    form = sign_params(
        {
            'appkey': app_key,
            'local_id': '0',
            'ts': int(time.time()),
        },
        appsec,
    )
    resp = requests.post(
        _QRCODE_AUTH_URL,
        data=form,
        headers=_DEFAULT_HEADERS,
        timeout=timeout,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get('code') != 0:
        raise RuntimeError(
            f"获取 B 站二维码失败(code={payload.get('code')}): {payload.get('message') or ''}"
        )
    data = payload.get('data') or {}
    url = data.get('url')
    auth_code = data.get('auth_code')
    if not url or not auth_code:
        raise RuntimeError('B 站二维码接口返回缺少 url 或 auth_code')
    return {'url': str(url), 'auth_code': str(auth_code)}


def poll_tv_qrcode(
    auth_code: str,
    timeout: float = 15.0,
) -> Tuple[str, Optional[Dict[str, Any]], Optional[str]]:
    """轮询 TV 二维码扫码状态。

    返回 ``(state, login_info, message)``：
    - ``state == 'success'``：``login_info`` 为完整凭证 dict
    - ``state == 'waiting'``：未扫码(86039) 或 已扫未确认(86090)
    - ``state == 'expired'``：二维码已失效(86038)
    - ``state == 'failed'``：其他错误
    """
    app_key, appsec = _KEYPAIRS['BiliTV']
    form = sign_params(
        {
            'appkey': app_key,
            'auth_code': auth_code,
            'local_id': '0',
            'ts': int(time.time()),
        },
        appsec,
    )
    resp = requests.post(
        _QRCODE_POLL_URL,
        data=form,
        headers=_DEFAULT_HEADERS,
        timeout=timeout,
    )
    resp.raise_for_status()
    payload = resp.json()
    code = payload.get('code')
    message = payload.get('message') or ''

    if code == 0:
        login_info = build_login_info(payload.get('data') or {}, platform='BiliTV')
        return 'success', login_info, None
    if code == 86039:
        return 'waiting', None, '二维码尚未确认'
    if code == 86090:
        return 'waiting', None, '二维码已扫描，请在手机端确认'
    if code == 86038:
        return 'expired', None, '二维码已失效'
    return 'failed', None, f'B站扫码确认失败(code={code}): {message}'


def renew_cookie_file(cookie_path: str, timeout: float = 20.0) -> Tuple[bool, str]:
    """纯 Python 刷新 cookies.json 内的 B 站 OAuth token 与 cookie。

    返回 ``(是否成功, 消息)``。
    """
    if not cookie_path or not os.path.isfile(cookie_path):
        return False, '未配置有效的 cookie 文件,需重新扫码登录'

    lock = _get_file_lock(cookie_path)
    with lock:
        try:
            with open(cookie_path, encoding='utf-8') as f:
                current = json.load(f)
        except Exception as exc:
            return False, f'读取 cookie 文件失败: {exc}'

        if not isinstance(current, dict):
            return False, 'cookie 文件内容不是有效的 JSON 对象'

        token_info = current.get('token_info')
        if not isinstance(token_info, dict):
            return False, 'cookie 文件缺少 token_info,需重新扫码登录'

        access_token = token_info.get('access_token')
        refresh_token = token_info.get('refresh_token')
        if not access_token or not refresh_token:
            return False, 'cookie 文件缺少 access_token 或 refresh_token,需重新扫码登录'

        platform = current.get('platform')
        try:
            app_key, appsec = resolve_keypair(platform)
        except ValueError as exc:
            return False, str(exc)

        form = sign_params(
            {
                'access_key': access_token,
                'actionKey': 'appkey',
                'appkey': app_key,
                'refresh_token': refresh_token,
                'ts': int(time.time()),
            },
            appsec,
        )

        try:
            resp = requests.post(
                _REFRESH_TOKEN_URL,
                data=form,
                headers=_DEFAULT_HEADERS,
                timeout=timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
        except requests.Timeout:
            return False, '刷新 B 站 token 请求超时'
        except Exception as exc:
            return False, f'调用 B 站刷新 token 接口失败: {exc}'

        code = payload.get('code')
        if code != 0:
            msg = payload.get('message') or ''
            return False, f'B站刷新 token 失败(code={code}): {msg}'

        try:
            new_info = build_login_info(
                payload.get('data') or {},
                platform=platform,
                fallback_sso=current.get('sso'),
            )
            _write_login_info_unlocked(cookie_path, new_info)
        except Exception as exc:
            return False, f'解析或写入刷新后的 cookie 文件失败: {exc}'

        return True, 'ok'
