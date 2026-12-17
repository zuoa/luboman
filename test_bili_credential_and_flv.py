import hashlib
import json
import os
import stat
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

import requests

from luboman.core import bili_account_health, bili_credential, biliup_login
from luboman.plugins.huya import Huya


def _sample_bilibili_login_data(access_token='acc-1', refresh_token='ref-1', sess='sess-1'):
    return {
        'cookie_info': {
            'cookies': [
                {'name': 'SESSDATA', 'value': sess, 'http_only': 1, 'expires': 1800000000},
                {'name': 'bili_jct', 'value': 'csrf-token', 'http_only': 0, 'expires': 1800000000},
                {'name': 'DedeUserID', 'value': '42', 'http_only': 0, 'expires': 1800000000},
            ],
            'domains': ['.bilibili.com'],
        },
        'sso': ['https://passport.bilibili.com/api/v2/sso'],
        'token_info': {
            'access_token': access_token,
            'expires_in': 15552000,
            'mid': 42,
            'refresh_token': refresh_token,
        },
    }


class _FakeResponse:
    def __init__(self, json_data=None, status_code=200, chunks=None):
        self._json = json_data
        self.status_code = status_code
        self._chunks = chunks if chunks is not None else []

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'HTTP {self.status_code}')

    def json(self):
        return self._json

    def iter_content(self, chunk_size=65536):
        for item in self._chunks:
            if isinstance(item, Exception):
                raise item
            yield item

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestBiliCredential(unittest.TestCase):
    def test_sign_params_matches_biliup_rs(self):
        signed = bili_credential.sign_params(
            {'ts': 1700000000, 'appkey': '4409e2ce8ffd12b8', 'local_id': '0'},
            '59b43e04ad6965f34319062b478f83dd',
        )
        expected = hashlib.md5(
            b'appkey=4409e2ce8ffd12b8&local_id=0&ts=170000000059b43e04ad6965f34319062b478f83dd'
        ).hexdigest()
        self.assertEqual(signed['sign'], expected)
        self.assertEqual(list(signed.keys()), ['appkey', 'local_id', 'ts', 'sign'])

    def test_request_and_poll_tv_qrcode(self):
        with patch.object(
            bili_credential.requests,
            'post',
            return_value=_FakeResponse({
                'code': 0,
                'data': {
                    'url': 'https://passport.bilibili.com/h5-app/passport/login/scan?auth_code=abc',
                    'auth_code': 'abc',
                },
            }),
        ) as mock_post:
            qr = bili_credential.request_tv_qrcode()
            self.assertEqual(qr['auth_code'], 'abc')
            self.assertIn('auth_code=abc', qr['url'])
            called_form = mock_post.call_args.kwargs['data']
            self.assertEqual(called_form['appkey'], '4409e2ce8ffd12b8')
            self.assertIn('sign', called_form)

        # 86039 waiting / 86090 scanned-waiting / 86038 expired / 0 success
        responses = [
            _FakeResponse({'code': 86039, 'message': '二维码尚未确认'}),
            _FakeResponse({'code': 86090, 'message': '二维码已扫码未确认'}),
            _FakeResponse({'code': 86038, 'message': '二维码已失效'}),
            _FakeResponse({'code': 0, 'data': _sample_bilibili_login_data()}),
        ]
        with patch.object(bili_credential.requests, 'post', side_effect=responses):
            self.assertEqual(bili_credential.poll_tv_qrcode('abc')[0], 'waiting')
            self.assertEqual(bili_credential.poll_tv_qrcode('abc')[0], 'waiting')
            self.assertEqual(bili_credential.poll_tv_qrcode('abc')[0], 'expired')
            state, info, err = bili_credential.poll_tv_qrcode('abc')
            self.assertEqual(state, 'success')
            self.assertIsNone(err)
            self.assertEqual(info['platform'], 'BiliTV')
            self.assertEqual(info['token_info']['access_token'], 'acc-1')
            self.assertEqual(info['token_info']['mid'], 42)

    def test_save_login_info_atomic_permissions_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target = os.path.join(tmpdir, 'real.json')
            link = os.path.join(tmpdir, 'cookies.json')
            info1 = bili_credential.build_login_info(_sample_bilibili_login_data('acc-1'))
            bili_credential.save_login_info(target, info1)
            os.symlink(target, link)

            info2 = bili_credential.build_login_info(_sample_bilibili_login_data('acc-2'))
            bili_credential.save_login_info(link, info2)

            self.assertTrue(os.path.islink(link))
            self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
            with open(target, encoding='utf-8') as f:
                saved = json.load(f)
            self.assertEqual(saved['token_info']['access_token'], 'acc-2')
            # cookies_from_biliup_file 兼容读取
            cookie_str = bili_account_health.cookies_from_biliup_file(link)
            self.assertIn('SESSDATA=sess-1;', cookie_str)
            self.assertIn('bili_jct=csrf-token;', cookie_str)

    def test_renew_cookie_file_updates_in_place_and_preserves_platform(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cookie_path = os.path.join(tmpdir, 'cookies.json')
            initial = bili_credential.build_login_info(
                _sample_bilibili_login_data('old-acc', 'old-ref', 'old-sess'),
                platform='BiliTV',
            )
            bili_credential.save_login_info(cookie_path, initial)

            refreshed = _sample_bilibili_login_data('new-acc', 'new-ref', 'new-sess')
            with patch.object(
                bili_credential.requests,
                'post',
                return_value=_FakeResponse({'code': 0, 'data': refreshed}),
            ) as mock_post:
                ok, msg = bili_account_health.renew_account({'bili_cookies_filepath': cookie_path})
                self.assertTrue(ok)
                self.assertEqual(msg, 'ok')
                form = mock_post.call_args.kwargs['data']
                self.assertEqual(form['appkey'], '4409e2ce8ffd12b8')
                self.assertEqual(form['access_key'], 'old-acc')
                self.assertEqual(form['refresh_token'], 'old-ref')

            with open(cookie_path, encoding='utf-8') as f:
                updated = json.load(f)
            self.assertEqual(updated['platform'], 'BiliTV')
            self.assertEqual(updated['token_info']['access_token'], 'new-acc')
            self.assertIn('SESSDATA=new-sess;', bili_account_health.cookies_from_biliup_file(cookie_path))

    def test_renew_cookie_file_failure_does_not_corrupt_existing_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cookie_path = os.path.join(tmpdir, 'cookies.json')
            initial = bili_credential.build_login_info(
                _sample_bilibili_login_data('old-acc', 'old-ref', 'old-sess'),
                platform='Android',
            )
            bili_credential.save_login_info(cookie_path, initial)

            with patch.object(
                bili_credential.requests,
                'post',
                return_value=_FakeResponse({'code': -101, 'message': '账号未登录'}),
            ):
                ok, msg = bili_credential.renew_cookie_file(cookie_path)
                self.assertFalse(ok)
                self.assertIn('-101', msg)

            with open(cookie_path, encoding='utf-8') as f:
                still_old = json.load(f)
            self.assertEqual(still_old['token_info']['access_token'], 'old-acc')


class TestBiliupLoginSession(unittest.TestCase):
    def test_pure_python_qr_login_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            real_tmp = os.path.realpath(tmpdir)
            cookie_path = os.path.join(real_tmp, 'bili.json')
            login_info = bili_credential.build_login_info(_sample_bilibili_login_data())

            with patch.object(biliup_login, 'cookie_base_dir', return_value=real_tmp), \
                 patch.object(biliup_login, '_POLL_INTERVAL_SECONDS', 0.02), \
                 patch.object(
                     biliup_login,
                     'request_tv_qrcode',
                     return_value={'url': 'https://passport.bilibili.com/scan?auth_code=xyz', 'auth_code': 'xyz'},
                 ), \
                 patch.object(
                     biliup_login,
                     'poll_tv_qrcode',
                     side_effect=[
                         ('waiting', None, '二维码尚未确认'),
                         ('success', login_info, None),
                     ],
                 ):
                mgr = biliup_login.BiliupLoginManager()
                snap = mgr.start_session(cookie_path=cookie_path, label='tester')
                self.assertIn(snap['status'], ('waiting', 'success'))
                self.assertEqual(snap['qrcode_url'], 'https://passport.bilibili.com/scan?auth_code=xyz')

                deadline = time.time() + 3.0
                while time.time() < deadline:
                    snap = mgr.snapshot(snap['session_id'])
                    if snap['status'] == 'success':
                        break
                    time.sleep(0.02)

                self.assertEqual(snap['status'], 'success')
                self.assertTrue(os.path.isfile(cookie_path))
                self.assertIn('SESSDATA=sess-1;', bili_account_health.cookies_from_biliup_file(cookie_path))

    def test_qr_login_expired_and_stop(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            real_tmp = os.path.realpath(tmpdir)
            cookie_path = os.path.join(real_tmp, 'bili-exp.json')
            with patch.object(biliup_login, 'cookie_base_dir', return_value=real_tmp), \
                 patch.object(biliup_login, '_POLL_INTERVAL_SECONDS', 0.02), \
                 patch.object(
                     biliup_login,
                     'request_tv_qrcode',
                     return_value={'url': 'https://passport.bilibili.com/scan?auth_code=exp', 'auth_code': 'exp'},
                 ), \
                 patch.object(
                     biliup_login,
                     'poll_tv_qrcode',
                     return_value=('expired', None, '二维码已失效'),
                 ):
                mgr = biliup_login.BiliupLoginManager()
                snap = mgr.start_session(cookie_path=cookie_path)
                deadline = time.time() + 3.0
                while time.time() < deadline:
                    snap = mgr.snapshot(snap['session_id'])
                    if snap['status'] == 'expired':
                        break
                    time.sleep(0.02)
                self.assertEqual(snap['status'], 'expired')
                self.assertFalse(os.path.exists(cookie_path))

            # 验证 stop_session 立即中止轮询
            cookie_path2 = os.path.join(real_tmp, 'bili-stop.json')
            with patch.object(biliup_login, 'cookie_base_dir', return_value=real_tmp), \
                 patch.object(biliup_login, '_POLL_INTERVAL_SECONDS', 1.0), \
                 patch.object(
                     biliup_login,
                     'request_tv_qrcode',
                     return_value={'url': 'https://passport.bilibili.com/scan?auth_code=stp', 'auth_code': 'stp'},
                 ), \
                 patch.object(
                     biliup_login,
                     'poll_tv_qrcode',
                     return_value=('waiting', None, '二维码尚未确认'),
                 ):
                mgr = biliup_login.BiliupLoginManager()
                snap = mgr.start_session(cookie_path=cookie_path2)
                self.assertEqual(snap['status'], 'waiting')
                stopped = mgr.stop_session(snap['session_id'])
                self.assertEqual(stopped['status'], 'stopped')
                self.assertFalse(os.path.exists(cookie_path2))


class TestHttpFlvDownloader(unittest.TestCase):
    def test_valid_flv_stream_writes_and_renames(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, 'huya_test.flv')
            huya = Huya('h', 'https://www.huya.com/12345', 'flv')
            huya.raw_stream_url = 'https://cdn.example/live/test.flv?wsSecret=abc'

            fake_resp = _FakeResponse(chunks=[b'FL', b'V\x01\x05', b'payload-data'])
            with patch('luboman.core.live.requests.get', return_value=fake_resp) as mock_get:
                ok = huya.stream_gears_download(out_path)
                self.assertTrue(ok)
                sent_headers = mock_get.call_args.kwargs['headers']
                self.assertEqual(sent_headers['Accept-Encoding'], 'identity')

            self.assertTrue(os.path.isfile(out_path))
            self.assertFalse(os.path.exists(out_path + '.part'))
            with open(out_path, 'rb') as f:
                self.assertEqual(f.read(), b'FLV\x01\x05payload-data')

    def test_non_flv_payload_rejected_without_leftover(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, 'bad.flv')
            huya = Huya('h', 'https://www.huya.com/12345', 'flv')
            huya.raw_stream_url = 'https://cdn.example/live/test.flv'

            fake_resp = _FakeResponse(chunks=[b'<html>403 Forbidden</html>'])
            with patch('luboman.core.live.requests.get', return_value=fake_resp):
                ok = huya.http_flv_download(out_path)
                self.assertFalse(ok)

            self.assertFalse(os.path.exists(out_path))
            self.assertFalse(os.path.exists(out_path + '.part'))

    def test_mid_stream_disconnect_preserves_recorded_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, 'partial.flv')
            huya = Huya('h', 'https://www.huya.com/12345', 'flv')
            huya.raw_stream_url = 'https://cdn.example/live/test.flv'

            fake_resp = _FakeResponse(chunks=[
                b'FLV\x01\x05video-frame-1',
                requests.exceptions.ChunkedEncodingError('peer reset'),
            ])
            with patch('luboman.core.live.requests.get', return_value=fake_resp):
                ok = huya.http_flv_download(out_path)
                self.assertTrue(ok)

            self.assertTrue(os.path.isfile(out_path))
            with open(out_path, 'rb') as f:
                self.assertEqual(f.read(), b'FLV\x01\x05video-frame-1')

    def test_http_error_returns_false(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, 'err.flv')
            huya = Huya('h', 'https://www.huya.com/12345', 'flv')
            huya.raw_stream_url = 'https://cdn.example/live/test.flv'

            fake_resp = _FakeResponse(status_code=403)
            with patch('luboman.core.live.requests.get', return_value=fake_resp):
                ok = huya.http_flv_download(out_path)
                self.assertFalse(ok)
            self.assertFalse(os.path.exists(out_path))
            self.assertFalse(os.path.exists(out_path + '.part'))

    def test_stop_event_interrupts_stream_cleanly(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, 'stopped.flv')
            huya = Huya('h', 'https://www.huya.com/12345', 'flv')
            huya.raw_stream_url = 'https://cdn.example/live/test.flv'

            class _StoppableResp(_FakeResponse):
                def iter_content(self, chunk_size=65536):
                    yield b'FLV\x01\x05chunk1'
                    huya._stop_event.set()
                    yield b'should-not-write'

            with patch('luboman.core.live.requests.get', return_value=_StoppableResp()):
                ok = huya.http_flv_download(out_path)
                self.assertTrue(ok)

            with open(out_path, 'rb') as f:
                self.assertEqual(f.read(), b'FLV\x01\x05chunk1')


if __name__ == '__main__':
    unittest.main()
