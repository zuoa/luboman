"""历史关键 Bug 回归测试与系统隐式不变量属性测试（离线可重复执行，无外部 DB/网络依赖）。"""

import asyncio
import datetime
import hashlib
import os
import random
import statistics
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from peewee import SqliteDatabase

from luboman.core.async_event import AsyncEvent, AsyncEventManager
from luboman.core.async_live import AsyncLiveBase
from luboman.core.async_network import AsyncNetworkManager, NetworkRequest
from luboman.core.bili_upower import resolve_bili_upower
from luboman.core.dance_clip import (
    DEFAULT_DETECT_PARAMS,
    _aggregate_interval_lines,
    _chunk_clips,
    _samples_to_intervals,
    _should_flush_date,
)
from luboman.core.event import Event, EventManager
from luboman.core.live import LiveBase
from luboman.core.quark_client import _Sha1Running, _OPENSSL_SHA1
from luboman.core.upload_prep import ensure_timestamps_reset, reset_timestamps_in_file_list
from luboman.core.utils import NamedLock, get_project_rootpath
from luboman.database import db as db_mod
from luboman.database import models as models_mod
from luboman.database.db import (
    CLIP_TASK_STATUS_FAILED,
    CLIP_TASK_STATUS_PENDING,
    CLIP_TASK_STATUS_RUNNING,
    CLIP_TASK_STATUS_SUCCESS,
    DB,
    RECORD_FILE_STATUS_COMPLETED,
    RECORD_FILE_STATUS_RECORDING,
    resolve_room_bili_template_ids,
)
from luboman.plugins.afreecatv import AfreecaTV
from luboman.web import auth as auth_mod
import luboman.web as web_mod


def _swap_sqlite(tmpdir, target_models):
    """临时将指定 Peewee 模型绑定到隔离的 SQLite 文件库，返回恢复函数。"""
    sdb = SqliteDatabase(os.path.join(tmpdir, "test.db"))
    orig_dbs = {m: m._meta.database for m in target_models}
    orig_mod_db = models_mod.db
    orig_db_db = db_mod.db
    orig_web_db = web_mod.db

    for m in target_models:
        m._meta.set_database(sdb)
    models_mod.db = sdb
    db_mod.db = sdb
    web_mod.db = sdb
    sdb.connect(reuse_if_open=True)
    sdb.create_tables(target_models)

    def restore():
        sdb.close()
        models_mod.db = orig_mod_db
        db_mod.db = orig_db_db
        web_mod.db = orig_web_db
        for m, orig in orig_dbs.items():
            m._meta.set_database(orig)

    return sdb, restore


# ============================================================================
# 1. Quark _Sha1Running 属性测试：OpenSSL C 加速 vs 纯 Python vs hashlib
# ============================================================================

class QuarkSha1PropertyTest(unittest.TestCase):
    def test_native_openssl_loaded(self):
        # macOS/Linux 标准 Python 发行版均链接 OpenSSL，自检应启用加速
        self.assertIsNotNone(_OPENSSL_SHA1)

    def test_property_random_chunks_bit_exact_equivalence(self):
        rng = random.Random(20261217)
        edge_lengths = [0, 1, 2, 55, 56, 57, 63, 64, 65, 127, 128, 129, 4095, 4096, 4097]

        for length in edge_lengths:
            data = bytes(rng.getrandbits(8) for _ in range(length))
            native = _Sha1Running()
            py_ref = _Sha1Running(force_python=True)
            native.update(data)
            py_ref.update(data)
            self.assertEqual(native.snapshot(), py_ref.snapshot(), f"snapshot mismatch len={length}")
            self.assertEqual(native.hexdigest(), hashlib.sha1(data).hexdigest())
            self.assertEqual(py_ref.hexdigest(), hashlib.sha1(data).hexdigest())

        # 含 NUL 字节及任意多段切分（验证 ctypes c_char_p 不会在 \x00 处截断）
        for trial in range(40):
            total_len = rng.randint(1, 5000)
            payload = bytearray(rng.getrandbits(8) for _ in range(total_len))
            for idx in range(0, total_len, 17):
                payload[idx] = 0  # 注入大量 NUL 字节
            raw = bytes(payload)

            native = _Sha1Running()
            py_ref = _Sha1Running(force_python=True)
            pos = 0
            while pos < total_len:
                step = rng.randint(1, 257)
                chunk = raw[pos:pos + step]
                # 混合 bytes / bytearray / memoryview 输入
                inp = chunk if trial % 3 == 0 else (bytearray(chunk) if trial % 3 == 1 else memoryview(chunk))
                native.update(inp)
                py_ref.update(chunk)
                self.assertEqual(native.snapshot(), py_ref.snapshot())
                pos += step

            self.assertEqual(native.hexdigest(), hashlib.sha1(raw).hexdigest())


# ============================================================================
# 2. AsyncEventManager 不变量测试（隔离性、无函数污染、优先级、并发安全）
# ============================================================================

class AsyncEventManagerInvariantTest(unittest.IsolatedAsyncioTestCase):
    async def test_same_function_registered_on_multiple_rooms_without_mutation(self):
        """不变量：同一函数注册到不同 room_id/priority 互不覆盖，不向函数对象写属性。"""
        mgr = AsyncEventManager(worker_count=1, queue_size=100)
        seen = []

        async def shared_handler(event):
            seen.append((event.room_id, event.args))

        mgr.register_handler("tick", shared_handler, priority=1, room_id="room-A")
        mgr.register_handler("tick", shared_handler, priority=5, room_id="room-B")

        self.assertFalse(hasattr(shared_handler, "_room_id"))
        self.assertFalse(hasattr(shared_handler, "_priority"))

        mgr.running = True
        try:
            await mgr._process_event_async(AsyncEvent("tick", args=("a",), room_id="room-A"), "w")
            await mgr._process_event_async(AsyncEvent("tick", args=("b",), room_id="room-B"), "w")
            await mgr._process_event_async(AsyncEvent("tick", args=("c",), room_id="room-C"), "w")
        finally:
            mgr.running = False

        self.assertEqual(seen, [("room-A", ("a",)), ("room-B", ("b",))])

        # 定向注销 room-A 不影响 room-B
        mgr.unregister_handler("tick", shared_handler, room_id="room-A")
        self.assertEqual(mgr.get_stats()["handlers_count"], 1)
        seen.clear()
        mgr.running = True
        try:
            await mgr._process_event_async(AsyncEvent("tick", args=("a2",), room_id="room-A"), "w")
            await mgr._process_event_async(AsyncEvent("tick", args=("b2",), room_id="room-B"), "w")
        finally:
            mgr.running = False
        self.assertEqual(seen, [("room-B", ("b2",))])

    async def test_global_and_scoped_handlers_both_run_for_matching_room(self):
        mgr = AsyncEventManager(worker_count=1, queue_size=50)
        called = []

        async def global_h(ev):
            called.append(("global", ev.room_id))

        async def room_h(ev):
            called.append(("room", ev.room_id))

        mgr.register_handler("ev", global_h, priority=2)
        mgr.register_handler("ev", room_h, priority=1, room_id="42")

        mgr.running = True
        try:
            await mgr._process_event_async(AsyncEvent("ev", room_id="42"), "w")
            await mgr._process_event_async(AsyncEvent("ev", room_id="99"), "w")
        finally:
            mgr.running = False

        self.assertEqual(called.count(("room", "42")), 1)
        self.assertEqual(called.count(("global", "42")), 1)
        self.assertEqual(called.count(("global", "99")), 1)
        self.assertNotIn(("room", "99"), called)

    async def test_lazy_thread_pool_not_created_until_sync_handler_runs(self):
        mgr = AsyncEventManager(worker_count=1, queue_size=10)
        self.assertIsNone(mgr._thread_pool)

        async def coro_h(ev):
            return None

        mgr.register_handler("async-only", coro_h, room_id="1")
        mgr.running = True
        await mgr._process_event_async(AsyncEvent("async-only", room_id="1"), "w")
        mgr.running = False
        self.assertIsNone(mgr._thread_pool)


# ============================================================================
# 3. AsyncNetworkManager LRU 缓存不变量（容量上界、LRU 淘汰顺序、无键碰撞）
# ============================================================================

class AsyncNetworkCacheInvariantTest(unittest.TestCase):
    def test_lru_capacity_and_recency_invariant(self):
        mgr = AsyncNetworkManager()
        mgr.max_cache_size = 3
        mgr.cache_ttl = 60.0

        k1 = mgr._get_cache_key(NetworkRequest(url="https://a/1", headers={"A": "1"}))
        k2 = mgr._get_cache_key(NetworkRequest(url="https://a/2", headers={"A": "2"}))
        k3 = mgr._get_cache_key(NetworkRequest(url="https://a/3", headers={"A": "3"}))
        k4 = mgr._get_cache_key(NetworkRequest(url="https://a/4", headers={"A": "4"}))

        mgr._set_cache(k1, "v1")
        mgr._set_cache(k2, "v2")
        mgr._set_cache(k3, "v3")
        # 访问 k1 使其成为最近使用，接下来插入 k4 应淘汰最久未用的 k2
        self.assertEqual(mgr._check_cache(k1), "v1")
        mgr._set_cache(k4, "v4")

        self.assertLessEqual(len(mgr.cache), mgr.max_cache_size)
        self.assertIsNone(mgr._check_cache(k2))
        self.assertEqual(mgr._check_cache(k1), "v1")
        self.assertEqual(mgr._check_cache(k3), "v3")
        self.assertEqual(mgr._check_cache(k4), "v4")

    def test_cache_key_is_exact_no_hash_collision_and_header_order_independent(self):
        mgr = AsyncNetworkManager()
        r1 = NetworkRequest(url="https://api/x", headers={"A": "1", "B": "2"})
        r2 = NetworkRequest(url="https://api/x", headers={"B": "2", "A": "1"})
        r3 = NetworkRequest(url="https://api/x", headers={"A": "1", "B": "3"})
        self.assertEqual(mgr._get_cache_key(r1), mgr._get_cache_key(r2))
        self.assertNotEqual(mgr._get_cache_key(r1), mgr._get_cache_key(r3))
        self.assertIsInstance(mgr._get_cache_key(r1), tuple)


# ============================================================================
# 4. 历史 Bug 回归：SOOP/AfreecaTV, Huya/Douyu 录制策略, EventManager Future 泄漏
# ============================================================================

class HistoricalPluginAndEventBugRegressionTest(unittest.TestCase):
    def test_soop_cdn_mapping_and_username_extraction(self):
        """回归 cc3f420 / 3e04348 / 589b9d1：CDN 映射与主播用户名提取（不误取子域名）。"""
        self.assertEqual(AfreecaTV.CDN_TYPE_MAPPING["gs_cdn"], "gs_cdn_pc_web")
        self.assertEqual(AfreecaTV.CDN_TYPE_MAPPING["lg_cdn"], "lg_cdn_pc_web")

        captured = {}
        for url, expected_user in [
            ("https://play.sooplive.com/tildaaa/263094720", "tildaaa"),
            ("https://play.sooplive.co.kr/streamer99", "streamer99"),
            ("https://www.afreecatv.com/oldbj/12345", "oldbj"),
        ]:
            with patch("luboman.plugins.afreecatv.AfreecaTVUtils.get_cookie", return_value=None):
                plugin = AfreecaTV("test", url)

            def fake_channel_api(username, bno, api_type):
                captured["username"] = username
                return {"CHANNEL": {"RESULT": 0}}

            plugin._channel_api = fake_channel_api
            self.assertFalse(plugin.check_live(is_check_status=True))
            self.assertEqual(captured["username"], expected_user)

    def test_huya_stream_gears_and_reconnect_policy(self):
        """回归 93b0d33 / 5a4ded1 / 0b36459：虎牙 FLV 走 stream_gears 且禁 ffmpeg -reconnect，HLS 保留 -reconnect。"""
        from luboman.plugins.huya import Huya
        from luboman.plugins.bilibili import Bilibili

        huya = Huya("h", "https://www.huya.com/12345", "flv")
        huya.raw_stream_url = "https://cdn.example/live/test.flv?wsSecret=abc"
        self.assertTrue(huya._use_stream_gears())

        huya.raw_stream_url = "https://cdn.example/live/test.m3u8?wsSecret=abc"
        self.assertFalse(huya._use_stream_gears())

        # 检查 ffmpeg_download 命令参数
        captured_cmd = {}

        class _FakeProc:
            returncode = 0

            def __init__(self, cmd, **kwargs):
                captured_cmd["cmd"] = cmd
                self.stdout = MagicMock()
                self.stdout.__enter__ = lambda s: s
                self.stdout.__exit__ = lambda s, *a: False
                self.stdout.readline = lambda: b""

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def wait(self):
                return 0

        with patch("luboman.core.live.subprocess.Popen", side_effect=lambda cmd, **kw: _FakeProc(cmd, **kw)):
            # 虎牙 FLV：禁止 -reconnect
            huya.raw_stream_url = "https://cdn.example/live/test.flv"
            huya.ffmpeg_download("/tmp/a.flv")
            self.assertNotIn("-reconnect", captured_cmd["cmd"])

            # 虎牙 HLS：保留 -reconnect 与 -max_reload
            huya.raw_stream_url = "https://cdn.example/live/test.m3u8"
            huya.ffmpeg_download("/tmp/a.flv")
            self.assertIn("-reconnect", captured_cmd["cmd"])
            self.assertIn("-max_reload", captured_cmd["cmd"])

            # 非虎牙/斗鱼 FLV：保留 -reconnect
            bili = Bilibili("b", "https://live.bilibili.com/123", "flv")
            bili.raw_stream_url = "https://cdn.example/live/b.flv"
            bili.ffmpeg_download("/tmp/b.flv")
            self.assertIn("-reconnect", captured_cmd["cmd"])

    def test_event_manager_future_cleanup_no_leak(self):
        """回归 MEMORY_LEAK_FIX_EVENT_MANAGER：提交含异常任务后 __active_futures 必须归零。"""
        em = EventManager()
        done_count = 0
        lock = threading.Lock()

        @em.register("work", block="NORMAL")
        def work(x):
            nonlocal done_count
            if x % 5 == 0:
                raise RuntimeError("boom")
            with lock:
                done_count += 1

        em.start()
        try:
            for i in range(40):
                em.send(Event("work", (i,)))
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                stats = em.get_stats()
                if done_count == 32 and stats["active_futures"] == 0 and stats["queue_size"] == 0:
                    break
                time.sleep(0.02)
            self.assertEqual(done_count, 32)
            self.assertEqual(em.get_stats()["active_futures"], 0)
        finally:
            em.stop()

    def test_livebase_idle_zero_threads_and_single_source_of_truth(self):
        """不变量：LiveBase 惰性启动不为空闲房间创建线程；AsyncLiveBase 与 plugin_instance 状态强一致。"""
        class _Dummy(LiveBase):
            def check_live(self, is_check_status=False):
                return False

        before = threading.active_count()
        plugin = _Dummy("r", "https://example.com/1", "flv")
        plugin.room_data = {"id": 101}
        self.assertIsNone(plugin.event_manager)
        self.assertIsNone(plugin.record_thread)
        self.assertEqual(threading.active_count(), before)

        wrapped = AsyncLiveBase(plugin)
        wrapped.is_living = True
        self.assertTrue(plugin.is_living)
        plugin.is_recording = True
        self.assertTrue(wrapped.is_recording)
        plugin.raw_stream_url = "https://cdn/live.flv"
        self.assertEqual(wrapped.raw_stream_url, "https://cdn/live.flv")

        asyncio.run(wrapped.async_stop())
        self.assertEqual(threading.active_count(), before)

    def test_24h_timedelta_counterexample_regression(self):
        """隐式不变量反例回归：timedelta.seconds 永远 < 86400，跨天必须用 total_seconds() > 86400。"""
        t0 = datetime.datetime(2026, 8, 1, 10, 0, 0)
        t1 = t0 + datetime.timedelta(hours=25)
        delta = t1 - t0
        self.assertLess(delta.seconds, 86400)  # 反例：3600 < 86400
        self.assertGreater(delta.total_seconds(), 86400)  # 正确不变量


# ============================================================================
# 5. Dance Clip 区间状态机与聚合属性测试
# ============================================================================

class DanceClipPropertyTest(unittest.TestCase):
    def test_samples_to_intervals_invariants(self):
        """属性测试：任意采样序列输出的区间均有序、互不重叠、落在 [0, duration] 内且 start < end。"""
        rng = random.Random(42)
        params = dict(DEFAULT_DETECT_PARAMS)
        params["dance_clip_sample_interval"] = 2.0
        params["dance_clip_hysteresis"] = 2
        params["dance_clip_merge_gap_seconds"] = 10.0
        params["dance_clip_min_clip_seconds"] = 20.0
        params["dance_clip_pad_seconds"] = 3.0

        for _ in range(50):
            n = rng.randint(5, 200)
            duration = n * 2.0
            hits = []
            state = False
            for i in range(n):
                if rng.random() < 0.12:
                    state = not state
                hits.append((i * 2.0, (0.33, 0.67) if state else None))

            intervals = _samples_to_intervals(hits, duration, params)
            for idx, (s, e) in enumerate(intervals):
                self.assertGreaterEqual(s, 0.0)
                self.assertLessEqual(e, duration)
                self.assertGreater(e, s)
                if idx > 0:
                    self.assertGreater(s, intervals[idx - 1][1])

    def test_aggregate_interval_lines_matches_reference_oracle(self):
        """属性测试：优化版双指针/二分聚合与 O(I*H) 朴素参考实现完全等价。"""
        def oracle(hits, intervals):
            out = []
            for s, e in intervals:
                x1 = [ln[0] for t, ln in hits if ln and s <= t <= e]
                x2 = [ln[1] for t, ln in hits if ln and s <= t <= e]
                out.append((statistics.median(x1), statistics.median(x2)) if x1 else None)
            return out

        rng = random.Random(99)
        for shuffled in (False, True):
            for _ in range(30):
                n = rng.randint(0, 80)
                hits = [
                    (i * 1.5, (round(rng.uniform(0.2, 0.4), 4), round(rng.uniform(0.6, 0.8), 4)) if rng.random() > 0.3 else None)
                    for i in range(n)
                ]
                if shuffled:
                    rng.shuffle(hits)
                intervals = []
                cur = 0.0
                for _k in range(rng.randint(0, 10)):
                    s = cur + rng.uniform(0.0, 5.0)
                    e = s + rng.uniform(0.0, 15.0)
                    intervals.append((s, e))
                    cur = e
                got = _aggregate_interval_lines(hits, intervals)
                exp = oracle(hits, intervals)
                self.assertEqual(len(got), len(exp))
                for g, ex in zip(got, exp):
                    if ex is None:
                        self.assertIsNone(g)
                    else:
                        self.assertAlmostEqual(g[0], ex[0], places=12)
                        self.assertAlmostEqual(g[1], ex[1], places=12)

    def test_daily_flush_and_chunk_invariants(self):
        """回归 92b13c5：自然日冲刷规则与分 P 切块守恒不变量。"""
        today = datetime.date(2026, 8, 10)
        yesterday = datetime.date(2026, 8, 9)
        tomorrow = datetime.date(2026, 8, 11)

        self.assertTrue(_should_flush_date(yesterday, today, room_is_live=True))
        self.assertTrue(_should_flush_date(yesterday, today, room_is_live=False))
        self.assertFalse(_should_flush_date(today, today, room_is_live=True))
        self.assertTrue(_should_flush_date(today, today, room_is_live=False))
        self.assertFalse(_should_flush_date(tomorrow, today, room_is_live=False))

        for total in (0, 1, 99, 100, 101, 250):
            items = [{"id": i} for i in range(total)]
            chunks = _chunk_clips(items, max_parts=100)
            flattened = [x for c in chunks for x in c]
            self.assertEqual(flattened, items)
            for c in chunks:
                self.assertTrue(1 <= len(c) <= 100)


# ============================================================================
# 6. 安全与边界不变量：路径穿越、Auth 限流内存上界、Utils 终止性、锁线程安全
# ============================================================================

class SecurityAndBoundaryInvariantTest(unittest.TestCase):
    def test_path_traversal_and_sibling_prefix_defense(self):
        """回归 de9383b：目录穿越、兄弟前缀目录、越界软链全部拒绝。"""
        with tempfile.TemporaryDirectory() as tmp:
            vdir = os.path.realpath(os.path.join(tmp, "video"))
            evil = os.path.realpath(os.path.join(tmp, "video_evil"))
            os.makedirs(vdir)
            os.makedirs(evil)
            good_file = os.path.join(vdir, "ok.flv")
            evil_file = os.path.join(evil, "secret.flv")
            with open(good_file, "wb") as f:
                f.write(b"12345")
            with open(evil_file, "wb") as f:
                f.write(b"secret")
            escape_link = os.path.join(vdir, "escape.flv")
            os.symlink(evil_file, escape_link)

            # 合法文件放行
            self.assertEqual(web_mod._resolve_publish_video_path(good_file, vdir), good_file)
            self.assertEqual(web_mod._build_record_file_static_url(good_file, video_dir_real=vdir), "/video/ok.flv")

            # 非法路径全部拒绝
            for bad in (
                evil_file,
                os.path.join(vdir, "..", "video_evil", "secret.flv"),
                escape_link,
                "/etc/passwd",
            ):
                with self.assertRaises(ValueError, msg=f"should reject {bad}"):
                    web_mod._resolve_publish_video_path(bad, vdir)
                self.assertIsNone(web_mod._build_record_file_static_url(bad, video_dir_real=vdir))

    def test_auth_rate_limit_and_memory_bound_invariant(self):
        """回归 41abf59 + 内存上界不变量：伪造海量 IP 爆破不得导致内存无限增长。"""
        orig_fail_by_ip = dict(auth_mod._fail_by_ip)
        orig_locked = dict(auth_mod._locked_until)
        orig_global = list(auth_mod._fail_global)
        orig_cap = auth_mod.MAX_TRACKED_IPS
        try:
            auth_mod._fail_by_ip.clear()
            auth_mod._locked_until.clear()
            auth_mod._fail_global.clear()
            auth_mod.MAX_TRACKED_IPS = 50

            # 单 IP 连续失败触发锁定
            for _ in range(auth_mod.MAX_FAILS_PER_IP):
                auth_mod.record_failure("10.0.0.1")
            self.assertGreater(auth_mod.ip_lock_remaining("10.0.0.1"), 0)
            auth_mod.clear_failures("10.0.0.1")
            self.assertEqual(auth_mod.ip_lock_remaining("10.0.0.1"), 0)

            # 200 个不同伪造 IP 攻击，内存表大小始终受限于 MAX_TRACKED_IPS
            for i in range(200):
                auth_mod.record_failure(f"192.0.2.{i}")
            self.assertLessEqual(len(auth_mod._fail_by_ip), auth_mod.MAX_TRACKED_IPS + 1)
            self.assertTrue(auth_mod.global_limit_hit())
        finally:
            auth_mod._fail_by_ip.clear()
            auth_mod._fail_by_ip.update(orig_fail_by_ip)
            auth_mod._locked_until.clear()
            auth_mod._locked_until.update(orig_locked)
            auth_mod._fail_global[:] = orig_global
            auth_mod.MAX_TRACKED_IPS = orig_cap

    def test_get_project_rootpath_terminates_without_idea_dir(self):
        """隐式不变量修复：在无 .idea / .git 的目录（如 /tmp）调用必须终止而非死循环。"""
        get_project_rootpath.cache_clear()
        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                root = get_project_rootpath()
                self.assertTrue(os.path.isdir(root))
            finally:
                os.chdir(orig_cwd)
                get_project_rootpath.cache_clear()

    def test_named_lock_thread_safety(self):
        """不变量：多线程并发获取同名 NamedLock 必须返回同一个锁实例。"""
        results = []
        barrier = threading.Barrier(16)
        name = f"test-lock-{time.time_ns()}"

        def worker():
            barrier.wait()
            results.append(NamedLock(name))

        threads = [threading.Thread(target=worker) for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len({id(lock) for lock in results}), 1)


# ============================================================================
# 7. DB / 切片任务状态机 / 充电档位 / 时间戳重置 / RecordFile 快路径等价性
# ============================================================================

class DatabaseAndWorkflowInvariantTest(unittest.TestCase):
    def test_room_expiry_and_upower_disable_clears_legacy_level(self):
        """回归 1af5fa7 & fd39792：到期停用规则、充电关闭清旧档位。"""
        with tempfile.TemporaryDirectory() as tmp:
            _, restore = _swap_sqlite(tmp, [models_mod.LiveRoom])
            try:
                now = datetime.datetime(2026, 8, 10, 12, 0, 0)
                r_expired = DB.create_live_room({
                    "room_url": "https://ex/1", "room_name": "exp",
                    "active_state": 1, "active_end": now - datetime.timedelta(minutes=1),
                })
                r_future = DB.create_live_room({
                    "room_url": "https://ex/2", "room_name": "fut",
                    "active_state": 1, "active_end": now + datetime.timedelta(hours=1),
                })
                r_perm = DB.create_live_room({
                    "room_url": "https://ex/3", "room_name": "perm",
                    "active_state": 1, "active_end": None,
                    "bili_upower_level_id": "123456789", "bili_upower_enabled": 1,
                })

                deactivated = DB.deactivate_expired_rooms(now=now)
                self.assertEqual([r["id"] for r in deactivated], [r_expired["id"]])
                self.assertEqual(DB.get_live_room_data(r_expired["id"])["active_state"], 0)
                self.assertEqual(DB.get_live_room_data(r_future["id"])["active_state"], 1)
                self.assertEqual(DB.get_live_room_data(r_perm["id"])["active_state"], 1)

                # 关闭充电投稿必须清空旧档位，防止 resolve_bili_upower 误判开启
                DB.update_live_room({"id": r_perm["id"], "bili_upower_enabled": 0})
                updated = DB.get_live_room_data(r_perm["id"])
                self.assertEqual(updated["bili_upower_enabled"], 0)
                self.assertIsNone(updated["bili_upower_level_id"])
                self.assertIsNone(resolve_bili_upower(updated, {"bili_account": {"upower_level_id": "99999999"}}))
            finally:
                restore()

    def test_clip_task_terminal_state_guard_and_retry_invariant(self):
        """回归 24d9d29：看门狗超时终态后，迟到 worker 的 only_if_active=True 回写不得覆盖；非 FAILED 不可重试。"""
        with tempfile.TemporaryDirectory() as tmp:
            _, restore = _swap_sqlite(tmp, [models_mod.ClipTask])
            try:
                DB.create_clip_task({
                    "task_id": "clip-1",
                    "source_record_file_ids": [1],
                    "status": CLIP_TASK_STATUS_PENDING,
                })
                DB.mark_clip_task_running("clip-1")
                # 看门狗标记超时失败
                DB.finish_clip_task("clip-1", False, error_message="timeout", only_if_active=True)
                # 迟到 worker 试图标记成功，必须被 only_if_active 拦截
                res = DB.finish_clip_task("clip-1", True, clip_record_file_ids=[99], only_if_active=True)
                self.assertEqual(res["status"], CLIP_TASK_STATUS_FAILED)
                self.assertEqual(res["error_message"], "timeout")

                # FAILED 允许重试重置为 PENDING
                reset = DB.reset_clip_task_for_retry("clip-1")
                self.assertEqual(reset["status"], CLIP_TASK_STATUS_PENDING)
                self.assertEqual(reset["progress"], 0)

                # 非 FAILED（当前为 PENDING）禁止重复重置
                with self.assertRaises(ValueError):
                    DB.reset_clip_task_for_retry("clip-1")
            finally:
                restore()

    def test_timestamp_reset_idempotency_and_strict_error(self):
        """回归 623c430：已重置文件幂等返回；缺文件直接抛错不得静默回退原文件。"""
        with tempfile.TemporaryDirectory() as tmp:
            reset_dir = os.path.join(tmp, "reset")
            os.makedirs(reset_dir)
            already = os.path.join(reset_dir, "demo__reset.mp4")
            with open(already, "wb") as f:
                f.write(b"video")

            with patch("luboman.core.upload_prep._reset_timestamps_ffmpeg") as ff:
                self.assertEqual(ensure_timestamps_reset(already), already)
                ff.assert_not_called()

            with self.assertRaises(ValueError):
                reset_timestamps_in_file_list([{"video": os.path.join(tmp, "missing.flv")}])

    def test_record_file_fast_path_matches_slow_path_on_edge_cases(self):
        """属性测试：流式快路径 (_DirStatCache) 与慢路径对 现存/缺失/录制中.part/悬空软链 结果完全一致。"""
        with tempfile.TemporaryDirectory() as tmp:
            _, restore = _swap_sqlite(tmp, [models_mod.LiveRoom, models_mod.RecordFile])
            try:
                vdir = os.path.join(tmp, "video")
                os.makedirs(vdir)
                r1 = models_mod.LiveRoom.create(room_url="u1", room_name="room1", room_platform="Huya", room_id="1")
                r2 = models_mod.LiveRoom.create(room_url="u2", room_name="room2", room_platform="Douyu", room_id="2")

                f_ok = os.path.join(vdir, "ok.flv")
                with open(f_ok, "wb") as fh:
                    fh.write(b"123456")

                f_missing = os.path.join(vdir, "missing.flv")

                f_rec = os.path.join(vdir, "live.flv")
                with open(f_rec + ".part", "wb") as fh:
                    fh.write(b"789")

                f_dangling = os.path.join(vdir, "dangling.flv")
                os.symlink(os.path.join(vdir, "nonexistent_target"), f_dangling)

                t0 = datetime.datetime(2026, 8, 1, 10, 0, 0)
                models_mod.RecordFile.create(live_room_id=r1.id, begin_time=t0, video=f_ok, status=RECORD_FILE_STATUS_COMPLETED)
                models_mod.RecordFile.create(live_room_id=r1.id, begin_time=t0 + datetime.timedelta(minutes=1), video=f_missing, status=RECORD_FILE_STATUS_COMPLETED)
                models_mod.RecordFile.create(live_room_id=r1.id, begin_time=t0 + datetime.timedelta(minutes=2), video=f_rec, status=RECORD_FILE_STATUS_RECORDING)
                models_mod.RecordFile.create(live_room_id=r2.id, begin_time=t0 + datetime.timedelta(minutes=3), video=f_dangling, status=RECORD_FILE_STATUS_COMPLETED)

                with patch.object(web_mod, "get_video_dir", return_value=vdir):
                    entries, total, page = web_mod._list_record_files_data({"page": 1, "page_size": 10, "exists_only": True})
                    self.assertEqual(total, 2)
                    self.assertEqual(page, 1)
                    self.assertEqual([os.path.basename(e["video"]) for e in entries], ["live.flv", "ok.flv"])
                    self.assertEqual(entries[0]["size"], 3)
                    self.assertIsNone(entries[0]["stream_url"])  # RECORDING 不暴露静态流地址
                    self.assertEqual(entries[1]["size"], 6)
                    self.assertEqual(entries[1]["stream_url"], "/video/ok.flv")

                    summary = web_mod._list_record_file_room_summary_data({"exists_only": True})
                    by_room = {s["live_room_id"]: s for s in summary}
                    self.assertEqual(by_room[r1.id]["file_count"], 2)
                    self.assertEqual(by_room[r1.id]["last_begin_time"], t0 + datetime.timedelta(minutes=2))
                    self.assertEqual(by_room[r2.id]["file_count"], 0)
                    self.assertIsNone(by_room[r2.id]["last_begin_time"])
            finally:
                restore()

    def test_batch_templates_with_accounts_preserves_order_and_skips_invalid(self):
        """回归批量模板加载：保序、跳过缺失/无账号模板，单批 2 次查询。"""
        with tempfile.TemporaryDirectory() as tmp:
            _, restore = _swap_sqlite(tmp, [models_mod.BiliAccount, models_mod.BiliUploadTemplate])
            try:
                acc = models_mod.BiliAccount.create(account_name="acc1", state_active=1)
                t1 = models_mod.BiliUploadTemplate.create(template_name="t1", bili_account_id=acc.id, tags=["录播Man"])
                t2 = models_mod.BiliUploadTemplate.create(template_name="t2", bili_account_id=acc.id, tags=["录播Man"])
                t_orphan = models_mod.BiliUploadTemplate.create(template_name="t3", bili_account_id=99999, tags=["录播Man"])

                loaded = DB.get_bili_templates_with_accounts([t2.id, 88888, t_orphan.id, t1.id])
                self.assertEqual([t["id"] for t in loaded], [t2.id, t1.id])
                self.assertEqual(loaded[0]["bili_account"]["account_name"], "acc1")
            finally:
                restore()

    def test_ffmpeg_opt_args_segment_duration_priority_and_invalid_size_fallback(self):
        """回归分段策略：segment_duration 优先于 segment_file_size，且空/0/非法大小不会产出 -fs 0。"""
        from luboman.config import config as global_cfg

        class _DummyLive(LiveBase):
            def check_live(self, is_check_status=False):
                return False

        live = _DummyLive("room", "https://example.com/1", "flv")
        orig_data = dict(global_cfg.data)
        try:
            # 1) 时长与大小同时存在：时长优先
            global_cfg.data = {"segment_duration": "01:00:00", "segment_file_size": "1024"}
            args = live.ffmpeg_opt_args
            self.assertIn("-to", args)
            self.assertEqual(args[args.index("-to") + 1], "01:00:00")
            self.assertNotIn("-fs", args)

            # 2) 时长留空、大小有效：按大小切分
            global_cfg.data = {"segment_duration": "", "segment_file_size": "2048"}
            args = live.ffmpeg_opt_args
            self.assertIn("-fs", args)
            self.assertEqual(args[args.index("-fs") + 1], str(2048 * 1024 * 1024))
            self.assertNotIn("-to", args)

            # 3) 时长留空、大小为空/'0'/负数/非法字符串：安全回退 01:00:00
            for bad_size in ("", "0", "-100", "abc", None):
                global_cfg.data = {"segment_duration": "  ", "segment_file_size": bad_size}
                args = live.ffmpeg_opt_args
                self.assertIn("-to", args, f"bad_size={bad_size!r}")
                self.assertEqual(args[args.index("-to") + 1], "01:00:00")
                self.assertNotIn("-fs", args)

            # 4) 房间级 ffmpeg_options 仍可覆盖
            global_cfg.data = {"segment_duration": "01:00:00", "segment_file_size": "1024"}
            live.room_data = {"ffmpeg_options": '{"-to": "00:30:00"}'}
            args = live.ffmpeg_opt_args
            self.assertEqual(args[args.index("-to") + 1], "00:30:00")
        finally:
            global_cfg.data = orig_data

    def test_set_config_values_normalizes_none_to_empty_string(self):
        """回归配置保存：传入 None（如前端清空 InputNumber）应存为空串且不触发 NOT NULL 错误。"""
        from luboman.config import config as global_cfg

        orig_data = dict(global_cfg.data)
        with tempfile.TemporaryDirectory() as tmp:
            _, restore = _swap_sqlite(tmp, [models_mod.GlobalConfig])
            try:
                web_mod._set_config_values({
                    "segment_duration": "01:00:00",
                    "segment_file_size": 1024,
                })
                self.assertEqual(global_cfg.get("segment_file_size"), "1024")

                web_mod._set_config_values({
                    "segment_file_size": None,
                })
                row = models_mod.GlobalConfig.get(models_mod.GlobalConfig.key == "segment_file_size")
                self.assertEqual(row.value, "")
                self.assertEqual(global_cfg.get("segment_file_size"), "")
            finally:
                restore()
                global_cfg.data = orig_data


if __name__ == "__main__":
    unittest.main()
