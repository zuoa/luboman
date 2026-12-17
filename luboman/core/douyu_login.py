"""斗鱼扫码登录会话管理（纯 requests 轮询，无子进程/浏览器）。

流程对齐斗鱼官网 passport 登录页（app-all.js / douyu-did.js）：
1. GET  passport.douyu.com/lapi/did/api/get?client_id=1&callback=cb
   获取官方设备标识 dy_did 并写入会话 Cookie；
2. POST passport.douyu.com/scan/generateCode (client_id=1, isMultiAccount=0)
   拿到 data.code 与扫码落地页 data.url（前端渲染为二维码）；
3. 每 1.5s 轮询 GET passport.douyu.com/japi/scan/auth?time=<ms>&code=<code>：
   - error == -2：等待扫码（waiting）
   - error ==  1：已扫码待确认（scanned）
   - error == -1：二维码已过期（expired）
   - error ==  0：确认成功，拿到 data.url 回调地址；
4. GET data.url（附加 JSONP callback=appClient_json_callback）完成登录态换取，
   从 passport.douyu.com 捕获长期续期票据 LTP0 + dy_did，并结合
   douyu_cookie.refresh_douyu_cookie / validate_douyu_cookie 校验并获取完整的
   www.douyu.com 登录 Cookie（acf_*），一并持久化到 GlobalConfig。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from typing import Dict, Optional, Tuple
from urllib.parse import urlencode, urljoin, urlparse, parse_qsl, urlunparse

import requests

from luboman.config import config
from luboman.plugins.douyu_cookie import (
    DOUYU_USER_AGENT,
    REQUIRED_REFRESH_KEYS,
    DouyuCookieError,
    format_cookie_header,
    refresh_douyu_cookie,
    validate_douyu_cookie,
)

logger = logging.getLogger('luboman')

# 二维码默认有效期 300s，留一点缓冲由 manager 清理
_SESSION_MAX_AGE = 300
_POLL_INTERVAL = 1.5

_PASSPORT_ORIGIN = 'https://passport.douyu.com'
_LOGIN_REFERER = (
    'https://passport.douyu.com/member/login'
    '?lang=cn&state=https%3A%2F%2Fwww.douyu.com%2F&client_id=1'
)
_DID_URL = f'{_PASSPORT_ORIGIN}/lapi/did/api/get'
_GENERATE_CODE_URL = f'{_PASSPORT_ORIGIN}/scan/generateCode'
_CHECK_SCAN_URL = f'{_PASSPORT_ORIGIN}/japi/scan/auth'
_DELETE_CODE_URL = f'{_PASSPORT_ORIGIN}/scan/deleteCode'
_CLIENT_ID = '1'

_ACTIVE_STATUSES = ('created', 'waiting', 'scanned')


class DouyuLoginError(RuntimeError):
    """斗鱼扫码登录流程中的可展示错误。"""


def _parse_jsonp_object(text: str) -> Optional[dict]:
    """解析纯 JSON 或 JSONP（如 cb({...})）中的顶层对象。"""
    raw = (text or '').strip()
    if not raw:
        return None
    start = raw.find('{')
    end = raw.rfind('}')
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        obj = json.loads(raw[start:end + 1])
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _normalize_callback_url(raw_url: str, allow_any_host: bool = False) -> str:
    """规范化并校验扫码成功回调地址，防止异常跳转。"""
    url = (raw_url or '').strip()
    if not url:
        raise DouyuLoginError('扫码成功但未返回登录回调地址')
    if url.startswith('//'):
        url = 'https:' + url
    elif url.startswith('/'):
        url = urljoin(_PASSPORT_ORIGIN + '/', url)

    parsed = urlparse(url)
    if not allow_any_host:
        host = (parsed.hostname or '').lower()
        if parsed.scheme != 'https' or not (
            host == 'douyu.com' or host.endswith('.douyu.com')
        ):
            raise DouyuLoginError('斗鱼登录回调地址域名异常')

    query = parse_qsl(parsed.query, keep_blank_values=True)
    if not any(k == 'callback' for k, _ in query):
        query.append(('callback', 'appClient_json_callback'))
    return urlunparse(parsed._replace(query=urlencode(query)))


def _extract_session_cookies(
    jar: requests.cookies.RequestsCookieJar,
    fallback_did: str,
) -> Tuple[Dict[str, str], Optional[str], str]:
    """从 requests CookieJar 按作用域拆分出 (web_pairs, ltp0, dy_did)。"""
    web_pairs: Dict[str, str] = {}
    passport_ltp0: Optional[str] = None
    any_ltp0: Optional[str] = None
    passport_did: Optional[str] = None
    web_did: Optional[str] = None

    for cookie in jar:
        name = (cookie.name or '').strip()
        value = (cookie.value or '').strip()
        if not name or not value:
            continue
        domain = (cookie.domain or '').lstrip('.').lower()
        if domain == 'passport.douyu.com':
            if name == 'LTP0':
                passport_ltp0 = value
            elif name == 'dy_did':
                passport_did = value
        elif domain in ('douyu.com', 'www.douyu.com'):
            if name == 'LTP0':
                any_ltp0 = value
            elif name == 'dy_did':
                web_did = value
                web_pairs[name] = value
            elif name.startswith('acf_') or name == 'dy_auth':
                web_pairs[name] = value
        elif domain.endswith('.douyu.com'):
            if name == 'LTP0' and not any_ltp0:
                any_ltp0 = value

    ltp0 = passport_ltp0 or any_ltp0
    dy_did = passport_did or web_did or fallback_did
    if dy_did and 'dy_did' not in web_pairs:
        web_pairs['dy_did'] = dy_did
    web_pairs.pop('LTP0', None)
    return web_pairs, ltp0, dy_did


class DouyuLoginSession:
    # status: created -> waiting -> scanned -> success / failed / stopped / expired
    def __init__(self):
        self.session_id = uuid.uuid4().hex
        self.created_at = time.time()
        self.updated_at = self.created_at
        self.status = 'created'
        self.qrcode_url: Optional[str] = None
        self.account_id: Optional[str] = None
        self.has_ltp0: bool = False
        self.error_message: Optional[str] = None
        self._lock = threading.Lock()
        self._worker: Optional[threading.Thread] = None
        self._stop_flag = False
        self._qr_code: Optional[str] = None

    def start(self):
        with self._lock:
            if self.status != 'created':
                return
            self.updated_at = time.time()
        logger.info('启动斗鱼扫码登录会话 %s', self.session_id)
        self._worker = threading.Thread(
            target=self._run,
            name=f'douyu-login-{self.session_id}',
            daemon=True,
        )
        self._worker.start()

    def wait_for_qrcode(self, timeout: float = 30.0):
        """阻塞等待二维码就绪（status 离开 created），供 start_session 同步返回。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if self.status != 'created':
                    return
            time.sleep(0.15)
        with self._lock:
            if self.status == 'created':
                self.status = 'failed'
                self.error_message = '获取斗鱼二维码超时'
                self.updated_at = time.time()

    def _build_http(self) -> requests.Session:
        http = requests.Session()
        http.headers.update({
            'User-Agent': DOUYU_USER_AGENT,
            'Referer': _LOGIN_REFERER,
            'Origin': _PASSPORT_ORIGIN,
        })
        return http

    def _run(self):
        http = self._build_http()
        code: Optional[str] = None
        succeeded = False
        try:
            dy_did = self._fetch_did(http)
            http.cookies.set('dy_did', dy_did, domain='.douyu.com', path='/')

            code, qr_url, expire_seconds = self._generate_code(http)
            with self._lock:
                self._qr_code = code
                self.qrcode_url = qr_url
                if self.status == 'created':
                    self.status = 'waiting'
                    self.updated_at = time.time()

            callback_url = self._poll(http, code, expire_seconds)
            if callback_url is None:
                return  # stopped / expired / failed

            self._exchange_and_persist(http, callback_url, dy_did)
            succeeded = True
        except Exception as exc:
            logger.exception('斗鱼扫码登录异常')
            self._fail_if_active(f'斗鱼扫码登录失败: {exc}')
        finally:
            if code and not succeeded:
                self._delete_code_quietly(http, code)
            http.close()

    def _fetch_did(self, http: requests.Session) -> str:
        """从斗鱼官方 did 接口获取设备标识（失败则退回随机 32 位 hex）。"""
        try:
            resp = http.get(
                _DID_URL,
                params={'client_id': _CLIENT_ID, 'callback': 'cb'},
                timeout=(10, 15),
            )
            payload = _parse_jsonp_object(resp.text)
            did = (
                ((payload or {}).get('data') or {}).get('did')
                if isinstance(payload, dict) and payload.get('error') == 0
                else None
            )
            if isinstance(did, str) and did.strip():
                return did.strip()
        except Exception as exc:
            logger.debug('获取斗鱼 dy_did 失败，改用本地随机设备标识: %s', exc)
        return uuid.uuid4().hex

    def _generate_code(self, http: requests.Session) -> Tuple[str, str, int]:
        resp = http.post(
            _GENERATE_CODE_URL,
            data={'client_id': _CLIENT_ID, 'isMultiAccount': '0'},
            headers={'X-Requested-With': 'XMLHttpRequest'},
            timeout=(10, 20),
        )
        try:
            payload = resp.json()
        except ValueError:
            raise DouyuLoginError(f'获取二维码响应异常（HTTP {resp.status_code}）')

        if resp.status_code != 200 or not isinstance(payload, dict) or payload.get('error') != 0:
            msg = payload.get('msg') if isinstance(payload, dict) else resp.status_code
            raise DouyuLoginError(f'获取斗鱼二维码失败: {msg}')

        data = payload.get('data') or {}
        code = (data.get('code') or '').strip()
        qr_url = (data.get('url') or '').strip()
        try:
            expire_seconds = max(60, int(data.get('expire') or _SESSION_MAX_AGE))
        except (TypeError, ValueError):
            expire_seconds = _SESSION_MAX_AGE

        if not code or not qr_url:
            raise DouyuLoginError('斗鱼二维码响应缺少 code 或 url')
        return code, qr_url, expire_seconds

    def _poll(
        self,
        http: requests.Session,
        code: str,
        expire_seconds: int,
    ) -> Optional[str]:
        deadline = time.time() + min(expire_seconds, _SESSION_MAX_AGE)
        while time.time() < deadline:
            if self._stop_flag:
                return None
            try:
                resp = http.get(
                    _CHECK_SCAN_URL,
                    params={'time': int(time.time() * 1000), 'code': code},
                    headers={'X-Requested-With': 'XMLHttpRequest'},
                    timeout=(10, 20),
                )
                payload = resp.json()
            except (requests.RequestException, ValueError) as exc:
                logger.warning('斗鱼扫码状态轮询失败（%s），%ss 后重试', exc, _POLL_INTERVAL)
                time.sleep(_POLL_INTERVAL)
                continue

            error_code = payload.get('error') if isinstance(payload, dict) else None
            if error_code == 0:
                data = payload.get('data') if isinstance(payload.get('data'), dict) else {}
                callback_url = (data.get('url') or '').strip()
                if callback_url:
                    return callback_url
                self._fail_if_active('扫码确认成功但未返回登录回调地址')
                return None
            if error_code == 1:
                with self._lock:
                    if self.status == 'waiting':
                        self.status = 'scanned'
                        self.updated_at = time.time()
            elif error_code == -1:
                self._expire_if_active('二维码已过期，请点击刷新重新扫码')
                return None
            elif error_code != -2:
                logger.debug('斗鱼扫码轮询返回状态 error=%s msg=%s', error_code, payload.get('msg'))

            time.sleep(_POLL_INTERVAL)

        self._expire_if_active('扫码登录超时，请刷新二维码重试')
        return None

    def _exchange_and_persist(
        self,
        http: requests.Session,
        callback_url: str,
        fallback_did: str,
    ) -> None:
        normalized_url = _normalize_callback_url(callback_url)
        resp = http.get(
            normalized_url,
            allow_redirects=True,
            timeout=(10, 25),
        )
        if resp.status_code != 200:
            raise DouyuLoginError(f'登录态换取失败（HTTP {resp.status_code}）')

        payload = _parse_jsonp_object(resp.text)
        if isinstance(payload, dict) and isinstance(payload.get('error'), int) and payload['error'] != 0:
            raise DouyuLoginError(payload.get('msg') or f'登录回调失败 (error={payload["error"]})')

        web_pairs, ltp0, dy_did = _extract_session_cookies(http.cookies, fallback_did)
        web_header = format_cookie_header(web_pairs) if web_pairs else ''

        final_cookie = ''
        final_ltp0 = ltp0 or ''
        final_did = dy_did or ''
        account_id: Optional[str] = None

        has_all_web_keys = all(web_pairs.get(k) for k in REQUIRED_REFRESH_KEYS)
        has_min_web_keys = bool(web_pairs.get('acf_uid') and web_pairs.get('acf_auth'))
        if has_min_web_keys and web_header:
            try:
                validated_uid = validate_douyu_cookie(web_header)
                if validated_uid:
                    account_id = validated_uid
                    final_cookie = web_header
            except DouyuCookieError as exc:
                logger.debug('扫码直出 Web Cookie 校验未通过，尝试通过 safeAuth 换取: %s', exc)

        # 若扫码回调仅写入了 passport LTP0（或 Web 字段不完整），通过 safeAuth 换齐 Web Cookie
        if (not account_id or not has_all_web_keys) and final_ltp0 and final_did:
            try:
                refreshed = refresh_douyu_cookie(
                    current_cookie=web_header,
                    ltp0=final_ltp0,
                    dy_did=final_did,
                )
                final_cookie = refreshed.cookie
                final_ltp0 = refreshed.ltp0
                final_did = refreshed.dy_did
                account_id = refreshed.account_id
            except DouyuCookieError:
                if not account_id or not final_cookie:
                    raise

        if not account_id or not final_cookie:
            raise DouyuLoginError('扫码成功但未能换取有效的斗鱼登录 Cookie，请重试')

        config.set_persistent('douyu_cookie', final_cookie)
        if final_ltp0:
            config.set_persistent('douyu_ltp0', final_ltp0)
        if final_did:
            config.set_persistent('douyu_refresh_device_id', final_did)
        config.set_persistent('douyu_cookie_refreshed_at', str(int(time.time())))

        with self._lock:
            if self.status in ('waiting', 'scanned'):
                self.account_id = account_id
                self.has_ltp0 = bool(final_ltp0)
                self.status = 'success'
                self.updated_at = time.time()

        logger.info(
            '斗鱼扫码登录成功: account_id=%s, has_ltp0=%s',
            account_id,
            bool(final_ltp0),
        )

    @staticmethod
    def _delete_code_quietly(http: requests.Session, code: str) -> None:
        try:
            http.post(
                _DELETE_CODE_URL,
                data={'code': code},
                headers={'X-Requested-With': 'XMLHttpRequest'},
                timeout=(5, 5),
            )
        except Exception:
            pass

    def _fail_if_active(self, message: str):
        logger.error(message)
        with self._lock:
            if self.status in _ACTIVE_STATUSES:
                self.status = 'failed'
                self.error_message = message
                self.updated_at = time.time()

    def _expire_if_active(self, message: str):
        logger.info('斗鱼扫码登录会话 %s 已过期: %s', self.session_id, message)
        with self._lock:
            if self.status in _ACTIVE_STATUSES:
                self.status = 'expired'
                self.error_message = message
                self.updated_at = time.time()

    def stop(self, status: str = 'stopped'):
        with self._lock:
            if self.status not in _ACTIVE_STATUSES:
                return
            self.status = status
            self.updated_at = time.time()
        self._stop_flag = True

    def snapshot(self) -> dict:
        with self._lock:
            return {
                'session_id': self.session_id,
                'status': self.status,
                'qrcode_url': self.qrcode_url,
                'account_id': self.account_id,
                'has_ltp0': self.has_ltp0,
                'error_message': self.error_message,
                'created_at': self.created_at,
                'updated_at': self.updated_at,
            }


class DouyuLoginManager:
    def __init__(self, max_age_seconds: int = _SESSION_MAX_AGE):
        self._sessions: Dict[str, DouyuLoginSession] = {}
        self._lock = threading.Lock()
        self.max_age_seconds = max_age_seconds

    def _schedule_cleanup(self):
        timer = threading.Timer(self.max_age_seconds, self.cleanup)
        timer.daemon = True
        timer.start()

    def start_session(self) -> dict:
        self.cleanup()
        session = DouyuLoginSession()
        with self._lock:
            self._sessions[session.session_id] = session
        session.start()
        session.wait_for_qrcode(timeout=30)
        self._schedule_cleanup()
        return session.snapshot()

    def get_session(self, session_id: str) -> DouyuLoginSession:
        with self._lock:
            session = self._sessions.get(session_id)
        if not session:
            raise ValueError('douyu login session not found')
        return session

    def snapshot(self, session_id: str, since: Optional[int] = None) -> dict:
        return self.get_session(session_id).snapshot()

    def stop_session(self, session_id: str) -> dict:
        session = self.get_session(session_id)
        session.stop()
        return session.snapshot()

    def cleanup(self, max_age_seconds: Optional[int] = None):
        max_age_seconds = max_age_seconds or self.max_age_seconds
        now = time.time()
        sessions_to_expire = []
        with self._lock:
            for session in list(self._sessions.values()):
                if session.status in _ACTIVE_STATUSES:
                    if now - session.created_at > max_age_seconds:
                        sessions_to_expire.append(session)
                    continue
                if now - session.updated_at > max_age_seconds:
                    self._sessions.pop(session.session_id, None)

        for session in sessions_to_expire:
            session.stop(status='expired')


douyu_login_manager = DouyuLoginManager()
