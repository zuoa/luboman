"""斗鱼插件单元测试（对齐 biliup douyu / douyu_signature / douyu_cookie / ws_expire 用例）。"""

import http.server
import json
import threading
import unittest
from unittest.mock import patch

from luboman.config import config
from luboman.plugins.douyu import (
    Douyu,
    _WebPlayProtocolError,
    _WebPlayRejected,
    build_huos_url,
    parse_server_timestamp,
    parse_stream_url,
    play_info_from_response,
    random_android_device,
    resolve_ws_expire_override,
    room_id_from_mobile_page,
    select_stream_url,
    strip_ws_expire_override,
    web_signature_auth,
    with_ws_expire_override,
)
from luboman.plugins.douyu_cookie import (
    DouyuCookieError,
    DouyuCookieInput,
    _check_exchange_url,
    build_app_cookie_header,
    cookie_value,
    normalize_cookie_header,
    refresh_douyu_cookie,
    validate_douyu_cookie,
    web_playback_cookie_header,
)
from luboman.plugins.douyu_signature import (
    DEFAULT_DEVICE_ID,
    amd,
    csign,
    header_auth,
)


class DouyuSignatureTests(unittest.TestCase):
    def test_android_signature_matches_biliup_reference(self):
        params = {
            "txdw": "0",
            "cdn": "hw",
            "dscnt": "0",
            "token": "",
            "rate": "0",
            "hevc": "0",
            "ilow": "0",
            "iar": "0",
            "net": "WIFI",
            "device": "PHK110",
        }
        ts = 1790312470
        sig = csign(1126960, DEFAULT_DEVICE_ID, ts, params)
        self.assertEqual(sig, "26660e9d8e79f3476e02b14d4c481353")
        enc = amd(sig, DEFAULT_DEVICE_ID)
        self.assertEqual(
            enc,
            "a76343b9f45e3a695db3c213b25dfbb9a76343b9f45e3a69a76343b9f45e3a69"
            "a76343b9f45e3a69a76343b9f45e3a690a1f3a34734a7149f5bada1c778c0633"
            "f5bada1c778c0633f5bada1c778c06335420cc761ed6e0cf",
        )
        params["csign"] = sig
        params["cptl"] = "0103"
        params["amd"] = enc
        params["client_sys"] = "android"
        self.assertEqual(
            header_auth("/lapi/live/appGetPlayer/stream/1126960", ts, "android1", params),
            "f38e7b58edb31472f7c79e43ee1a6969",
        )


class DouyuWebAndUrlTests(unittest.TestCase):
    def test_web_signature_matches_official_fixture(self):
        key = {
            "key": "public-test-key",
            "rand_str": "seed",
            "enc_time": 2,
            "is_special": 0,
            "enc_data": "fixture+data/==",
        }
        self.assertEqual(
            web_signature_auth(key, 6979222, 1700000000),
            "c084ce69399fa5d87fbda97be8b7befa",
        )
        key["is_special"] = 1
        self.assertEqual(
            web_signature_auth(key, 6979222, 1700000000),
            "73810131d86c959e9ba9c32e82577866",
        )
        key["enc_time"] = 10001
        with self.assertRaises(_WebPlayProtocolError):
            web_signature_auth(key, 6979222, 1700000000)

    def test_android_device_format(self):
        for _ in range(20):
            dev = random_android_device()
            self.assertEqual(len(dev), 8)
            self.assertEqual(dev[3], "-")
            self.assertTrue(dev[:3].isupper() and dev[:3].isalpha())
            self.assertTrue(dev[4:6].isupper() and dev[4:6].isalpha())
            self.assertTrue(dev[6:].isdigit())

    def test_room_id_from_mobile_page(self):
        page = '<script id="vike_pageContext" type="application/json">{"pageProps":{"room":{"roomInfo":{"encInfo":"","roomInfo":{"rid":6979222,"vipId":6657}}}}}</script>'
        self.assertEqual(room_id_from_mobile_page(page), "6979222")

    def test_parse_server_timestamp(self):
        self.assertEqual(
            parse_server_timestamp("Tue, 14 Nov 2023 22:13:20 GMT"),
            1700000000,
        )

    def test_play_info_tolerates_empty_string_and_null_data(self):
        with self.assertRaises(_WebPlayRejected) as ctx:
            play_info_from_response({"error": -9, "msg": "时间戳错误", "data": ""})
        self.assertIn("时间戳", str(ctx.exception))

        with self.assertRaises(_WebPlayRejected) as ctx2:
            play_info_from_response({"error": -5, "msg": "closeRoom", "data": None})
        self.assertIn("未开播", str(ctx2.exception))

        with self.assertRaises(_WebPlayProtocolError):
            play_info_from_response({"error": 0, "msg": "", "data": ""})

    def test_select_stream_url_mixed_hevc_avc(self):
        info = {
            "rtmp_url": "https://cdn.example/live/",
            "rtmp_live": "/avc.flv",
            "player_1": "https://cdn.example/hevc.flv",
        }
        self.assertEqual(select_stream_url(info, "AVC"), "https://cdn.example/live/avc.flv")
        self.assertEqual(select_stream_url(info, ""), "https://cdn.example/live/avc.flv")
        self.assertEqual(select_stream_url(info, "HEVC"), "https://cdn.example/hevc.flv")

        info_no_hevc = dict(info, player_1="")
        self.assertEqual(select_stream_url(info_no_hevc, "HEVC"), "https://cdn.example/live/avc.flv")

        mixed = dict(
            info,
            is_mixed=True,
            mixed_url="https://mixed.example/live/",
            mixed_live="/mixed.flv",
        )
        self.assertEqual(select_stream_url(mixed, "HEVC"), "https://mixed.example/live/mixed.flv")

    def test_huos_url_builder(self):
        stream_id, params = parse_stream_url(
            "https://hw3.douyucdn2.cn/live/6925114rIDrEEuKo.flv?wsAuth=auth&fcdn=hw&isp="
        )
        url = build_huos_url(stream_id, params, "secret", "time")
        self.assertEqual(
            url,
            "http://openflv-huos.douyucdn2.cn/live/6925114rIDrEEuKo.xs"
            "?wsAuth=auth&fcdn=hs&isp=&txSecret=secret&txTime=time&domain=hdltctwk.douyucdn.cn",
        )

    def test_ws_expire_override(self):
        ws_url = "https://ws1a.douyucdn.cn/live/24422abc_4000.flv?wsAuth=a1&token=t1&expire=300&fcdn=ws"
        overridden = with_ws_expire_override(ws_url)
        self.assertEqual(overridden, ws_url + "&expire=0")
        self.assertEqual(strip_ws_expire_override(overridden), ws_url)
        self.assertEqual(with_ws_expire_override(overridden), overridden)

        already_zero = ws_url.replace("expire=300", "expire=0")
        self.assertEqual(with_ws_expire_override(already_zero), already_zero)
        self.assertIsNone(strip_ws_expire_override(already_zero))

        hw_url = "https://hw3.douyucdn2.cn/live/abc.flv?wsAuth=a&expire=300&fcdn=hw"
        self.assertEqual(with_ws_expire_override(hw_url), hw_url)
        self.assertIsNone(strip_ws_expire_override(hw_url + "&expire=0"))


class DouyuCookieAndHeadProbeTests(unittest.TestCase):
    def test_cookie_parsing_and_filtering(self):
        header = normalize_cookie_header(
            " Cookie: acf_auth=a%2Fb==; acf_uid=42; empty=; acf_did=device; LTP0=secret "
        )
        self.assertEqual(cookie_value(header, "acf_auth"), "a%2Fb==")
        self.assertEqual(cookie_value(header, "acf_uid"), "42")
        self.assertIsNone(cookie_value(header, "LTP0"))
        self.assertIsNone(cookie_value(header, "empty"))

        filtered = web_playback_cookie_header(
            'huya_ua={"source":"browser"}; acf_auth=encoded%2F==; PHPSESSID=other; '
            "acf_uid=42; dy_did=device; LTP0=passport-only; _ga=tracking; acf_did=app-device"
        )
        self.assertEqual(
            filtered,
            "acf_auth=encoded%2F==; acf_uid=42; dy_did=device; acf_did=app-device",
        )

        app_cookie = build_app_cookie_header("acf_auth=abc; acf_did=old", "selected")
        self.assertEqual(cookie_value(app_cookie, "acf_did"), "selected")
        self.assertEqual(cookie_value(app_cookie, "acf_auth"), "abc")

    def test_json_export_separates_passport_and_web(self):
        raw = json.dumps([
            {"name": "acf_uid", "value": "42", "domain": ".douyu.com"},
            {"name": "acf_auth", "value": "valid%2F==", "domain": "www.douyu.com"},
            {"name": "LTP0", "value": "ticket", "domain": "passport.douyu.com"},
            {"name": "dy_did", "value": "pdevice", "domain": "passport.douyu.com"},
            {"name": "acf_auth", "value": "wrong", "domain": "notdouyu.com"},
        ])
        parsed = DouyuCookieInput.parse(raw)
        self.assertEqual(parsed.account_id, "42")
        self.assertEqual(parsed.ltp0, "ticket")
        self.assertEqual(parsed.dy_did, "pdevice")
        self.assertNotIn("LTP0", parsed.cookie)
        self.assertEqual(cookie_value(parsed.cookie, "acf_auth"), "valid%2F==")

    def test_invalid_cookie_does_not_echo_secret(self):
        for bad in [
            "acf_auth=secret\r\nInjected: secret",
            '[{"name":"acf_auth","value":"secret; injected=secret"}]',
            '[{"name":"acf_auth","value":"secret"}',
            "secret",
        ]:
            with self.assertRaises(DouyuCookieError) as ctx:
                normalize_cookie_header(bad)
            self.assertNotIn("secret", str(ctx.exception))

    def test_redirect_allowlist(self):
        for bad_url in [
            "http://www.douyu.com/api/passport/login",
            "https://www.douyu.com.evil.test/api/passport/login",
            "https://www.douyu.com:8443/api/passport/login",
            "https://user@www.douyu.com/api/passport/login",
            "https://www.douyu.com/api/passport/login#fragment",
            "https://www.douyu.com/member/login",
            "https://other.douyu.com/api/passport/login",
            "https://passport.douyu.com/api/passport/login",
        ]:
            with self.assertRaises(DouyuCookieError):
                _check_exchange_url(bad_url)
        _check_exchange_url("https://www.douyu.com/api/passport/login")
        _check_exchange_url("https://passport.douyu.com/lapi/passport/iframe/safeAuth")

    def test_ws_expire_head_probe_and_refresh_exchange_mock_server(self):
        state = {"reject_dup_expire": False, "head_methods": []}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_HEAD(self):
                state["head_methods"].append(self.command)
                if state["reject_dup_expire"] and self.path.count("expire=") > 1:
                    self.send_response(403)
                else:
                    self.send_response(200)
                self.end_headers()

            def do_GET(self):
                if self.path.startswith("/lapi/passport/iframe/safeAuth"):
                    self.send_response(302)
                    self.send_header("Location", "/api/passport/login?code=ok")
                    self.send_header("Set-Cookie", "LTP0=rotated_ltp0; Path=/")
                    self.end_headers()
                elif self.path.startswith("/api/passport/login"):
                    self.send_response(200)
                    for k, v in [
                        ("acf_uid", "42"),
                        ("acf_auth", "fresh_auth"),
                        ("acf_stk", "stk"),
                        ("acf_ltkid", "ltk"),
                        ("acf_biz", "biz"),
                        ("acf_ct", "ct"),
                    ]:
                        self.send_header("Set-Cookie", f"{k}={v}; Path=/")
                    body = b'cb({"data":{"uid":42}});'
                    self.send_header("Content-Type", "application/javascript")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path.startswith("/wgapi/livenc/liveweb/follow/top3"):
                    cookie_hdr = self.headers.get("Cookie", "")
                    body = (
                        b'{"error":0,"room_list":[]}'
                        if "acf_auth=fresh_auth" in cookie_hdr
                        else b'{"error":1001}'
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        origin = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # 1) HEAD probe accepts &expire=0
            base = f"{origin}/live/a.flv?wsAuth=a&expire=300&fcdn=ws"
            self.assertEqual(resolve_ws_expire_override(base + "&expire=0"), base + "&expire=0")
            self.assertEqual(state["head_methods"], ["HEAD"])

            # 2) HEAD probe 403 falls back to original
            state["reject_dup_expire"] = True
            self.assertEqual(resolve_ws_expire_override(base + "&expire=0"), base)

            # 3) safeAuth cookie refresh + follow/top3 validation
            res = refresh_douyu_cookie(
                "acf_uid=42; acf_auth=old; dy_did=orig_did",
                ltp0="old_ltp0",
                dy_did="orig_did",
                safe_auth_url=f"{origin}/lapi/passport/iframe/safeAuth",
                probe_url=f"{origin}/wgapi/livenc/liveweb/follow/top3",
                mock_origin=origin,
            )
            self.assertEqual(res.account_id, "42")
            self.assertEqual(res.ltp0, "rotated_ltp0")
            self.assertEqual(cookie_value(res.cookie, "acf_auth"), "fresh_auth")
            self.assertEqual(
                validate_douyu_cookie(res.cookie, probe_url=f"{origin}/wgapi/livenc/liveweb/follow/top3"),
                "42",
            )
        finally:
            server.shutdown()
            server.server_close()

    def test_web_api_fallback_to_app_api(self):
        from luboman.core.live import LiveBase
        with patch.object(LiveBase, "start_record_thread", return_value=None), \
             patch.object(LiveBase, "create_event_manager", return_value=None):
            dy = Douyu("test", "https://www.douyu.com/5720533")
        opts = dy._load_options()
        app_play = {
            "rtmp_url": "https://cdn.example/live",
            "rtmp_live": "fallback.flv",
            "rate": 3,
            "rateSetting": [{"rate": 3, "name": "超清", "bit": 2000}],
        }
        with patch.object(dy, "_get_web_play_info", side_effect=_WebPlayProtocolError("403")), \
             patch.object(dy, "_get_app_play_info", return_value=app_play) as mock_app:
            info = dy._get_play_info("5720533", opts, None)
            mock_app.assert_called_once()
            self.assertEqual(info["rtmp_live"], "fallback.flv")


if __name__ == "__main__":
    unittest.main()
