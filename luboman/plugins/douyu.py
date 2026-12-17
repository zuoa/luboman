"""斗鱼直播插件（参考 biliup 最新实现更新）。

参考 biliup:
- crates/biliup/src/downloader/live/douyu.rs
- crates/biliup/src/downloader/live/douyu_signature.rs
- crates/biliup/src/downloader/live/douyu_cookie.rs
- crates/biliup-cli/src/server/core/downloader/ws_expire.rs

核心能力：
1. 房间号解析：支持 ?rid= 参数、移动端页面 roomInfo.rid 解析与进程级缓存。
2. 主路径网页端取流（getEncryption + getH5PlayV1）：
   - 使用响应头 Date 作为服务端时间戳 tt（容忍容器/本机时钟偏差，避免 error=-9）
   - 携带完整官方参数（ver=Douyu_new, iar=0, ive=0, sov=0, fa=0, hevc 按配置）
   - 自动清洗登录 Cookie，仅透传 acf_* 与 dy_did，避免无关字段触发 403
   - 支持 HEVC（player_1）与混流（is_mixed / mixed_url + mixed_live）选择
3. Android App 接口自动回退（appGetPlayer/stream，Android 8.2.2.0 csign/amd/auth 签名），
   同时支持通过 `douyu_api_mode=app` 显式优先使用 App 接口。
4. 火山直链构造（douyu_force_hs + hs-h5 -> openflv-huos.douyucdn2.cn）。
5. 网宿直链追加 `&expire=0` + HEAD 预检回退，避免每 300s 强制断流。
"""

from __future__ import annotations

import base64
from email.utils import parsedate_to_datetime
import hashlib
import json
import random
import re
import string
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse

import requests

from luboman.config import config
from luboman.core.decorators import PluginTool
from luboman.core.live import LiveBase
from luboman.core.utils import match1
from luboman.plugins import logger
from luboman.plugins.douyu_cookie import (
    DOUYU_USER_AGENT,
    DOUYU_WEB_DOMAIN,
    DouyuCookieError,
    build_app_cookie_header,
    cookie_value,
    normalize_cookie_header,
    web_playback_cookie_header,
)
from luboman.plugins.douyu_signature import (
    DEFAULT_DEVICE_ID as APP_DEFAULT_DEVICE_ID,
    amd as app_amd,
    csign as app_csign,
    header_auth as app_header_auth,
)

DOUYU_WEB_DEVICE_ID = "10000000000000000000000000001501"
DOUYU_MOBILE_DOMAIN = "m.douyu.com"
DOUYU_APP_ORIGIN = "https://playclient.douyucdn.cn"
DOUYU_HUOS_DOMAIN = "openflv-huos.douyucdn2.cn"
DOUYU_HS_CDN = "hs-h5"
DOUYU_P2P_DOMAIN_TCT = "hdltctwk.douyucdn.cn"
DOUYU_P2PSDK_APIS = (
    "https://sdkapiv4.douyucdn.cn",
    "https://sdkapi.douyucdn.cn",
)
WS_EXPIRE_OVERRIDE = "&expire=0"
WS_PROBE_TIMEOUT = 10

_MOBILE_RID_RE = re.compile(r'roomInfo"\s*:\s*\{\s*"rid"\s*:\s*(\d+)')
_REAL_ROOM_ID_CACHE: Dict[str, str] = {}
_REAL_ROOM_ID_LOCK = threading.Lock()


class _DouyuError(Exception):
    pass


class _WebPlayRejected(_DouyuError):
    """明确的业务拒绝（如未开播、版权地域限制、房间号非法等），不应回退。"""


class _WebPlayProtocolError(_DouyuError):
    """网络/HTTP/协议异常，允许自动回退到 App 播放接口。"""


def _cfg_bool(key: str, default: bool = False) -> bool:
    val = config.get(key, default)
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "on")
    return bool(val)


def _cfg_int(key: str, default: int = 0) -> int:
    val = config.get(key, default)
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def room_id_from_mobile_page(page: str) -> Optional[str]:
    match = _MOBILE_RID_RE.search(page or "")
    return match.group(1) if match else None


def extract_avatar_url(room_info: Dict[str, Any]) -> str:
    owner_avatar = (room_info.get("owner_avatar") or "").strip()
    if owner_avatar:
        return owner_avatar
    avatar = room_info.get("avatar")
    if isinstance(avatar, dict):
        for size in ("middle", "big", "small"):
            url = (avatar.get(size) or "").strip()
            if url:
                return url
    elif isinstance(avatar, str) and avatar.strip():
        return avatar.strip()
    return ""


def web_signature_auth(enc: Dict[str, Any], room_id: int, timestamp: int) -> str:
    """计算斗鱼网页端 getH5PlayV1 的 auth 签名（多次 MD5）。"""
    key = enc.get("key") or ""
    rand_str = enc.get("rand_str") or ""
    enc_data = enc.get("enc_data") or ""
    enc_time = enc.get("enc_time")
    is_special = enc.get("is_special", 0)

    if (
        not isinstance(enc_time, int)
        or enc_time < 0
        or enc_time > 10_000
        or not key
        or not rand_str
        or not enc_data
    ):
        raise _WebPlayProtocolError("斗鱼网页播放密钥格式错误")

    auth = rand_str
    for _ in range(enc_time):
        auth = hashlib.md5((auth + key).encode("utf-8")).hexdigest()

    suffix = "" if is_special == 1 else f"{room_id}{timestamp}"
    return hashlib.md5((auth + key + suffix).encode("utf-8")).hexdigest()


def parse_server_timestamp(date_header: Optional[str]) -> int:
    """从响应头 Date 解析服务端 Unix 时间戳，缺失或格式异常时退回本机时间。"""
    if date_header:
        try:
            dt = parsedate_to_datetime(date_header)
            ts = int(dt.timestamp())
            if ts > 0:
                return ts
        except Exception:
            pass
    return int(time.time())


def random_android_device() -> str:
    """伪装 HUAWEI 风格 Android 设备型号（与 biliup 一致）。"""
    letters = string.ascii_uppercase
    return (
        f"{random.choice(letters)}{random.choice(letters)}{random.choice(letters)}-"
        f"{random.choice(letters)}{random.choice(letters)}"
        f"{random.randint(0, 9)}{random.randint(0, 9)}"
    )


def play_info_from_response(resp: Any) -> Dict[str, Any]:
    """解析并校验斗鱼播放接口响应，容忍错误响应里 data 为空字符串。"""
    if not isinstance(resp, dict):
        raise _WebPlayProtocolError("斗鱼播放接口响应格式无效")

    error = resp.get("error")
    msg = resp.get("msg") or ""
    data = resp.get("data")
    if not isinstance(data, dict):
        data = None

    if error == 0:
        if data is None:
            raise _WebPlayProtocolError("斗鱼播放信息缺少 data")
        return data
    if error == -5:
        raise _WebPlayRejected("[closeRoom] 主播未开播")
    if error == -9:
        raise _WebPlayRejected("[room_bus_checksevertime] 用户本机时间戳不对")
    if error == 126:
        raise _WebPlayRejected(f"版权原因，该地域不允许播放：{msg}")
    raise _WebPlayRejected(f"斗鱼播放信息错误: code={error}, msg={msg}")


def select_stream_url(play_info: Dict[str, Any], codec: str = "AVC") -> str:
    """按混流 / HEVC / AVC 优先级选择最终直播流地址。"""
    is_mixed = bool(play_info.get("is_mixed"))
    mixed_url = (play_info.get("mixed_url") or "").strip()
    mixed_live = (play_info.get("mixed_live") or "").strip()
    if is_mixed and mixed_url and mixed_live:
        return f"{mixed_url.rstrip('/')}/{mixed_live.lstrip('/')}"

    if (codec or "").strip().upper() == "HEVC":
        player_1 = play_info.get("player_1")
        if isinstance(player_1, str) and player_1.strip():
            logger.debug("斗鱼使用 HEVC 流: player_1")
            return player_1.strip()
        logger.warning("斗鱼未提供 HEVC 流 (player_1 为空)，回退到 AVC 流")

    rtmp_url = (play_info.get("rtmp_url") or "").strip()
    rtmp_live = (play_info.get("rtmp_live") or "").strip()
    if not rtmp_url or not rtmp_live:
        return ""
    return f"{rtmp_url.rstrip('/')}/{rtmp_live.lstrip('/')}"


def is_wangsu_stream(url: str) -> bool:
    """判断是否为网宿直链（host 为 ws*.douyucdn*.cn 或 query 带 fcdn=ws）。"""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    ws_host = host.startswith("ws") and (
        host.endswith(".douyucdn.cn") or host.endswith(".douyucdn2.cn")
    )
    if ws_host:
        return True
    return any(
        k == "fcdn" and v == "ws"
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
    )


def ws_expire_needs_override(url: str) -> bool:
    """网宿直链里只有一个 expire 且不为 0 时才需要追加 `&expire=0`。"""
    if not url or not is_wangsu_stream(url):
        return False
    parsed = urlparse(url)
    expires = [
        v for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k == "expire"
    ]
    return len(expires) == 1 and expires[0] != "0"


def with_ws_expire_override(url: str) -> str:
    if ws_expire_needs_override(url):
        return url + WS_EXPIRE_OVERRIDE
    return url


def strip_ws_expire_override(url: str) -> Optional[str]:
    if url.endswith(WS_EXPIRE_OVERRIDE):
        original = url[: -len(WS_EXPIRE_OVERRIDE)]
        if ws_expire_needs_override(original):
            return original
    return None


def resolve_ws_expire_override(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    session: Optional[requests.Session] = None,
) -> str:
    """对追加过 `&expire=0` 的网宿直链发一次 HEAD 探测；仅 2xx 保留，否则退回原直链。

    注意：探测必须用 HEAD，网宿 token 一经 GET 成功即作废，再 GET 只回一个 GOP 就断开。
    """
    original = strip_ws_expire_override(url)
    if original is None:
        return url
    req_headers = dict(headers or {"User-Agent": DOUYU_USER_AGENT})
    try:
        requester = session or requests
        resp = requester.head(url, headers=req_headers, timeout=WS_PROBE_TIMEOUT)
        try:
            if 200 <= resp.status_code < 300:
                logger.info("斗鱼网宿接受追加 expire=0 的直链 (HTTP %s)", resp.status_code)
                return url
            logger.warning(
                "斗鱼网宿拒绝追加 expire=0 的直链 (HTTP %s)，退回原直链",
                resp.status_code,
            )
            return original
        finally:
            resp.close()
    except Exception as exc:
        logger.warning("斗鱼探测追加 expire=0 的直链失败 (%s)，退回原直链", exc)
        return original


def parse_stream_url(input_url: str) -> Tuple[str, List[Tuple[str, str]]]:
    parsed = urlparse(input_url)
    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        raise _DouyuError("斗鱼 huos 源链接缺少 stream_id")
    stream_name = parts[-1]
    stream_id = stream_name.split(".", 1)[0]
    if not stream_id:
        raise _DouyuError("斗鱼 huos 源链接 stream_id 为空")
    params = parse_qsl(parsed.query, keep_blank_values=True)
    return stream_id, params


def build_huos_url(
    stream_id: str,
    params: List[Tuple[str, str]],
    tx_secret: str,
    tx_time: str,
) -> str:
    next_params: List[Tuple[str, str]] = []
    has_fcdn = False
    for key, value in params:
        if key in ("txSecret", "txTime", "domain"):
            continue
        if key == "fcdn":
            if not has_fcdn:
                next_params.append(("fcdn", "hs"))
                has_fcdn = True
            continue
        next_params.append((key, value))
    if not has_fcdn:
        next_params.append(("fcdn", "hs"))
    next_params.append(("txSecret", tx_secret))
    next_params.append(("txTime", tx_time))
    next_params.append(("domain", DOUYU_P2P_DOMAIN_TCT))
    query = urlencode(next_params)
    return f"http://{DOUYU_HUOS_DOMAIN}/live/{stream_id}.xs?{query}"


@PluginTool.live(regexp=r'(?:https?://)?(?:(?:www|m)\.)?douyu\.com')
class Douyu(LiveBase):

    def __init__(self, room_name, room_url, suffix='flv'):
        super().__init__(room_name, room_url, suffix)
        self.stream_headers = {"User-Agent": DOUYU_USER_AGENT}

    def _load_options(self) -> Dict[str, Any]:
        raw_cookie = (config.get("douyu_cookie") or "").strip()
        normalized_cookie = None
        if raw_cookie:
            try:
                normalized_cookie = normalize_cookie_header(raw_cookie) or None
            except DouyuCookieError as exc:
                logger.warning(f"{self.log_prefix} : 斗鱼 Cookie 配置无效，将按匿名方式继续: {exc}")

        cdn = (config.get("douyucdn") or config.get("douyu_cdn") or "").strip()
        return {
            "cdn": cdn,
            "rate": _cfg_int("douyu_rate", 0),
            "codec": (config.get("douyu_codec") or "AVC").strip() or "AVC",
            "force_hs": _cfg_bool("douyu_force_hs", False),
            "device_id": (config.get("douyu_device_id") or "").strip(),
            "disable_interactive_game": _cfg_bool("douyu_disable_interactive_game", False),
            "api_mode": (config.get("douyu_api_mode") or "auto").strip().lower(),
            "cookie": normalized_cookie,
        }

    def _select_device_id(self, opts: Dict[str, Any], web: bool) -> str:
        configured = opts["device_id"]
        if configured:
            device_id = configured
        else:
            cookie = opts["cookie"]
            if web:
                device_id = (
                    cookie_value(cookie, "dy_did")
                    or cookie_value(cookie, "acf_did")
                    or DOUYU_WEB_DEVICE_ID
                )
            else:
                device_id = cookie_value(cookie, "acf_did") or APP_DEFAULT_DEVICE_ID
        if len(device_id) > 36 or not device_id.isascii() or not device_id.isalnum():
            raise _WebPlayRejected("斗鱼设备 ID 应为不超过 36 位的字母或数字")
        return device_id

    def extract_room_id(self, html: str) -> Optional[str]:
        """备用方案：从 PC 页面 HTML 中提取 room_id。"""
        try:
            room_info_pattern = r'\\"roomInfo\\"'
            match = re.search(room_info_pattern, html)
            if not match:
                result = match1(html, r'\$ROOM\.room_id\s*=\s*(\d+)', r'apm_room_id\s*=\s*(\d+)')
                return result[0] if result else None

            start_pos = match.end()
            brace_start = html.find("{", start_pos)
            if brace_start == -1:
                return None

            brace_count = 0
            end_pos = brace_start
            for i in range(brace_start, len(html)):
                if html[i] == "{":
                    brace_count += 1
                elif html[i] == "}":
                    brace_count -= 1
                    if brace_count == 0:
                        end_pos = i
                        break

            json_str = html[brace_start:end_pos + 1]
            json_str = json_str.replace('\\"', '"').replace('\\"', '"')
            room_data = json.loads(json_str)
            room_id = (room_data.get("room") or {}).get("room_id")
            return str(room_id) if room_id else None
        except Exception as exc:
            logger.debug(f"{self.log_prefix} : PC 页面 JSON 提取失败，尝试正则: {exc}")
            result = match1(html, r'\$ROOM\.room_id\s*=\s*(\d+)', r'apm_room_id\s*=\s*(\d+)')
            return result[0] if result else None

    def resolve_room_id(self, session: requests.Session) -> Optional[str]:
        """解析斗鱼真实房间号（优先 ?rid=，其次移动端页面并缓存）。"""
        parsed = urlparse(self.room_url)
        for key, value in parse_qsl(parsed.query):
            if key == "rid" and value.isdigit():
                return value

        parts = self.room_url.split("douyu.com/")
        if len(parts) < 2:
            return None
        short_id = parts[1].split("/", 1)[0].split("?", 1)[0].strip()
        if not short_id:
            return None

        with _REAL_ROOM_ID_LOCK:
            cached = _REAL_ROOM_ID_CACHE.get(self.room_url)
        if cached:
            return cached

        mobile_url = f"https://{DOUYU_MOBILE_DOMAIN}/{short_id}"
        try:
            resp = session.get(
                mobile_url,
                headers={"User-Agent": DOUYU_USER_AGENT},
                timeout=10,
            )
            rid = room_id_from_mobile_page(resp.text)
            if rid:
                with _REAL_ROOM_ID_LOCK:
                    _REAL_ROOM_ID_CACHE[self.room_url] = rid
                return rid
        except Exception as exc:
            logger.debug(f"{self.log_prefix} : 请求移动端页面解析房间号失败: {exc}")

        if short_id.isdigit():
            return short_id

        try:
            html = session.get(
                self.room_url,
                headers={"User-Agent": DOUYU_USER_AGENT},
                timeout=10,
            ).text
            rid = self.extract_room_id(html)
            if rid:
                with _REAL_ROOM_ID_LOCK:
                    _REAL_ROOM_ID_CACHE[self.room_url] = rid
                return rid
        except Exception as exc:
            logger.debug(f"{self.log_prefix} : 请求 PC 页面解析房间号失败: {exc}")

        return None

    def _fetch_room_info(
        self,
        room_id: str,
        opts: Dict[str, Any],
        session: requests.Session,
    ) -> Optional[Dict[str, Any]]:
        """获取 betard 房间信息（网络层重试 3 次）。"""
        headers = {
            "Referer": f"https://{DOUYU_WEB_DOMAIN}",
            "User-Agent": DOUYU_USER_AGENT,
        }
        if opts["cookie"]:
            headers["Cookie"] = opts["cookie"]

        body = None
        last_err = None
        url = f"https://{DOUYU_WEB_DOMAIN}/betard/{room_id}"
        for _ in range(3):
            try:
                resp = session.get(url, headers=headers, timeout=10)
                body = resp.text
                break
            except requests.RequestException as exc:
                last_err = exc
                logger.debug(f"{self.log_prefix} : 请求斗鱼直播间信息失败，重试: {exc}")

        if body is None:
            raise _DouyuError(f"获取斗鱼直播间信息失败 room_id={room_id}: {last_err}")

        try:
            payload = json.loads(body)
        except Exception as exc:
            raise _DouyuError(f"解析斗鱼直播间信息失败 room_id={room_id}: {exc}")

        room_info = payload.get("room") if isinstance(payload, dict) else None
        return room_info if isinstance(room_info, dict) else None

    def _has_interactive_game(
        self,
        room_id: str,
        opts: Dict[str, Any],
        session: requests.Session,
    ) -> bool:
        headers = {
            "Referer": f"https://{DOUYU_WEB_DOMAIN}",
            "User-Agent": DOUYU_USER_AGENT,
        }
        if opts["cookie"]:
            headers["Cookie"] = opts["cookie"]
        try:
            resp = session.get(
                f"https://{DOUYU_WEB_DOMAIN}/api/interactive/web/v2/list",
                params={"rid": room_id},
                headers=headers,
                timeout=10,
            )
            data = resp.json().get("data")
            return bool(data)
        except Exception as exc:
            logger.debug(f"{self.log_prefix} : 获取斗鱼互动游戏信息失败: {exc}")
            return False

    def _get_web_play_info(
        self,
        room_id: str,
        opts: Dict[str, Any],
        session: requests.Session,
        web_origin: str = f"https://{DOUYU_WEB_DOMAIN}",
    ) -> Dict[str, Any]:
        try:
            room_number = int(room_id)
        except ValueError:
            raise _WebPlayRejected("斗鱼房间号无效")

        device_id = self._select_device_id(opts, web=True)
        playback_cookie = web_playback_cookie_header(opts["cookie"])
        referer = f"{web_origin}/{room_id}"
        headers = {
            "User-Agent": DOUYU_USER_AGENT,
            "Referer": referer,
        }
        if playback_cookie:
            headers["Cookie"] = playback_cookie

        try:
            key_resp = session.get(
                f"{web_origin}/wgapi/livenc/liveweb/websec/getEncryption",
                params={"did": device_id},
                headers=headers,
                timeout=15,
            )
            key_resp.raise_for_status()
            timestamp = parse_server_timestamp(key_resp.headers.get("Date"))
            encrypted = key_resp.json()
        except Exception as exc:
            raise _WebPlayProtocolError(f"获取网页播放密钥失败: {exc}")

        if not isinstance(encrypted, dict):
            raise _WebPlayProtocolError("斗鱼网页播放密钥响应格式错误")
        if encrypted.get("error") != 0:
            raise _WebPlayRejected(f"斗鱼网页播放密钥错误: code={encrypted.get('error')}")

        key_data = encrypted.get("data")
        if not isinstance(key_data, dict):
            raise _WebPlayProtocolError("斗鱼网页播放密钥缺少 data")

        auth = web_signature_auth(key_data, room_number, timestamp)
        params = {
            "enc_data": key_data["enc_data"],
            "tt": str(timestamp),
            "did": device_id,
            "auth": auth,
            "cdn": opts["cdn"],
            "ver": "Douyu_new",
            "rate": str(opts["rate"]),
            "hevc": "1" if opts["codec"].upper() == "HEVC" else "0",
            "iar": "0",
            "ive": "0",
            "sov": "0",
            "fa": "0",
        }

        try:
            play_resp = session.post(
                f"{web_origin}/lapi/live/getH5PlayV1/{room_id}",
                data=params,
                headers=headers,
                timeout=15,
            )
            play_resp.raise_for_status()
            payload = play_resp.json()
        except Exception as exc:
            raise _WebPlayProtocolError(f"请求网页播放信息失败: {exc}")

        return play_info_from_response(payload)

    def _get_app_play_info(
        self,
        room_id: str,
        opts: Dict[str, Any],
        session: requests.Session,
        app_origin: str = DOUYU_APP_ORIGIN,
    ) -> Dict[str, Any]:
        try:
            room_number = int(room_id)
        except ValueError:
            raise _DouyuError("斗鱼房间号无效")

        device_id = self._select_device_id(opts, web=False)
        path = f"/lapi/live/appGetPlayer/stream/{room_id}"
        timestamp = int(time.time())
        device = random_android_device()

        cdn = opts["cdn"]
        if cdn.endswith("-h5"):
            cdn = cdn[:-3]

        params: Dict[str, str] = {
            "txdw": "0",
            "cdn": cdn,
            "token": "",
            "rate": str(opts["rate"]),
            "hevc": "1" if opts["codec"].upper() == "HEVC" else "0",
            "ilow": "0",
            "iar": "0",
            "net": "WIFI",
            "device": device,
        }
        sig = app_csign(room_number, device_id, timestamp, params)
        enc_amd = app_amd(sig, device_id)
        params["csign"] = sig
        params["cptl"] = "0103"
        params["amd"] = enc_amd
        params["client_sys"] = "android"
        auth = app_header_auth(path, timestamp, "android1", params)

        user_device = base64.b64encode(
            f"{device_id}|v8.2.2.0".encode("utf-8")
        ).decode("ascii")
        cookie_header = build_app_cookie_header(opts["cookie"], device_id)
        headers = {
            "User-Device": user_device,
            "aid": "android1",
            "channel": "447",
            "User-Agent": f"android/8.2.2.0 (android 16; ; {device})",
            "time": str(timestamp),
            "auth": auth,
            "Cookie": cookie_header,
        }

        try:
            resp = session.get(
                f"{app_origin}{path}",
                params=sorted(params.items()),
                headers=headers,
                timeout=15,
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            raise _DouyuError(f"请求斗鱼 App 播放信息失败: {exc}")

        return play_info_from_response(payload)

    def _get_play_info(
        self,
        room_id: str,
        opts: Dict[str, Any],
        session: requests.Session,
    ) -> Dict[str, Any]:
        api_mode = opts["api_mode"]
        if api_mode == "app":
            play_info = self._get_app_play_info(room_id, opts, session)
        elif api_mode == "web":
            play_info = self._get_web_play_info(room_id, opts, session)
        else:
            try:
                play_info = self._get_web_play_info(room_id, opts, session)
            except _WebPlayProtocolError as exc:
                logger.warning(
                    f"{self.log_prefix} : 斗鱼网页播放接口失败，回退 App 接口"
                    f"（App 接口可能限制登录画质）: {exc}"
                )
                play_info = self._get_app_play_info(room_id, opts, session)

        self._log_stream_quality(room_id, opts, play_info)
        return play_info

    def _log_stream_quality(
        self,
        room_id: str,
        opts: Dict[str, Any],
        play_info: Dict[str, Any],
    ) -> None:
        actual_rate = play_info.get("rate")
        multirates = play_info.get("multirates") or play_info.get("rateSetting") or []
        matched = None
        if isinstance(multirates, list) and actual_rate is not None:
            for item in multirates:
                if isinstance(item, dict) and item.get("rate") == actual_rate:
                    matched = item
                    break
        quality_name = matched.get("name") if matched else None
        bitrate = matched.get("bit") if matched else None
        logger.debug(
            f"{self.log_prefix} : 斗鱼画质 room_id={room_id}, "
            f"requested_rate={opts['rate']}, actual_rate={actual_rate}, "
            f"quality={quality_name}, bitrate_kbps={bitrate}, cdn={play_info.get('rtmp_cdn')}"
        )
        if actual_rate is not None and actual_rate != opts["rate"]:
            logger.warning(
                f"{self.log_prefix} : 斗鱼返回的画质与请求不同 "
                f"(请求 rate={opts['rate']}，实际 rate={actual_rate}/{quality_name})；"
                f"原画可能需要配置有效的斗鱼网页版登录 Cookie"
            )

    def _get_txsecret(
        self,
        stream_id: str,
        opts: Dict[str, Any],
        session: requests.Session,
    ) -> Tuple[str, str]:
        device_id = self._select_device_id(opts, web=False)
        cookie_header = (
            build_app_cookie_header(opts["cookie"], device_id)
            if opts["cookie"]
            else f"acf_did={device_id}"
        )
        apis = list(DOUYU_P2PSDK_APIS)
        random.shuffle(apis)
        last_err = None
        for api in apis:
            try:
                resp = session.get(
                    f"{api}/p2p/get_txsecret",
                    params={"lid": stream_id},
                    headers={
                        "User-Agent": DOUYU_USER_AGENT,
                        "Cookie": cookie_header,
                    },
                    timeout=10,
                )
                resp.raise_for_status()
                data = resp.json()
                tx_secret = (data.get("xp2p_txSecret") or "").strip()
                tx_time = (data.get("xp2p_txTime") or "").strip()
                if tx_secret and tx_time:
                    return tx_secret, tx_time
                last_err = _DouyuError(f"txSecret 为空: {stream_id}")
            except Exception as exc:
                last_err = exc
        raise _DouyuError(f"获取 txSecret 失败: {last_err}")

    def _maybe_build_huos_url(
        self,
        raw_stream_url: str,
        opts: Dict[str, Any],
        session: requests.Session,
    ) -> str:
        if not (opts["force_hs"] and opts["cdn"].lower() == DOUYU_HS_CDN):
            return raw_stream_url
        try:
            stream_id, params = parse_stream_url(raw_stream_url)
            tx_secret, tx_time = self._get_txsecret(stream_id, opts, session)
            return build_huos_url(stream_id, params, tx_secret, tx_time)
        except Exception as exc:
            logger.warning(
                f"{self.log_prefix} : 构造斗鱼火山直链失败，回退原始直链: {exc}"
            )
            return raw_stream_url

    def check_live(self, is_check_status=False):
        if len(self.room_url.split("douyu.com/")) < 2:
            logger.warning(f"{self.log_prefix} : 直播间地址错误")
            return False

        opts = self._load_options()
        with requests.Session() as session:
            try:
                room_id = self.resolve_room_id(session)
                if not room_id:
                    logger.warning(f"{self.log_prefix} : 直播间不存在或已关闭")
                    return False
            except Exception as exc:
                logger.warning(f"{self.log_prefix} : 获取房间号错误: {exc}")
                return False

            try:
                room_info = self._fetch_room_info(room_id, opts, session)
                if not room_info:
                    return False

                show_status = room_info.get("show_status", 0)
                video_loop = room_info.get("videoLoop", 0)
                is_live = show_status == 1 and video_loop == 0

                self.room_data.update({
                    "room_id": room_id,
                    "room_platform": self.__class__.__name__,
                    "room_title": room_info.get("room_name", ""),
                    "room_cover_url": room_info.get("room_pic", ""),
                    "room_cover_frame_url": room_info.get("room_pic", ""),
                    "room_owner": room_info.get("owner_name", ""),
                    "room_owner_id": room_info.get("owner_uid", ""),
                    "room_owner_avatar": extract_avatar_url(room_info),
                    "room_owner_title": (room_info.get("officialAnchor") or {}).get("od", ""),
                    "live_state": 1 if is_live else 0,
                })

                if show_status != 1:
                    logger.debug(f"{self.log_prefix} : 未开播")
                    return False
                if video_loop != 0:
                    logger.debug(f"{self.log_prefix} : 正在放录播")
                    return False
                if opts["disable_interactive_game"] and self._has_interactive_game(
                    room_id, opts, session
                ):
                    logger.debug(f"{self.log_prefix} : 正在进行互动游戏，跳过录制")
                    return False
            except Exception as exc:
                logger.warning(f"{self.log_prefix} : 获取直播间信息错误: {exc}")
                return False

            if is_check_status:
                return True

            try:
                play_info = self._get_play_info(room_id, opts, session)
            except Exception as exc:
                logger.warning(f"{self.log_prefix} : 获取播放信息错误: {exc}")
                return False

            raw_stream_url = select_stream_url(play_info, opts["codec"])
            if not raw_stream_url:
                logger.warning(f"{self.log_prefix} : 未获取到有效直播流地址")
                return False

            raw_stream_url = self._maybe_build_huos_url(raw_stream_url, opts, session)
            raw_stream_url = with_ws_expire_override(raw_stream_url)
            self.stream_headers = {"User-Agent": DOUYU_USER_AGENT}
            raw_stream_url = resolve_ws_expire_override(
                raw_stream_url,
                headers=self.stream_headers,
                session=session,
            )
            self.raw_stream_url = raw_stream_url

        return True


if __name__ == "__main__":
    print(Douyu("test", "https://douyu.com/6979222").check_live())
