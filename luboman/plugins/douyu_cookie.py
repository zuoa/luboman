"""斗鱼 Web Cookie 解析、校验与 passport safeAuth 自动续期（移植自 biliup）。

参考 biliup:
- crates/biliup/src/downloader/live/douyu_cookie.rs
- crates/biliup/src/downloader/live/douyu_refresh.rs

支持两种导入格式：
1. 浏览器请求头字符串（`Cookie: acf_uid=...; acf_auth=...` 或 `acf_uid=...; ...`）
2. 浏览器扩展导出的 JSON 数组（如 EditThisCookie V3，自动分离 `.douyu.com` 与
   `passport.douyu.com` 作用域，避免将长期票据 `LTP0` 发送给普通网页接口）
"""

from __future__ import annotations

from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from http.cookies import SimpleCookie
import json
import logging
import re
import time
from typing import Dict, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests

logger = logging.getLogger("luboman")

DOUYU_WEB_DOMAIN = "www.douyu.com"
DOUYU_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

SAFE_AUTH_URL = "https://passport.douyu.com/lapi/passport/iframe/safeAuth"
PROBE_URL = "https://www.douyu.com/wgapi/livenc/liveweb/follow/top3"

REQUIRED_REFRESH_KEYS = (
    "acf_uid",
    "acf_auth",
    "acf_stk",
    "acf_ltkid",
    "acf_biz",
    "acf_ct",
)
DEVICE_KEYS = ("dy_did", "acf_did", "acf_devid")
MAX_REDIRECTS = 8
MAX_BODY_BYTES = 128 * 1024

# RFC 6265 cookie-name token 字符集
_VALID_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+\-.^_`|~]+$")
_VALID_UID_RE = re.compile(r"^[1-9][0-9]*$")


class DouyuCookieError(ValueError):
    """安全可展示/可落日志的 Cookie 错误（不回显敏感凭证）。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    @property
    def is_login_invalid(self) -> bool:
        return self.code in ("login_invalid", "account_mismatch")


@dataclass
class DouyuCookieInput:
    cookie: str
    ltp0: Optional[str] = None
    dy_did: Optional[str] = None
    account_id: Optional[str] = None

    @classmethod
    def parse(cls, raw_input: str) -> "DouyuCookieInput":
        web, passport = parse_cookie_scopes(raw_input)
        web_ticket = web.pop("LTP0", None) or None
        passport_ticket = passport.get("LTP0") or None
        if web_ticket and passport_ticket and web_ticket != passport_ticket:
            raise DouyuCookieError("invalid_cookie", "斗鱼 Cookie 格式错误或包含冲突字段")

        if passport_ticket:
            dy_did = (passport.get("dy_did") or None) or (web.get("dy_did") or None)
        else:
            dy_did = web.get("dy_did") or None

        account_id = web.get("acf_uid") or None
        if account_id is not None and not is_account_id(account_id):
            raise DouyuCookieError("invalid_cookie", "斗鱼 Cookie 中的 acf_uid 格式无效")

        return cls(
            cookie=format_cookie_header(web),
            ltp0=passport_ticket or web_ticket,
            dy_did=dy_did,
            account_id=account_id,
        )


@dataclass
class DouyuCookieRefreshResult:
    cookie: str
    ltp0: str
    dy_did: str
    account_id: str
    updated_fields: int


def is_account_id(uid: Optional[str]) -> bool:
    return bool(uid and _VALID_UID_RE.match(uid))


def _insert_cookie(pairs: Dict[str, str], name: str, value: str) -> None:
    if (
        not name
        or not _VALID_NAME_RE.match(name)
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch == ";" for ch in value)
    ):
        raise DouyuCookieError("invalid_cookie", "斗鱼 Cookie 包含无效的名称或值")
    if name in pairs and pairs[name] != value:
        raise DouyuCookieError(
            "invalid_cookie",
            "斗鱼 Cookie 存在冲突的同名字段，请重新导出同一账号的 Cookie",
        )
    pairs[name] = value


def parse_cookie_scopes(raw_input: str) -> Tuple[Dict[str, str], Dict[str, str]]:
    """解析 Cookie 字符串或浏览器导出的 JSON 数组，返回 (web_pairs, passport_pairs)。"""
    text = (raw_input or "").strip()
    pairs: Dict[str, str] = {}
    passport: Dict[str, str] = {}
    if not text:
        return pairs, passport

    if text.startswith("["):
        try:
            items = json.loads(text)
        except Exception:
            raise DouyuCookieError(
                "invalid_cookie",
                "斗鱼 Cookie JSON 格式错误，需要 name/value 数组",
            )
        if not isinstance(items, list):
            raise DouyuCookieError(
                "invalid_cookie",
                "斗鱼 Cookie JSON 格式错误，需要 name/value 数组",
            )
        for item in items:
            if not isinstance(item, dict) or "name" not in item or "value" not in item:
                raise DouyuCookieError(
                    "invalid_cookie",
                    "斗鱼 Cookie JSON 格式错误，需要 name/value 数组",
                )
            name = str(item["name"])
            value = str(item["value"])
            domain = item.get("domain")
            norm_domain = str(domain).lstrip(".").lower() if domain is not None else None
            if norm_domain == "passport.douyu.com":
                if name in ("LTP0", "dy_did"):
                    _insert_cookie(passport, name, value)
            elif norm_domain in (None, DOUYU_WEB_DOMAIN, "douyu.com"):
                _insert_cookie(pairs, name, value)
    else:
        if text[:7].lower() == "cookie:":
            text = text[7:].strip()
        for part in text.split(";"):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                raise DouyuCookieError(
                    "invalid_cookie",
                    "斗鱼 Cookie 格式错误，需要 name=value",
                )
            name, value = part.split("=", 1)
            _insert_cookie(pairs, name.strip(), value.strip())

    return pairs, passport


def format_cookie_header(pairs: Dict[str, str]) -> str:
    header = "; ".join(f"{name}={pairs[name]}" for name in sorted(pairs))
    if any(ch in ("\r", "\n") for ch in header):
        raise DouyuCookieError("invalid_cookie", "斗鱼 Cookie 含有无效的请求头字符")
    return header


def normalize_cookie_header(raw_input: str) -> str:
    """规范化为网页 Cookie 请求头，并剔除 passport 专用的 LTP0。"""
    pairs, _ = parse_cookie_scopes(raw_input)
    pairs.pop("LTP0", None)
    return format_cookie_header(pairs)


def cookie_value(cookie: Optional[str], name: str) -> Optional[str]:
    if not cookie:
        return None
    for part in cookie.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k.strip() == name and v.strip():
            return v.strip()
    return None


def web_playback_cookie_header(cookie: Optional[str]) -> str:
    """只保留斗鱼网页播放接口所需的登录字段（acf_* 与 dy_did）。

    浏览器完整导出的 Cookie 往往带有 PHPSESSID、统计跟踪等无关字段，
    直接发给 getH5PlayV1 可能导致 403 并被迫降级到 App 接口。
    """
    if not cookie:
        return ""
    kept = []
    for part in cookie.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, _ = part.split("=", 1)
        name = name.strip()
        if name.startswith("acf_") or name == "dy_did":
            kept.append(part)
    return "; ".join(kept)


def build_app_cookie_header(user_cookie: Optional[str], device_id: str) -> str:
    """App 签名与 User-Device 必须使用同一个 acf_did。"""
    parts = [
        part.strip()
        for part in (user_cookie or "").split(";")
        if part.strip() and not part.strip().startswith("acf_did=")
    ]
    parts.append(f"acf_did={device_id}")
    return "; ".join(parts)


def _check_identity(actual: Optional[str], expected: Optional[str]) -> None:
    if expected is not None and not is_account_id(expected):
        raise DouyuCookieError("invalid_cookie", "斗鱼账号 ID 格式无效")
    if actual is not None and expected is not None and actual != expected:
        raise DouyuCookieError(
            "account_mismatch",
            "斗鱼续期账号与当前账号不一致，请重新导出同一账号的凭据",
        )


def _check_exchange_url(url: str, mock_origin: Optional[str] = None) -> None:
    parsed = urlparse(url)
    if mock_origin:
        mock = urlparse(mock_origin)
        if (
            parsed.scheme == mock.scheme
            and parsed.netloc == mock.netloc
            and parsed.path in ("/api/passport/login", "/lapi/passport/iframe/safeAuth")
            and not parsed.username
            and not parsed.password
        ):
            return
    if (
        parsed.scheme != "https"
        or parsed.port is not None
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise DouyuCookieError("unsafe_redirect", "斗鱼续期接口返回了不安全的跳转地址")
    host = (parsed.hostname or "").lower()
    if not (
        (host == "passport.douyu.com" and parsed.path == "/lapi/passport/iframe/safeAuth")
        or (host in ("www.douyu.com", "douyu.com") and parsed.path == "/api/passport/login")
    ):
        raise DouyuCookieError("unsafe_redirect", "斗鱼续期接口返回了不安全的跳转地址")


def _is_web_host(url: str, mock_origin: Optional[str] = None) -> bool:
    parsed = urlparse(url)
    if mock_origin:
        mock = urlparse(mock_origin)
        if parsed.scheme == mock.scheme and parsed.netloc == mock.netloc:
            return parsed.path == "/api/passport/login"
    return (parsed.hostname or "").lower() in ("www.douyu.com", "douyu.com")


def _get_set_cookie_headers(resp: requests.Response) -> list[str]:
    raw = getattr(resp, "raw", None)
    headers = getattr(raw, "headers", None) if raw is not None else None
    if headers is not None and hasattr(headers, "getlist"):
        return list(headers.getlist("Set-Cookie"))
    val = resp.headers.get("Set-Cookie")
    return [val] if val else []


def _collect_set_cookies(
    resp: requests.Response,
    origin_url: str,
    passport: Dict[str, str],
    web: Dict[str, str],
    mock_origin: Optional[str] = None,
) -> None:
    origin_host = (urlparse(origin_url).hostname or "").lower()
    is_web = _is_web_host(origin_url, mock_origin=mock_origin)

    for raw_header in _get_set_cookie_headers(resp):
        sc = SimpleCookie()
        try:
            sc.load(raw_header)
        except Exception:
            raise DouyuCookieError("protocol", "斗鱼续期接口返回了无法确认的响应，请稍后重试")

        for name, morsel in sc.items():
            value = morsel.value
            domain = (morsel["domain"] or "").strip().lstrip(".").lower()
            if domain and domain != "douyu.com" and domain != origin_host:
                raise DouyuCookieError("protocol", "斗鱼续期接口返回了无法确认的响应，请稍后重试")
            path = (morsel["path"] or "").strip()
            if path and path != "/":
                continue

            if not is_web and name in ("LTP0", "dy_did"):
                target = passport
            elif is_web and (name.startswith("acf_") or name in ("dy_auth", "dy_did")):
                target = web
            else:
                continue

            # 校验键值合法性
            _insert_cookie({}, name, value)

            expired = False
            max_age_str = (morsel["max-age"] or "").strip()
            if max_age_str:
                try:
                    if int(max_age_str) <= 0:
                        expired = True
                except ValueError:
                    pass
            expires_str = (morsel["expires"] or "").strip()
            if not expired and expires_str:
                try:
                    exp_dt = parsedate_to_datetime(expires_str)
                    if exp_dt.timestamp() <= time.time():
                        expired = True
                except Exception:
                    pass

            if not value or expired:
                target.pop(name, None)
            else:
                target[name] = value


def _callback_identity(body_bytes: bytes) -> Optional[str]:
    try:
        text = body_bytes.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    candidates = [
        data.get("uid"),
        data.get("user_id"),
        data.get("id"),
        (data.get("data") or {}).get("uid") if isinstance(data.get("data"), dict) else None,
    ]
    for val in candidates:
        if isinstance(val, int) and not isinstance(val, bool) and val > 0:
            return str(val)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _read_limited_body(resp: requests.Response) -> bytes:
    chunks = []
    total = 0
    for chunk in resp.iter_content(chunk_size=16384):
        if not chunk:
            continue
        total += len(chunk)
        if total > MAX_BODY_BYTES:
            raise DouyuCookieError("protocol", "斗鱼续期接口返回了无法确认的响应，请稍后重试")
        chunks.append(chunk)
    return b"".join(chunks)


def _isolated_get(url: str, cookie_header: str, timeout: int = 20) -> requests.Response:
    """使用独立无 cookie jar 的请求发送，禁止自动跟随跳转。"""
    headers = {
        "User-Agent": DOUYU_USER_AGENT,
        "Referer": "https://www.douyu.com/",
        "Origin": "https://www.douyu.com",
        "Cookie": cookie_header,
    }
    try:
        return requests.get(
            url,
            headers=headers,
            allow_redirects=False,
            stream=True,
            timeout=(10, timeout),
        )
    except requests.RequestException:
        raise DouyuCookieError("network", "斗鱼登录接口网络请求失败，请稍后重试")


def validate_douyu_cookie(
    raw_input: str,
    expected_account_id: Optional[str] = None,
    probe_url: str = PROBE_URL,
) -> Optional[str]:
    """校验斗鱼 Web Cookie 是否处于有效登录状态。

    调用需要登录态的 follow/top3 接口并严格验证 `error == 0`。
    有效返回 `account_id`（`acf_uid`），无效/未登录返回 None。
    格式错误或网络/协议异常抛出 DouyuCookieError。
    """
    parsed = DouyuCookieInput.parse(raw_input)
    uid = parsed.account_id
    if not uid or not cookie_value(parsed.cookie, "acf_auth"):
        return None
    _check_identity(uid, expected_account_id)

    resp = _isolated_get(probe_url, parsed.cookie)
    try:
        if resp.status_code != 200:
            raise DouyuCookieError("http", "斗鱼校验接口暂时不可用，请稍后重试")
        body = _read_limited_body(resp)
    finally:
        resp.close()

    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        raise DouyuCookieError("protocol", "斗鱼校验接口返回了无法确认的响应，请稍后重试")

    if not isinstance(payload, dict) or not isinstance(payload.get("error"), int):
        raise DouyuCookieError("protocol", "斗鱼校验接口返回了无法确认的响应，请稍后重试")

    if payload["error"] != 0:
        return None
    return uid


def refresh_douyu_cookie(
    current_cookie: str,
    ltp0: Optional[str] = None,
    dy_did: Optional[str] = None,
    expected_account_id: Optional[str] = None,
    safe_auth_url: str = SAFE_AUTH_URL,
    probe_url: str = PROBE_URL,
    mock_origin: Optional[str] = None,
) -> DouyuCookieRefreshResult:
    """使用 passport 长期凭据（LTP0 + dy_did）通过 safeAuth 换取全新 Web 登录 Cookie。"""
    current = DouyuCookieInput.parse(current_cookie)
    eff_ltp0 = (ltp0 or "").strip() or (current.ltp0 or "")
    eff_did = (dy_did or "").strip() or (current.dy_did or "")
    if not eff_ltp0 or not eff_did:
        raise DouyuCookieError(
            "missing_credential",
            "自动续期需要同一次登录取得的 LTP0 和 dy_did",
        )

    passport: Dict[str, str] = {}
    _insert_cookie(passport, "LTP0", eff_ltp0)
    _insert_cookie(passport, "dy_did", eff_did)

    _check_identity(current.account_id, expected_account_id)
    expected = expected_account_id or current.account_id

    ts_ms = str(int(time.time() * 1000))
    sep = "&" if "?" in safe_auth_url else "?"
    url = f"{safe_auth_url}{sep}client_id=1&t={ts_ms}&_={ts_ms}&callback=cb"

    fresh: Dict[str, str] = {}
    final_body: Optional[bytes] = None

    for _ in range(MAX_REDIRECTS):
        _check_exchange_url(url, mock_origin=mock_origin)
        req_cookies = dict(passport)
        if _is_web_host(url, mock_origin=mock_origin):
            for k, v in fresh.items():
                if k != "dy_did":
                    req_cookies[k] = v

        resp = _isolated_get(url, format_cookie_header(req_cookies))
        try:
            status = resp.status_code
            _collect_set_cookies(resp, url, passport, fresh, mock_origin=mock_origin)
            if 300 <= status < 400:
                location = resp.headers.get("Location")
                if not location:
                    raise DouyuCookieError("protocol", "斗鱼续期接口返回了无法确认的响应，请稍后重试")
                next_url = urljoin(url, location)
                _check_exchange_url(next_url, mock_origin=mock_origin)
                url = next_url
                continue
            if status != 200:
                raise DouyuCookieError("http", "斗鱼续期接口暂时不可用，请稍后重试")
            final_body = _read_limited_body(resp)
            break
        finally:
            resp.close()

    if final_body is None:
        raise DouyuCookieError("protocol", "斗鱼续期接口返回了无法确认的响应，请稍后重试")

    if any(not fresh.get(key) for key in REQUIRED_REFRESH_KEYS):
        raise DouyuCookieError("login_invalid", "斗鱼登录凭据已失效，请重新登录并更新 Cookie")

    uid = fresh["acf_uid"]
    if not is_account_id(uid):
        raise DouyuCookieError("protocol", "斗鱼续期接口返回了无法确认的响应，请稍后重试")
    _check_identity(uid, expected)

    cb_uid = _callback_identity(final_body)
    if cb_uid is not None:
        _check_identity(cb_uid, uid)

    web_pairs, _ = parse_cookie_scopes(current.cookie)
    preserve_devices = any(web_pairs.get(k) for k in DEVICE_KEYS)
    updated_fields = len(fresh)
    for k, v in fresh.items():
        if preserve_devices and k in DEVICE_KEYS:
            continue
        web_pairs[k] = v

    new_ltp0 = passport.pop("LTP0", "")
    new_did = passport.pop("dy_did", "")
    if not new_ltp0 or not new_did:
        raise DouyuCookieError("login_invalid", "斗鱼登录凭据已失效，请重新登录并更新 Cookie")
    if not preserve_devices and "dy_did" not in web_pairs:
        web_pairs["dy_did"] = new_did
    web_pairs.pop("LTP0", None)

    new_header = format_cookie_header(web_pairs)
    validated_uid = validate_douyu_cookie(new_header, expected_account_id=uid, probe_url=probe_url)
    if validated_uid is None:
        raise DouyuCookieError("login_invalid", "斗鱼登录凭据已失效，请重新登录并更新 Cookie")

    return DouyuCookieRefreshResult(
        cookie=new_header,
        ltp0=new_ltp0,
        dy_did=new_did,
        account_id=uid,
        updated_fields=updated_fields,
    )


def maybe_auto_refresh_douyu_cookie(config_obj, force: bool = False) -> Optional[DouyuCookieRefreshResult]:
    """按 3 天周期检查并自动续期全局配置中的斗鱼 Cookie。

    - 未配置 cookie 或关闭 `douyu_auto_refresh`（且非手动 force）时直接跳过；
    - 缺少 LTP0 / dy_did 时跳过；
    - 续期成功后自动通过 `config_obj.set_persistent` 写回最新凭据。
    """
    raw_cookie = (config_obj.get("douyu_cookie") or "").strip()
    if not raw_cookie:
        return None

    if not force:
        auto_val = config_obj.get("douyu_auto_refresh", "true")
        if isinstance(auto_val, str) and auto_val.strip().lower() in ("0", "false", "no", "off"):
            return None
        elif not auto_val:
            return None

        last_ts = 0
        try:
            last_ts = int(float(config_obj.get("douyu_cookie_refreshed_at") or 0))
        except (TypeError, ValueError):
            last_ts = 0
        # 3 天周期（与 biliup 保持一致）
        if last_ts and (time.time() - last_ts) < 3 * 86400:
            return None

    ltp0 = (config_obj.get("douyu_ltp0") or "").strip()
    dy_did = (config_obj.get("douyu_refresh_device_id") or "").strip()
    parsed = DouyuCookieInput.parse(raw_cookie)
    eff_ltp0 = ltp0 or parsed.ltp0
    eff_did = dy_did or parsed.dy_did
    if not eff_ltp0 or not eff_did:
        if force:
            raise DouyuCookieError(
                "missing_credential",
                "缺少续期凭据：请填写 LTP0 与 dy_did，或粘贴包含 passport.douyu.com 的完整 JSON Cookie 导出",
            )
        return None

    result = refresh_douyu_cookie(raw_cookie, ltp0=eff_ltp0, dy_did=eff_did)
    config_obj.set_persistent("douyu_cookie", result.cookie)
    config_obj.set_persistent("douyu_ltp0", result.ltp0)
    config_obj.set_persistent("douyu_refresh_device_id", result.dy_did)
    config_obj.set_persistent("douyu_cookie_refreshed_at", str(int(time.time())))
    logger.info(
        "斗鱼登录 Cookie 续期成功: account_id=%s, updated_fields=%d",
        result.account_id,
        result.updated_fields,
    )
    return result
