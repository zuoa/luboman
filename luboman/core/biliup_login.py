"""B 站扫码登录会话管理（纯 Python 调 TV OAuth 接口，不依赖外部 biliup 二进制）。

流程：
1. 调用 B 站 ``/x/passport-tv-login/qrcode/auth_code`` 获取二维码 URL 与 ``auth_code``；
2. 立即把 ``qrcode_url`` 交给前端渲染二维码，后台线程每秒轮询
   ``/x/passport-tv-login/qrcode/poll``；
3. 扫码确认后按与 ``biliup-rs`` 完全兼容的 ``cookies.json`` 结构原子落盘，供
   ``biliup -u <cookie> upload`` 与站内登录态检测直接使用。
"""

import logging
import os
import re
import threading
import time
import uuid
from typing import Optional

import requests

from luboman.config import config
from luboman.core.bili_credential import (
    poll_tv_qrcode,
    request_tv_qrcode,
    save_login_info,
)

logger = logging.getLogger('luboman')

# B 站二维码有效期约 180s；会话最长存活时间留足缓冲，超时由 manager 清理。
_SESSION_MAX_AGE = 240
_POLL_INTERVAL_SECONDS = 2.0
_MAX_CONSECUTIVE_POLL_ERRORS = 5


def _safe_filename_part(value: Optional[str]) -> str:
    value = (value or '').strip()
    if not value:
        return 'bili'
    value = re.sub(r'[^A-Za-z0-9_.-]+', '-', value)
    return value.strip('.-') or 'bili'


def cookie_base_dir() -> str:
    base_dir = config.get('biliup_cookie_dir')
    if not base_dir:
        base_dir = (
            '/data/biliup-cookies'
            if os.path.exists('/.dockerenv')
            else os.path.join(os.getcwd(), 'data', 'biliup-cookies')
        )
    return os.path.realpath(os.path.abspath(os.path.expanduser(base_dir)))


def default_cookie_path(
    label: Optional[str] = None,
    unique_id: Optional[str] = None,
) -> str:
    base_dir = cookie_base_dir()
    suffix = (unique_id or uuid.uuid4().hex)[:8]
    filename = (
        f"{_safe_filename_part(label)}-"
        f"{time.strftime('%Y%m%d-%H%M%S')}-{suffix}.json"
    )
    return os.path.join(base_dir, filename)


def resolve_cookie_path(
    cookie_path: Optional[str] = None,
    label: Optional[str] = None,
    unique_id: Optional[str] = None,
) -> str:
    base_dir = cookie_base_dir()
    if not cookie_path:
        return default_cookie_path(label, unique_id)

    expanded_path = os.path.expanduser(cookie_path.strip())
    if not expanded_path:
        return default_cookie_path(label, unique_id)

    if not os.path.isabs(expanded_path):
        expanded_path = os.path.join(base_dir, expanded_path)

    candidate = os.path.realpath(os.path.abspath(expanded_path))
    try:
        in_base_dir = os.path.commonpath([base_dir, candidate]) == base_dir
    except ValueError:
        in_base_dir = False

    if not in_base_dir:
        raise ValueError(f'biliup cookies path must be under {base_dir}')

    if os.path.basename(candidate) in {'', '.', '..'}:
        raise ValueError('biliup cookies path must be a file path')

    return candidate


class BiliupLoginSession:
    # status: created → waiting → success / failed / stopped / expired
    def __init__(
        self,
        cookie_path: Optional[str] = None,
        label: Optional[str] = None,
    ):
        self.session_id = uuid.uuid4().hex
        self.cookie_path = resolve_cookie_path(cookie_path, label, self.session_id)
        self.created_at = time.time()
        self.updated_at = self.created_at
        self.status = 'created'
        self.qrcode_url: Optional[str] = None
        self.error_message: Optional[str] = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._worker = None

    def start(self):
        with self._lock:
            if self.status != 'created':
                return
            self.updated_at = time.time()
        logger.info('启动 B 站扫码登录会话 %s，cookie -> %s', self.session_id, self.cookie_path)

        try:
            os.makedirs(os.path.dirname(self.cookie_path), exist_ok=True)
        except Exception as exc:
            self._fail(f'创建 cookie 目录失败: {exc}')
            self._ready_event.set()
            return

        self._worker = threading.Thread(
            target=self._run,
            name=f'biliup-login-{self.session_id}',
            daemon=True,
        )
        self._worker.start()

    def wait_for_qrcode(self, timeout: float = 30.0):
        """阻塞等待二维码就绪（status 离开 created），供 start_session 同步返回。"""
        if not self._ready_event.wait(timeout=timeout):
            with self._lock:
                if self.status == 'created':
                    self.status = 'failed'
                    self.error_message = '获取二维码超时'
                    self.updated_at = time.time()
            self._stop_event.set()

    def _run(self):
        try:
            qr = request_tv_qrcode(timeout=15.0)
            auth_code = qr['auth_code']
            with self._lock:
                if self.status != 'created' or self._stop_event.is_set():
                    self._ready_event.set()
                    return
                self.qrcode_url = qr['url']
                self.status = 'waiting'
                self.updated_at = time.time()
            self._ready_event.set()

            self._poll_loop(auth_code)
        except Exception as exc:
            logger.exception('B 站扫码登录会话异常')
            self._fail_if_active(f'B站扫码登录失败: {exc}')
            self._ready_event.set()

    def _poll_loop(self, auth_code: str):
        deadline = self.created_at + _SESSION_MAX_AGE
        consecutive_errors = 0

        while not self._stop_event.is_set():
            if time.time() > deadline:
                self._expire_if_active('扫码登录超时(二维码可能已过期)')
                return

            if self._stop_event.wait(timeout=_POLL_INTERVAL_SECONDS):
                return

            if time.time() > deadline:
                self._expire_if_active('扫码登录超时(二维码可能已过期)')
                return

            try:
                state, login_info, message = poll_tv_qrcode(auth_code, timeout=15.0)
                consecutive_errors = 0
            except requests.RequestException as exc:
                consecutive_errors += 1
                logger.warning(
                    'B 站扫码轮询网络异常(%d/%d): %s',
                    consecutive_errors,
                    _MAX_CONSECUTIVE_POLL_ERRORS,
                    exc,
                )
                if consecutive_errors >= _MAX_CONSECUTIVE_POLL_ERRORS:
                    self._fail_if_active(f'轮询 B 站扫码状态连续失败: {exc}')
                    return
                continue
            except Exception as exc:
                self._fail_if_active(f'解析 B 站扫码响应失败: {exc}')
                return

            if state == 'waiting':
                continue
            if state == 'expired':
                self._expire_if_active(message or '二维码已失效')
                return
            if state == 'failed':
                self._fail_if_active(message or 'B站扫码登录失败')
                return

            if state == 'success' and login_info is not None:
                try:
                    save_login_info(self.cookie_path, login_info)
                except Exception as exc:
                    self._fail_if_active(f'保存 cookie 文件失败: {exc}')
                    return

                with self._lock:
                    if self.status in ('created', 'waiting'):
                        self.status = 'success'
                        self.updated_at = time.time()
                logger.info('B 站扫码登录成功，cookie -> %s', self.cookie_path)
                return

    def _fail(self, message: str):
        logger.error(message)
        with self._lock:
            self.status = 'failed'
            self.error_message = message
            self.updated_at = time.time()

    def _fail_if_active(self, message: str):
        logger.error(message)
        with self._lock:
            if self.status in ('created', 'waiting'):
                self.status = 'failed'
                self.error_message = message
                self.updated_at = time.time()

    def _expire_if_active(self, message: str):
        logger.info('B 站扫码登录会话 %s 过期: %s', self.session_id, message)
        with self._lock:
            if self.status in ('created', 'waiting'):
                self.status = 'expired'
                self.error_message = message
                self.updated_at = time.time()

    def stop(self, status: str = 'stopped'):
        with self._lock:
            if self.status not in ('created', 'waiting'):
                return
            self.status = status
            self.updated_at = time.time()
        self._stop_event.set()
        self._ready_event.set()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                'session_id': self.session_id,
                'cookie_path': self.cookie_path,
                'status': self.status,
                'qrcode_url': self.qrcode_url,
                'error_message': self.error_message,
                'created_at': self.created_at,
                'updated_at': self.updated_at,
            }


class BiliupLoginManager:
    def __init__(self, max_age_seconds: int = _SESSION_MAX_AGE):
        self._sessions: dict = {}
        self._lock = threading.Lock()
        self.max_age_seconds = max_age_seconds

    def _schedule_cleanup(self):
        timer = threading.Timer(self.max_age_seconds, self.cleanup)
        timer.daemon = True
        timer.start()

    def start_session(
        self,
        cookie_path: Optional[str] = None,
        label: Optional[str] = None,
    ):
        self.cleanup()
        session = BiliupLoginSession(cookie_path, label)
        with self._lock:
            self._sessions[session.session_id] = session
        session.start()
        # 同步等二维码就绪再返回，前端即可直接拿到 status=waiting + qrcode_url
        # （前端 useEffect 仅在 waiting 时轮询）。
        session.wait_for_qrcode(timeout=30)
        self._schedule_cleanup()
        return session.snapshot()

    def get_session(self, session_id: str) -> BiliupLoginSession:
        with self._lock:
            session = self._sessions.get(session_id)
        if not session:
            raise ValueError('biliup login session not found')
        return session

    def snapshot(self, session_id: str, since: Optional[int] = None):
        return self.get_session(session_id).snapshot()

    def stop_session(self, session_id: str):
        session = self.get_session(session_id)
        session.stop()
        return session.snapshot()

    def cleanup(self, max_age_seconds: Optional[int] = None):
        max_age_seconds = max_age_seconds or self.max_age_seconds
        now = time.time()
        sessions_to_expire = []
        with self._lock:
            for session in list(self._sessions.values()):
                if session.status in ('created', 'waiting'):
                    if now - session.created_at > max_age_seconds:
                        sessions_to_expire.append(session)
                    continue
                if now - session.updated_at > max_age_seconds:
                    self._sessions.pop(session.session_id, None)

        for session in sessions_to_expire:
            session.stop(status='expired')


biliup_login_manager = BiliupLoginManager()
