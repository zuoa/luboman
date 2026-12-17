"""斗鱼扫码登录会话管理单元测试（纯本地 mock，不访问外网）。"""

import unittest
from unittest.mock import MagicMock, patch

import requests

from luboman.core import douyu_login
from luboman.plugins.douyu_cookie import DouyuCookieRefreshResult


class _FakeResponse:
    def __init__(self, payload=None, text='', status_code=200):
        self._payload = payload
        self.text = text
        self.status_code = status_code

    def json(self):
        if self._payload is None:
            raise ValueError('not json')
        return self._payload


class DouyuLoginHelperTest(unittest.TestCase):
    def test_parse_jsonp_object(self):
        self.assertEqual(
            douyu_login._parse_jsonp_object('cb({"error":0,"data":{"did":"abc"}})'),
            {'error': 0, 'data': {'did': 'abc'}},
        )
        self.assertEqual(
            douyu_login._parse_jsonp_object('{"error": 0}'),
            {'error': 0},
        )
        self.assertIsNone(douyu_login._parse_jsonp_object('not json'))

    def test_normalize_callback_url(self):
        u1 = douyu_login._normalize_callback_url('//passport.douyu.com/scan/login?code=123')
        self.assertTrue(u1.startswith('https://passport.douyu.com/scan/login?'))
        self.assertIn('code=123', u1)
        self.assertIn('callback=appClient_json_callback', u1)

        u2 = douyu_login._normalize_callback_url('/lapi/passport/login?callback=keep')
        self.assertEqual(u2, 'https://passport.douyu.com/lapi/passport/login?callback=keep')

        with self.assertRaises(douyu_login.DouyuLoginError):
            douyu_login._normalize_callback_url('https://evil.example.com/steal')

        with self.assertRaises(douyu_login.DouyuLoginError):
            douyu_login._normalize_callback_url('http://passport.douyu.com/insecure')

    def test_extract_session_cookies_separates_passport_and_web(self):
        jar = requests.cookies.RequestsCookieJar()
        jar.set('LTP0', 'ltp0-secret', domain='passport.douyu.com', path='/')
        jar.set('dy_did', 'did-passport', domain='passport.douyu.com', path='/')
        jar.set('acf_uid', '123456', domain='.douyu.com', path='/')
        jar.set('acf_auth', 'auth-val', domain='.douyu.com', path='/')
        jar.set('ignored_tracker', 'xyz', domain='.douyu.com', path='/')

        web_pairs, ltp0, dy_did = douyu_login._extract_session_cookies(jar, 'fallback-did')
        self.assertEqual(ltp0, 'ltp0-secret')
        self.assertEqual(dy_did, 'did-passport')
        self.assertEqual(web_pairs['acf_uid'], '123456')
        self.assertEqual(web_pairs['acf_auth'], 'auth-val')
        self.assertEqual(web_pairs['dy_did'], 'did-passport')
        self.assertNotIn('LTP0', web_pairs)
        self.assertNotIn('ignored_tracker', web_pairs)


class DouyuLoginFlowTest(unittest.TestCase):
    def test_fetch_did_parses_jsonp_and_falls_back(self):
        session = douyu_login.DouyuLoginSession()
        http = MagicMock()
        http.get.return_value = _FakeResponse(
            text='cb({"error":0,"msg":"ok","data":{"did":"236d15af4d23765d1ae20a3200041701"}})'
        )
        self.assertEqual(session._fetch_did(http), '236d15af4d23765d1ae20a3200041701')

        http.get.side_effect = requests.RequestException('boom')
        fallback = session._fetch_did(http)
        self.assertEqual(len(fallback), 32)

    def test_generate_code_returns_code_url_and_expire(self):
        session = douyu_login.DouyuLoginSession()
        http = MagicMock()
        http.post.return_value = _FakeResponse({
            'error': 0,
            'data': {
                'code': 'qr-code-1',
                'url': 'https://m.douyu.com/topic/scan-login-middle-page?scan_code=qr-code-1',
                'expire': 300,
            },
        })
        code, url, expire = session._generate_code(http)
        self.assertEqual(code, 'qr-code-1')
        self.assertIn('scan_code=qr-code-1', url)
        self.assertEqual(expire, 300)

    def test_poll_transitions_waiting_to_scanned_to_callback(self):
        session = douyu_login.DouyuLoginSession()
        session.status = 'waiting'
        http = MagicMock()
        http.get.side_effect = [
            _FakeResponse({'error': -2, 'msg': '客户端还未扫码'}),
            _FakeResponse({'error': 1, 'msg': '已扫码'}),
            _FakeResponse({'error': 0, 'data': {'url': 'https://passport.douyu.com/scan/cb?t=1'}}),
        ]

        seen_statuses = []

        def fake_sleep(_sec):
            seen_statuses.append(session.status)

        with patch.object(douyu_login.time, 'sleep', side_effect=fake_sleep):
            cb = session._poll(http, 'qr-code-1', 300)

        self.assertEqual(cb, 'https://passport.douyu.com/scan/cb?t=1')
        self.assertEqual(seen_statuses, ['waiting', 'scanned'])
        self.assertEqual(session.status, 'scanned')

    def test_poll_marks_expired_on_minus_one(self):
        session = douyu_login.DouyuLoginSession()
        session.status = 'waiting'
        http = MagicMock()
        http.get.return_value = _FakeResponse({'error': -1, 'msg': 'expired'})

        cb = session._poll(http, 'qr-code-1', 300)
        self.assertIsNone(cb)
        self.assertEqual(session.status, 'expired')

    def test_exchange_and_persist_falls_back_to_safe_auth_when_only_ltp0_returned(self):
        session = douyu_login.DouyuLoginSession()
        session.status = 'scanned'

        http = MagicMock()
        http.cookies = requests.cookies.RequestsCookieJar()
        http.cookies.set('LTP0', 'ltp0-from-qr', domain='passport.douyu.com', path='/')
        http.cookies.set('dy_did', 'did-from-qr', domain='passport.douyu.com', path='/')
        http.get.return_value = _FakeResponse(
            text='appClient_json_callback({"error":0,"msg":"ok"})',
            status_code=200,
        )

        refreshed = DouyuCookieRefreshResult(
            cookie='acf_auth=a; acf_biz=1; acf_ct=0; acf_ltkid=k; acf_stk=s; acf_uid=998877; dy_did=did-from-qr',
            ltp0='ltp0-refreshed',
            dy_did='did-from-qr',
            account_id='998877',
            updated_fields=6,
        )
        persisted = {}

        with patch.object(douyu_login, 'refresh_douyu_cookie', return_value=refreshed) as mock_refresh, \
                patch.object(douyu_login.config, 'set_persistent', side_effect=lambda k, v: persisted.__setitem__(k, v)):
            session._exchange_and_persist(
                http,
                'https://passport.douyu.com/scan/callback?token=1',
                'fallback-did',
            )

        mock_refresh.assert_called_once()
        self.assertEqual(session.status, 'success')
        self.assertEqual(session.account_id, '998877')
        self.assertTrue(session.has_ltp0)
        self.assertEqual(persisted['douyu_cookie'], refreshed.cookie)
        self.assertEqual(persisted['douyu_ltp0'], 'ltp0-refreshed')
        self.assertEqual(persisted['douyu_refresh_device_id'], 'did-from-qr')
        self.assertIn('douyu_cookie_refreshed_at', persisted)

    def test_exchange_and_persist_direct_web_cookies_with_ltp0(self):
        session = douyu_login.DouyuLoginSession()
        session.status = 'waiting'

        http = MagicMock()
        http.cookies = requests.cookies.RequestsCookieJar()
        http.cookies.set('LTP0', 'ltp0-direct', domain='passport.douyu.com', path='/')
        http.cookies.set('dy_did', 'did-direct', domain='.douyu.com', path='/')
        for k, v in (
            ('acf_uid', '12345'),
            ('acf_auth', 'auth1'),
            ('acf_stk', 'stk1'),
            ('acf_ltkid', 'ltk1'),
            ('acf_biz', '1'),
            ('acf_ct', '0'),
        ):
            http.cookies.set(k, v, domain='.douyu.com', path='/')
        http.get.return_value = _FakeResponse(
            text='appClient_json_callback({"error":0})',
            status_code=200,
        )

        persisted = {}
        with patch.object(douyu_login, 'validate_douyu_cookie', return_value='12345') as mock_val, \
                patch.object(douyu_login, 'refresh_douyu_cookie') as mock_refresh, \
                patch.object(douyu_login.config, 'set_persistent', side_effect=lambda k, v: persisted.__setitem__(k, v)):
            session._exchange_and_persist(
                http,
                '//passport.douyu.com/scan/callback?token=2',
                'fallback-did',
            )

        mock_val.assert_called_once()
        mock_refresh.assert_not_called()
        self.assertEqual(session.status, 'success')
        self.assertEqual(session.account_id, '12345')
        self.assertTrue(session.has_ltp0)
        self.assertEqual(persisted['douyu_ltp0'], 'ltp0-direct')
        self.assertEqual(persisted['douyu_refresh_device_id'], 'did-direct')
        self.assertIn('acf_uid=12345', persisted['douyu_cookie'])
        self.assertNotIn('LTP0', persisted['douyu_cookie'])


if __name__ == '__main__':
    unittest.main()
