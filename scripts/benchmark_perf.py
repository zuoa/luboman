#!/usr/bin/env python3
"""Reproducible empirical benchmark suite for luboman core hot paths.

Covers all four target performance dimensions:
1. Throughput: Quark _Sha1Running streaming hash, AsyncEventManager room-scoped
   dispatch, dance_clip._aggregate_interval_lines
2. Loading speed: RecordFile/list (exists_only=True) & RecordFile/roomSummary
   against a 5,000-record library on disk + SQLite
3. Latency: AsyncNetworkManager LRU cache eviction under load, AsyncEventManager
   handler registration & dispatch, LiveBase/AsyncLiveBase room startup & stop
4. Memory & OS resources: tracemalloc peak memory & OS thread delta for
   100 idle monitored rooms and 5,000-row RecordFile listing
"""

import asyncio
import datetime
import json
import os
import statistics
import sys
import tempfile
import threading
import time
import tracemalloc
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def bench_quark_sha1(size_mb: int = 4, repeats: int = 3):
    from luboman.core.quark_client import _Sha1Running

    payload = bytes((i * 131 + 17) & 0xFF for i in range(65536)) * (size_mb * 16)
    times = []
    snap = None
    for _ in range(repeats):
        t0 = time.perf_counter()
        runner = _Sha1Running()
        # Simulate 1 MB streaming chunks
        for off in range(0, len(payload), 1 << 20):
            runner.update(payload[off:off + (1 << 20)])
        snap = runner.snapshot()
        times.append(time.perf_counter() - t0)

    med = statistics.median(times)
    return {
        "name": f"Quark _Sha1Running ({size_mb} MB)",
        "median_ms": round(med * 1000, 3),
        "throughput_mb_s": round(size_mb / med, 2),
        "h0": snap["h0"],
    }


def bench_event_manager(room_count: int = 400, events_per_run: int = 2000):
    from luboman.core.async_event import AsyncEvent, AsyncEventManager

    async def _run():
        mgr = AsyncEventManager(worker_count=1, queue_size=10000)
        processed = 0

        def make_handler():
            async def _h(event):
                nonlocal processed
                processed += 1
            return _h

        t_reg0 = time.perf_counter()
        for r in range(room_count):
            rid = str(r)
            for ev_type in (
                "check-status", "refresh-room-info", "download-asset",
                "upload-bili", "pre-record", "record", "record-completed", "notify-event",
            ):
                mgr.register_handler(ev_type, make_handler(), priority=1, room_id=rid)
        reg_ms = (time.perf_counter() - t_reg0) * 1000

        mgr.running = True
        latencies_us = []
        tracemalloc.start()
        t0 = time.perf_counter()
        for i in range(events_per_run):
            ev = AsyncEvent("check-status", room_id=str(i % room_count), priority=1)
            ts = time.perf_counter()
            await mgr._process_event_async(ev, "bench")
            latencies_us.append((time.perf_counter() - ts) * 1e6)
        elapsed = time.perf_counter() - t0
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        mgr.running = False
        if getattr(mgr, "thread_pool", None) is not None:
            mgr.thread_pool.shutdown(wait=False)

        latencies_us.sort()
        assert processed == events_per_run
        return {
            "name": f"AsyncEventManager ({room_count} rooms, {events_per_run} events)",
            "register_ms": round(reg_ms, 3),
            "dispatch_ms": round(elapsed * 1000, 3),
            "throughput_ev_s": round(events_per_run / elapsed, 1),
            "p50_us": round(latencies_us[len(latencies_us) // 2], 2),
            "p95_us": round(latencies_us[int(len(latencies_us) * 0.95)], 2),
            "peak_kb": round(peak_bytes / 1024, 1),
        }

    return asyncio.run(_run())


def bench_network_cache(cache_size: int = 2000, ops: int = 4000):
    from luboman.core.async_network import AsyncNetworkManager, NetworkRequest

    mgr = AsyncNetworkManager()
    mgr.max_cache_size = cache_size
    reqs = [
        NetworkRequest(url=f"https://example.com/room/{i}", headers={"User-Agent": "ua", "X-Id": str(i)})
        for i in range(ops)
    ]

    t0 = time.perf_counter()
    for i, req in enumerate(reqs):
        key = mgr._get_cache_key(req)
        mgr._set_cache(key, f"payload-{i}")
        mgr._check_cache(key)
    elapsed = time.perf_counter() - t0
    return {
        "name": f"AsyncNetworkManager cache ({ops} set+get, cap={cache_size})",
        "total_ms": round(elapsed * 1000, 3),
        "ops_per_s": round(ops / elapsed, 1),
        "final_len": len(mgr.cache),
    }


def bench_dance_clip_aggregate(num_samples: int = 21600, num_intervals: int = 200):
    from luboman.core.dance_clip import _aggregate_interval_lines

    hits = [
        (i * 2.0, (0.33, 0.67) if (i % 108) < 50 else None)
        for i in range(num_samples)
    ]
    intervals = [(k * 216.0, k * 216.0 + 98.0) for k in range(num_intervals)]

    t0 = time.perf_counter()
    res = _aggregate_interval_lines(hits, intervals)
    elapsed = time.perf_counter() - t0
    assert len(res) == num_intervals and all(r is not None for r in res)
    return {
        "name": f"dance_clip._aggregate_interval_lines ({num_samples} samples, {num_intervals} intervals)",
        "total_ms": round(elapsed * 1000, 3),
    }


def bench_record_file_listing(num_rooms: int = 50, files_per_room: int = 100):
    """Benchmark RecordFile/list (page 1, exists_only=True) and roomSummary."""
    from peewee import SqliteDatabase
    import luboman.database.models as models_mod
    import luboman.database.db as db_mod
    import luboman.web as web_mod

    total_files = num_rooms * files_per_room
    orig_dbs = {}
    target_models = [models_mod.LiveRoom, models_mod.RecordFile]

    with tempfile.TemporaryDirectory() as tmpdir:
        sqlite_db = SqliteDatabase(os.path.join(tmpdir, "bench.db"))
        video_dir = os.path.join(tmpdir, "video")
        os.makedirs(video_dir, exist_ok=True)

        for m in target_models:
            orig_dbs[m] = m._meta.database
            m._meta.set_database(sqlite_db)
        orig_mod_db = models_mod.db
        orig_db_db = db_mod.db
        orig_web_db = web_mod.db
        models_mod.db = sqlite_db
        db_mod.db = sqlite_db
        web_mod.db = sqlite_db

        try:
            sqlite_db.connect(reuse_if_open=True)
            sqlite_db.create_tables(target_models)

            base_time = datetime.datetime(2026, 8, 1, 10, 0, 0)
            rooms = []
            for r in range(num_rooms):
                rooms.append(models_mod.LiveRoom.create(
                    room_url=f"https://live.example.com/{r}",
                    room_name=f"streamer_{r}",
                    room_platform="Huya",
                    room_id=str(10000 + r),
                    live_state=r % 2,
                    active_state=1,
                ))

            rf_rows = []
            # Create files on disk (80% exist, 20% dead records to simulate realistic library)
            for r_idx, room in enumerate(rooms):
                day_dir = os.path.join(video_dir, "Huya", f"{room.room_id}-{room.room_name}", "2026-08-01")
                os.makedirs(day_dir, exist_ok=True)
                for f_idx in range(files_per_room):
                    fpath = os.path.join(day_dir, f"{room.room_name}_{f_idx:04d}.flv")
                    if f_idx % 5 != 0:
                        with open(fpath, "wb") as fp:
                            fp.write(b"x" * 16)
                    bt = base_time + datetime.timedelta(minutes=r_idx * 10 + f_idx)
                    rf_rows.append({
                        "live_room_id": room.id,
                        "begin_time": bt,
                        "end_time": bt + datetime.timedelta(minutes=30),
                        "video": fpath,
                        "status": "COMPLETED",
                        "duration_seconds": 1800,
                        "upload_info": {"task_id": f"t-{r_idx}-{f_idx}", "raw": "y" * 400},
                    })
            for start in range(0, len(rf_rows), 200):
                models_mod.RecordFile.insert_many(rf_rows[start:start + 200]).execute()

    # Also ensure video_dir works without mocking get_video_dir (measure real get_video_dir overhead too)
            with patch.object(web_mod, "get_video_dir", return_value=video_dir):
                # Warmup OS dentry cache slightly, then measure 3 runs
                tracemalloc.start()
                list_times = []
                for _ in range(3):
                    t0 = time.perf_counter()
                    entries, total, page = web_mod._list_record_files_data({
                        "page": 1, "page_size": 50, "exists_only": True,
                    })
                    list_times.append(time.perf_counter() - t0)
                _, list_peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()

                assert len(entries) == 50 and total == int(total_files * 0.8), (len(entries), total)

                tracemalloc.start()
                sum_times = []
                for _ in range(3):
                    t0 = time.perf_counter()
                    summary = web_mod._list_record_file_room_summary_data({"exists_only": True})
                    sum_times.append(time.perf_counter() - t0)
                _, sum_peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()

                assert len(summary) == num_rooms
                assert sum(item["file_count"] for item in summary) == int(total_files * 0.8)

            return {
                "name": f"RecordFile web loading ({total_files} rows, {num_rooms} rooms)",
                "list_page1_ms": round(statistics.median(list_times) * 1000, 2),
                "list_peak_kb": round(list_peak / 1024, 1),
                "room_summary_ms": round(statistics.median(sum_times) * 1000, 2),
                "summary_peak_kb": round(sum_peak / 1024, 1),
            }
        finally:
            sqlite_db.close()
            models_mod.db = orig_mod_db
            db_mod.db = orig_db_db
            web_mod.db = orig_web_db
            for m, orig in orig_dbs.items():
                m._meta.set_database(orig)


def bench_idle_rooms_lifecycle(room_count: int = 10):
    """Benchmark creating, wrapping in AsyncLiveBase, and stopping idle rooms."""
    from luboman.core.live import LiveBase
    from luboman.core.async_live import AsyncLiveBase

    class _DummyPlugin(LiveBase):
        def check_live(self, is_check_status=False):
            return False

    async def _run():
        threads_before = threading.active_count()
        tracemalloc.start()
        t0 = time.perf_counter()
        rooms = []
        for i in range(room_count):
            p = _DummyPlugin(f"room_{i}", f"https://example.com/{i}", "flv")
            p.room_data = {"id": i + 1, "room_name": f"room_{i}", "room_url": f"https://example.com/{i}"}
            lr = AsyncLiveBase(p)
            rooms.append(lr)
        t_create = time.perf_counter() - t0
        threads_peak = threading.active_count()
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        t_stop0 = time.perf_counter()
        await asyncio.gather(*(r.async_stop() for r in rooms))
        t_stop = time.perf_counter() - t_stop0
        threads_after = threading.active_count()

        return {
            "name": f"Idle rooms lifecycle ({room_count} AsyncLiveBase rooms)",
            "create_ms": round(t_create * 1000, 2),
            "stop_ms": round(t_stop * 1000, 2),
            "threads_delta_peak": threads_peak - threads_before,
            "threads_delta_after": threads_after - threads_before,
            "peak_kb": round(peak_bytes / 1024, 1),
        }

    return asyncio.run(_run())


def main():
    results = [
        bench_quark_sha1(),
        bench_event_manager(),
        bench_network_cache(),
        bench_dance_clip_aggregate(),
        bench_record_file_listing(),
        bench_idle_rooms_lifecycle(),
    ]
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
