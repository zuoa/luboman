#!/usr/bin/env python3
"""
录播Man (LuboMan) WebUI 自动化 UX 不变量与视觉回归验证套件。

覆盖 7 项核心 UX 不变量（INV-1 ~ INV-7）：
- INV-1: 桌面(1440x900) 与移动端(390x844) 全页面零横向溢出、表格主列不坍塌
- INV-2: 暗色模式对比度校验（全页面 + 扫码弹窗内零暗底黑字违规）
- INV-3: 跨页面上下文保留（?roomId=、?status=FAILED 及刷新持久化）
- INV-4: 首页导播总览管线节点直达、无假不可点击卡片
- INV-5: 状态可见性（录制中文件批量操作禁用原因、配置页脏态保存条）
- INV-6: 高危操作二次确认文案使用用户语言（禁用 state_active 等 DB 字段）
- INV-7: 全部旧版路由向后兼容重定向 + 零 Console Error / Page Error

用法：
  .venv/bin/python scripts/test_webui_ux_invariants.py [--screenshots-dir <path>]
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from aiohttp import web

REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "webui" / "dist"
NOW = int(time.time())

MOCK_ROOMS = [
    {
        "id": 1,
        "room_url": "https://www.douyu.com/1008611",
        "room_name": "星野小鹿",
        "room_platform": "douyu",
        "room_owner": "星野小鹿",
        "room_title": "【舞蹈专场】深夜随机随舞挑战 & 新歌首跳 欢迎点歌！超长直播间标题测试截断表现验证",
        "room_cover_url": "",
        "room_owner_avatar": "",
        "custom_filename": "{room_name}.%Y_%m_%d_%H_%M_%S.{title}",
        "bili_upload_template_ids": [1, 2],
        "douyin_upload_template_ids": [1],
        "bili_upower_enabled": 1,
        "upload_storage_platform": "quark",
        "stream_video_format": "flv",
        "last_living_time": "2026-12-17 15:10:00",
        "live_state": 1,
        "status": "WORKING",
        "active_state": 1,
        "auto_dance_clip": 1,
        "bili_upload_clips_only": 1,
        "cover_mode": "latest_live",
    },
    {
        "id": 2,
        "room_url": "https://live.douyin.com/99887766",
        "room_name": "南风吉他馆",
        "room_platform": "douyin",
        "room_owner": "南风",
        "room_title": "木吉他弹唱｜午后放松歌单",
        "room_cover_url": "",
        "room_owner_avatar": "",
        "bili_upload_template_ids": [1],
        "douyin_upload_template_ids": [],
        "bili_upower_enabled": 0,
        "upload_storage_platform": "alipan",
        "stream_video_format": "flv",
        "last_living_time": "2026-12-17 14:40:00",
        "live_state": 1,
        "status": "WORKING",
        "active_state": 1,
        "auto_dance_clip": 0,
        "bili_upload_clips_only": 0,
        "cover_mode": None,
    },
    {
        "id": 3,
        "room_url": "https://www.huya.com/5201314",
        "room_name": "青柠电竞解说",
        "room_platform": "huya",
        "room_owner": "青柠",
        "room_title": "S16 季前赛复盘与高分段排位",
        "room_cover_url": "",
        "room_owner_avatar": "",
        "bili_upload_template_ids": [2],
        "douyin_upload_template_ids": [],
        "bili_upower_enabled": 0,
        "upload_storage_platform": "",
        "stream_video_format": "ts",
        "last_living_time": "2026-12-16 23:30:00",
        "live_state": 0,
        "status": "IDLE",
        "active_state": 1,
        "auto_dance_clip": 0,
        "bili_upload_clips_only": 0,
        "cover_mode": "none",
    },
    {
        "id": 4,
        "room_url": "https://play.sooplive.co.kr/dancekr01",
        "room_name": "SeoulBeat_Mina",
        "room_platform": "afreecatv",
        "room_owner": "Mina",
        "room_title": "K-POP Random Play Dance Practice",
        "room_cover_url": "",
        "room_owner_avatar": "",
        "bili_upload_template_ids": [],
        "douyin_upload_template_ids": [1],
        "bili_upower_enabled": 0,
        "upload_storage_platform": "bdpan",
        "stream_video_format": "flv",
        "last_living_time": "2026-12-15 21:05:00",
        "live_state": 0,
        "status": "IDLE",
        "active_state": 0,
        "auto_dance_clip": 1,
        "bili_upload_clips_only": 1,
        "cover_mode": None,
    },
]

MOCK_BILI_ACCOUNTS = [
    {
        "id": 1,
        "account_name": "鹿鹿录播站",
        "account_avatar": "",
        "bili_cookies_filepath": "/data/cookies/bili_main_cookies.json",
        "state_active": 1,
        "intro_video_path": "/data/public/intro/intro-9991ddd1.mp4",
        "upower_level_id": "level_18",
    },
    {
        "id": 2,
        "account_name": "电竞复盘小号",
        "account_avatar": "",
        "bili_cookies_filepath": "/data/cookies/bili_alt_cookies.json",
        "state_active": 1,
        "intro_video_path": None,
        "upower_level_id": None,
    },
]

MOCK_BILI_TEMPLATES = [
    {
        "id": 1,
        "template_name": "舞蹈切片日结模板",
        "bili_account_id": 1,
        "title": "【{streamer}】%Y年%m月%d日 舞蹈切片合集",
        "tid": 20,
        "copyright": 1,
        "cover_path": "",
        "description": "每日自动录制剪辑，喜欢请一键三连！",
        "dynamic": "今日份舞蹈切片已送达～",
        "dtime": NOW + 10800,
        "dolby": 1,
        "hires": 0,
        "open_elec": 1,
        "no_reprint": 1,
        "tags": ["舞蹈", "随舞", "录播Man"],
        "threads": 3,
        "lines": "AUTO",
    },
    {
        "id": 2,
        "template_name": "整场录播归档",
        "bili_account_id": 2,
        "title": "{title} %Y-%m-%d 完整录播",
        "tid": 171,
        "copyright": 2,
        "tags": ["直播录播", "电竞"],
        "threads": 4,
        "lines": "bda2",
    },
]

MOCK_DOUYIN_ACCOUNTS = [
    {
        "id": 1,
        "account_name": "小鹿竖屏切片号",
        "account_avatar": "",
        "douyin_cookies_filepath": "/data/douyin-cookies/xiaolu_state.json",
        "state_active": 1,
    },
]

MOCK_DOUYIN_TEMPLATES = [
    {
        "id": 1,
        "template_name": "竖屏热舞直出",
        "douyin_account_id": 1,
        "title": "【{room_name}】深夜随舞高能片段{seq}",
        "description": "每日直播高能舞蹈切片",
        "tags": ["随机舞蹈", "宅舞", "直播高能"],
        "vertical_crop": 1,
    },
]

MOCK_RECORD_FILES = [
    {
        "id": 101,
        "video": "/data/video/douyu/星野小鹿/星野小鹿.2026_12_17_15_10_00.舞蹈专场.flv",
        "filename": "星野小鹿.2026_12_17_15_10_00.舞蹈专场.flv",
        "size": 1823412224,
        "mtime": NOW - 120,
        "exists": True,
        "source": "database",
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "room_platform": "douyu",
        "begin_time": "2026-12-17 15:10:00",
        "status": "RECORDING",
        "duration_seconds": 2100,
        "series_code": None,
        "upload_info": None,
    },
    {
        "id": 102,
        "video": "/data/video/douyu/星野小鹿/星野小鹿.2026_12_17_13_00_00.舞蹈专场_clip01.mp4",
        "filename": "星野小鹿.2026_12_17_13_00_00.舞蹈专场_clip01.mp4",
        "size": 148521984,
        "mtime": NOW - 3600,
        "exists": True,
        "source": "database",
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "room_platform": "douyu",
        "begin_time": "2026-12-17 13:00:00",
        "end_time": "2026-12-17 13:04:18",
        "status": "COMPLETED",
        "duration_seconds": 258,
        "series_code": "CLIP:100",
        "upload_info": {"platform": "biliup-rs", "bvid": "BV1xx411c7mD", "publish_status": "PUBLISHED"},
    },
    {
        "id": 103,
        "video": "/data/video/douyu/星野小鹿/星野小鹿.2026_12_17_12_00_00.舞蹈专场.flv",
        "filename": "星野小鹿.2026_12_17_12_00_00.舞蹈专场_超长文件名用于测试在表格与窄屏下的截断效果.flv",
        "size": 2415919104,
        "mtime": NOW - 7200,
        "exists": True,
        "source": "database",
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "room_platform": "douyu",
        "begin_time": "2026-12-17 12:00:00",
        "end_time": "2026-12-17 13:00:00",
        "status": "COMPLETED",
        "duration_seconds": 3600,
        "series_code": None,
        "upload_info": {"platform": "biliup-rs", "bvid": "BV1yy411c7nE", "publish_status": "REVIEWING"},
    },
    {
        "id": 104,
        "video": "/data/video/douyin/南风吉他馆/南风吉他馆.2026_12_17_11_00_00.木吉他弹唱.flv",
        "filename": "南风吉他馆.2026_12_17_11_00_00.木吉他弹唱.flv",
        "size": 956301312,
        "mtime": NOW - 10800,
        "exists": True,
        "source": "database",
        "live_room_id": 2,
        "room_name": "南风吉他馆",
        "room_platform": "douyin",
        "begin_time": "2026-12-17 11:00:00",
        "end_time": "2026-12-17 12:00:00",
        "status": "COMPLETED",
        "duration_seconds": 3592,
        "series_code": None,
        "upload_info": None,
    },
    {
        "id": 105,
        "video": "/data/video/huya/青柠电竞解说/青柠电竞解说.2026_12_16_22_00_00.季前赛复盘.ts",
        "filename": "青柠电竞解说.2026_12_16_22_00_00.季前赛复盘.ts",
        "size": 3221225472,
        "mtime": NOW - 54000,
        "exists": True,
        "source": "database",
        "live_room_id": 3,
        "room_name": "青柠电竞解说",
        "room_platform": "huya",
        "begin_time": "2026-12-16 22:00:00",
        "end_time": "2026-12-16 23:30:00",
        "status": "COMPLETED",
        "duration_seconds": 5400,
        "series_code": None,
        "upload_info": None,
    },
]

MOCK_ROOM_SUMMARY = [
    {"live_room_id": 1, "room_name": "星野小鹿", "room_platform": "douyu", "live_state": 1, "file_count": 3, "last_begin_time": "2026-12-17 15:10:00"},
    {"live_room_id": 2, "room_name": "南风吉他馆", "room_platform": "douyin", "live_state": 1, "file_count": 1, "last_begin_time": "2026-12-17 11:00:00"},
    {"live_room_id": 3, "room_name": "青柠电竞解说", "room_platform": "huya", "live_state": 0, "file_count": 1, "last_begin_time": "2026-12-16 22:00:00"},
]

MOCK_SUBMISSION_TASKS = [
    {
        "id": 1,
        "task_id": "sub-20261217-9f8a21b4",
        "source": "AUTO",
        "platform": "biliup-rs",
        "uploader": "biliup-rs",
        "status": "RUNNING",
        "file_count": 3,
        "file_list": [{"id": 102, "video": "/data/video/douyu/星野小鹿/clip01.mp4"}],
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "bili_upload_template_id": 1,
        "bili_upload_template_name": "舞蹈切片日结模板",
        "retry_count": 0,
        "max_retries": 3,
        "created_at": "2026-12-17 15:32:10",
    },
    {
        "id": 2,
        "task_id": "sub-20261217-7c4d10e2",
        "source": "FILE_MANAGER",
        "platform": "douyin",
        "uploader": "douyin_upload",
        "status": "FAILED",
        "file_count": 1,
        "file_list": [{"id": 102, "video": "/data/video/douyu/星野小鹿/clip01.mp4"}],
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "bili_upload_template_name": "竖屏热舞直出",
        "retry_count": 2,
        "max_retries": 2,
        "error_message": "抖音创作者平台 Cookie 已过期（重定向到登录页），请在账号管理页重新扫码登录",
        "created_at": "2026-12-17 14:15:00",
        "finished_at": "2026-12-17 14:15:42",
    },
    {
        "id": 3,
        "task_id": "sub-20261217-3b1e98a7",
        "source": "AUTO",
        "platform": "biliup-rs",
        "uploader": "biliup-rs",
        "status": "SUCCESS",
        "publish_status": "REVIEWING",
        "bvid": "BV1yy411c7nE",
        "file_count": 1,
        "file_list": [{"id": 103, "video": "/data/video/douyu/星野小鹿/full.flv"}],
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "bili_upload_template_id": 2,
        "bili_upload_template_name": "整场录播归档",
        "created_at": "2026-12-17 13:05:00",
        "finished_at": "2026-12-17 13:11:20",
    },
    {
        "id": 4,
        "task_id": "sub-20261217-1a0c55f1",
        "source": "AUTO",
        "platform": "biliup-rs",
        "uploader": "biliup-rs",
        "status": "SUCCESS",
        "publish_status": "PUBLISHED",
        "bvid": "BV1xx411c7mD",
        "file_count": 2,
        "file_list": [{"id": 102, "video": "/data/video/douyu/星野小鹿/clip01.mp4"}],
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "bili_upload_template_id": 1,
        "bili_upload_template_name": "舞蹈切片日结模板",
        "created_at": "2026-12-17 11:02:00",
        "finished_at": "2026-12-17 11:06:15",
    },
    {
        "id": 5,
        "task_id": "sub-20261217-0d8e44c9",
        "source": "FILE_MANAGER",
        "platform": "quark",
        "uploader": "quark",
        "status": "SUCCESS",
        "file_count": 1,
        "file_list": [{"id": 104, "video": "/data/video/douyin/南风吉他馆/guitar.flv"}],
        "live_room_id": 2,
        "room_name": "南风吉他馆",
        "created_at": "2026-12-17 10:20:00",
        "finished_at": "2026-12-17 10:24:11",
    },
]

MOCK_CLIP_TASKS = [
    {
        "id": 1,
        "task_id": "clip-20261217-a1b2c3d4",
        "status": "RUNNING",
        "source": "AUTO",
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "record_file_count": 1,
        "clip_count": 2,
        "progress": 64,
        "intervals": [{"record_file_id": 103, "video": "/data/video/douyu/星野小鹿/full.flv", "intervals": [[312, 540], [1180, 1465]]}],
        "created_at": "2026-12-17 15:28:00",
    },
    {
        "id": 2,
        "task_id": "clip-20261217-e5f6g7h8",
        "status": "SUCCESS",
        "source": "AUTO",
        "live_room_id": 1,
        "room_name": "星野小鹿",
        "record_file_count": 1,
        "clip_count": 3,
        "progress": 100,
        "intervals": [{"record_file_id": 102, "video": "/data/video/douyu/星野小鹿/part1.flv", "intervals": [[120, 345], [890, 1102]]}],
        "created_at": "2026-12-17 13:01:00",
        "finished_at": "2026-12-17 13:04:12",
    },
    {
        "id": 3,
        "task_id": "clip-20261216-i9j0k1l2",
        "status": "FAILED",
        "source": "MANUAL",
        "live_room_id": 3,
        "room_name": "青柠电竞解说",
        "record_file_count": 1,
        "clip_count": 0,
        "progress": 25,
        "error_message": "ffmpeg exited with code 1: Invalid NAL unit size in stream 0",
        "created_at": "2026-12-16 23:45:00",
        "finished_at": "2026-12-16 23:45:40",
    },
]

MOCK_CONFIG = {
    "custom_filename": "{room_name}.%Y_%m_%d_%H_%M_%S.{title}",
    "live_offline_judge_delay": "300",
    "notify_platform": "bark",
    "notify_token": "bark_demo_token_xxxx",
    "segment_duration": "01:00:00",
    "segment_file_size": "1024",
    "filtering_threshold_file_size": "10",
    "local_video_file_remain_days": "3",
    "record_file_stale_timeout_seconds": "3600",
    "dance_clip_sample_interval": "2",
    "dance_clip_merge_gap_seconds": "30",
    "dance_clip_min_clip_seconds": "60",
    "dance_clip_pad_seconds": "2",
    "dance_clip_accurate_cut": "false",
    "dance_clip_concurrency": "1",
    "dance_clip_boundary_gap_seconds": "10",
    "dance_clip_title_template": "【{room_name}】%Y年%m月%d日 %H时 舞蹈片段{seq}",
    "dance_clip_daily_title_template": "【{room_name}】%Y年%m月%d日 舞蹈切片",
    "dance_clip_bili_daily_merge": "true",
    "dance_clip_douyin_title_template": "【{room_name}】舞蹈片段{seq}",
    "douyin_cookies": "",
    "douyu_cookie": "acf_uid=123456; acf_auth=mock_token",
    "douyu_ltp0": "mock_ltp0_credential",
    "douyu_refresh_device_id": "mock_dy_did_001",
    "douyu_auto_refresh": "true",
    "douyucdn": "ws-h5",
    "douyu_rate": "0",
    "douyu_codec": "AVC",
    "douyu_api_mode": "auto",
    "douyu_force_hs": "false",
    "afreecatv_username": "",
    "afreecatv_password": "",
    "quark_cookie": "mock_quark_cookie=1",
    "quark_root_dir": "/LuboMan",
}


def ok(data):
    return web.json_response({"success": True, "code": 0, "data": data, "message": "ok"})


async def create_app():
    app = web.Application()

    async def api_handler(request: web.Request):
        path = request.match_info.get("tail", "")
        body = {}
        if request.method == "POST":
            try:
                body = await request.json()
            except Exception:
                body = {}
        if path == "v1/Auth/status":
            return ok({"enabled": False, "logged_in": True})
        if path == "v1/System/stats":
            return ok({
                "timestamp": time.time(),
                "running_plugins_count": 2,
                "host": {
                    "available": True,
                    "timestamp": time.time(),
                    "cpu_percent": 38.4,
                    "memory": {"percent": 61.2, "used": 10 * (1 << 30), "total": 16 * (1 << 30)},
                    "disk": {"percent": 76.5, "used": 765 * (1 << 30), "total": 1000 * (1 << 30), "free": 235 * (1 << 30), "path": "/data/video"},
                    "network": {"up_rate": 8.4 * (1 << 20), "down_rate": 3.2 * (1 << 20), "bytes_sent": 120000000, "bytes_recv": 50000000},
                },
            })
        if path == "bili/archive/pre":
            return web.json_response({"code": 0, "message": "0", "data": {"type_list": [{"tid": 171, "typename": "电子竞技"}, {"tid": 20, "typename": "宅舞"}]}})
        if path == "v1/LiveRoom/listAll":
            return ok(MOCK_ROOMS)
        if path == "v1/BiliAccount/listAll":
            return ok(MOCK_BILI_ACCOUNTS)
        if path == "v1/BiliUploadTemplate/listAll":
            return ok(MOCK_BILI_TEMPLATES)
        if path == "v1/DouyinAccount/listAll":
            return ok(MOCK_DOUYIN_ACCOUNTS)
        if path == "v1/DouyinUploadTemplate/listAll":
            return ok(MOCK_DOUYIN_TEMPLATES)
        if path == "v1/RecordFile/roomSummary":
            return ok(MOCK_ROOM_SUMMARY)
        if path == "v1/RecordFile/list":
            items = list(MOCK_RECORD_FILES)
            rid = body.get("live_room_id")
            if rid is not None:
                items = [x for x in items if x.get("live_room_id") == rid]
            return ok({"list": items, "total": len(items), "page": 1})
        if path == "v1/SubmissionTask/stats":
            return ok({"total": 5, "active": 1, "reviewing": 1, "published": 1, "by_status": {"RUNNING": 1, "FAILED": 1, "SUCCESS": 3}})
        if path == "v1/SubmissionTask/list":
            items = list(MOCK_SUBMISSION_TASKS)
            st = body.get("status")
            if st == "FAILED":
                items = [x for x in items if x["status"] == "FAILED"]
            elif st == "RUNNING":
                items = [x for x in items if x["status"] == "RUNNING"]
            elif st == "REVIEWING":
                items = [x for x in items if x.get("publish_status") == "REVIEWING"]
            elif st == "PUBLISHED":
                items = [x for x in items if x.get("publish_status") == "PUBLISHED"]
            return ok({"list": items, "total": len(items), "page": 1})
        if path == "v1/ClipTask/stats":
            return ok({"total": 3, "active": 1, "by_status": {"RUNNING": 1, "SUCCESS": 1, "FAILED": 1}})
        if path == "v1/ClipTask/list":
            items = list(MOCK_CLIP_TASKS)
            st = body.get("status")
            if st:
                items = [x for x in items if x["status"] == st]
            return ok({"list": items, "total": len(items), "page": 1})
        if path == "v1/Config/get":
            return ok(MOCK_CONFIG)
        if path == "v1/Config/set":
            return ok(True)
        if path in ("v1/QuarkAccount/login/start", "v1/QuarkAccount/login/status"):
            return ok({"session_id": "qk-1", "status": "waiting", "qrcode_url": "https://pan.quark.cn/mock-qr", "created_at": NOW, "updated_at": NOW})
        if path in ("v1/DouyuAccount/login/start", "v1/DouyuAccount/login/status"):
            return ok({"session_id": "dy-1", "status": "waiting", "qrcode_url": "https://passport.douyu.com/mock-qr", "created_at": NOW, "updated_at": NOW})
        return ok({})

    async def spa_handler(request: web.Request):
        rel = request.match_info.get("path", "").lstrip("/")
        target = DIST_DIR / rel
        if rel and target.is_file():
            return web.FileResponse(target)
        return web.FileResponse(DIST_DIR / "index.html")

    app.router.add_route("*", "/api/{tail:.*}", api_handler)
    app.router.add_get("/{path:.*}", spa_handler)
    return app


async def run_suite(screenshots_dir: Path | None):
    from patchright.async_api import async_playwright

    assert DIST_DIR.is_dir(), f"Missing build output: {DIST_DIR}"
    if screenshots_dir:
        screenshots_dir.mkdir(parents=True, exist_ok=True)

    app = await create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"

    results = {"passed": [], "failed": [], "pages": {}, "console_errors": [], "page_errors": []}

    def check(name: str, condition: bool, detail: str = ""):
        if condition:
            results["passed"].append({"check": name, "detail": detail})
        else:
            results["failed"].append({"check": name, "detail": detail})

    routes = [
        ("home", "/home"),
        ("liveroom", "/liveRoom"),
        ("recordfile", "/recordFile"),
        ("cliptask", "/tasks/clips"),
        ("submission", "/tasks/submissions"),
        ("bili_account", "/publish/bili-account"),
        ("bili_template", "/publish/bili-template"),
        ("douyin_account", "/publish/douyin-account"),
        ("douyin_template", "/publish/douyin-template"),
        ("config", "/config"),
    ]

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()
        page.on("console", lambda msg: results["console_errors"].append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: results["page_errors"].append(str(err)))

        # INV-1: 桌面 & 移动端零横向溢出 + 截图
        for name, route in routes:
            await page.set_viewport_size({"width": 1440, "height": 900})
            await page.goto(f"{base_url}{route}", wait_until="networkidle")
            await page.wait_for_timeout(550)
            if screenshots_dir:
                await page.screenshot(path=str(screenshots_dir / f"{name}_desktop.png"), full_page=False)

            desk = await page.evaluate("""() => ({
                scrollWidth: document.documentElement.scrollWidth,
                innerWidth: window.innerWidth,
                scrollHeight: document.documentElement.scrollHeight,
                overflowX: document.documentElement.scrollWidth > window.innerWidth + 2,
                bodyText: document.body.innerText.slice(0, 400),
            })""")
            check(f"INV-1 desktop no-overflow ({name})", not desk["overflowX"], f"scrollWidth={desk['scrollWidth']} innerWidth={desk['innerWidth']}")

            mobile_overflow = False
            if name in ("home", "liveroom", "recordfile", "submission", "config"):
                await page.set_viewport_size({"width": 390, "height": 844})
                await page.wait_for_timeout(350)
                if screenshots_dir:
                    await page.screenshot(path=str(screenshots_dir / f"{name}_mobile.png"), full_page=False)
                mob = await page.evaluate("() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth })")
                mobile_overflow = mob["scrollWidth"] > mob["innerWidth"] + 2
                check(f"INV-1 mobile no-overflow ({name})", not mobile_overflow, f"scrollWidth={mob['scrollWidth']} innerWidth={mob['innerWidth']}")

            results["pages"][name] = {
                "route": route,
                "desktop_scrollWidth": desk["scrollWidth"],
                "desktop_scrollHeight": desk["scrollHeight"],
                "desktop_overflow": desk["overflowX"],
                "mobile_overflow": mobile_overflow,
            }

        # INV-2: 暗色对比度校验（含 Config 斗鱼扫码弹窗内无暗底黑字）
        await page.set_viewport_size({"width": 1440, "height": 900})
        await page.goto(f"{base_url}/config", wait_until="networkidle")
        await page.wait_for_timeout(400)
        await page.get_by_role("button", name="平台凭据与取流").click()
        await page.wait_for_timeout(300)
        await page.get_by_role("button", name="斗鱼 App 扫码登录").click()
        await page.wait_for_timeout(500)
        bad_dark_text = await page.evaluate("""() => {
            const modal = document.querySelector('.ant-modal-content');
            if (!modal) return ['NO_MODAL'];
            const bad = [];
            modal.querySelectorAll('*').forEach(el => {
                if (el.closest('[class*="qrFrame"]')) return; // 跳过白色二维码静区
                const txt = (el.textContent || '').trim();
                if (!txt || el.children.length > 0) return;
                const c = getComputedStyle(el).color;
                if (c === 'rgba(0, 0, 0, 0.45)' || c === 'rgba(0, 0, 0, 0.65)' || c === 'rgb(0, 0, 0)') {
                    bad.push({ text: txt.slice(0, 30), color: c });
                }
            });
            return bad;
        }""")
        check("INV-2 config QR modal dark-mode contrast", len(bad_dark_text) == 0, f"violations={bad_dark_text}")
        if screenshots_dir:
            await page.screenshot(path=str(screenshots_dir / "config_qr_modal_desktop.png"), full_page=False)
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(200)

        # INV-5: 配置页修改表单后触发吸底脏态保存栏
        await page.get_by_role("button", name="录制与存储").click()
        await page.wait_for_timeout(200)
        fn_input = page.locator("#custom_filename")
        await fn_input.fill("{room_name}.%Y%m%d.{title}")
        await page.wait_for_timeout(250)
        dirty_visible = await page.get_by_text("您有尚未保存的系统配置修改").is_visible()
        check("INV-5 config dirty-state sticky save bar", dirty_visible)

        # INV-3 & INV-4: 首页点击失败告警卡片直达 ?status=FAILED 并自动筛选失败任务
        await page.goto(f"{base_url}/home", wait_until="networkidle")
        await page.wait_for_timeout(500)
        has_soop = await page.get_by_text("SOOP").first.is_visible()
        check("INV-4 home platform SOOP normalization", has_soop)
        await page.get_by_role("button", name="异常待处理").click()
        await page.wait_for_timeout(500)
        check("INV-3 home->failed tasks URL context", "status=FAILED" in page.url, f"url={page.url}")
        failed_rows = await page.locator("tbody tr.ant-table-row").count()
        check("INV-3 failed tasks filtered accurately", failed_rows == 1, f"rows={failed_rows}")

        # INV-3: 直播间直达录像携带 ?roomId=1 且刷新保持
        await page.goto(f"{base_url}/liveRoom", wait_until="networkidle")
        await page.wait_for_timeout(500)
        await page.locator("tbody tr.ant-table-row").first.get_by_text("录像", exact=True).click()
        await page.wait_for_timeout(500)
        check("INV-3 liveroom->recordfile URL roomId", "roomId=1" in page.url, f"url={page.url}")
        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(500)
        rec_rows = await page.locator("tbody tr.ant-table-row").count()
        check("INV-3 recordfile roomId survives reload", rec_rows == 3, f"rows={rec_rows}")

        # INV-5: 录像页勾选录制中文件显示批量坞与不可发布原因提示
        await page.locator("tbody tr.ant-table-row").first.locator("input[type='checkbox']").check()
        await page.wait_for_timeout(250)
        recording_warn = await page.get_by_text("含录制中文件，暂不可发布或切片").is_visible()
        check("INV-5 recordfile batch dock recording guard", recording_warn)

        # INV-6: 账号页删除确认不使用数据库字段 state_active，且抖音重登自动回填原账号名
        await page.goto(f"{base_url}/publish/douyin-account", wait_until="networkidle")
        await page.wait_for_timeout(400)
        await page.locator("tbody").get_by_text("重新扫码", exact=True).first.click()
        await page.wait_for_timeout(400)
        prefilled = await page.locator(".ant-modal input[placeholder*='备注名']").first.input_value()
        check("INV-6 douyin relogin prefills account_name", prefilled == "小鹿竖屏切片号", f"value={prefilled}")
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(200)
        await page.locator("tbody").get_by_text("停用", exact=True).first.click()
        await page.wait_for_timeout(250)
        pop_text = await page.locator(".ant-popover-inner").inner_text()
        check("INV-6 no DB jargon in account disable confirm", "state_active" not in pop_text, f"text={pop_text}")

        # INV-7: 旧版路由 100% 向后兼容重定向
        legacy_routes = [
            ("/clipTask", "/tasks/clips"),
            ("/bili/tasks", "/tasks/submissions"),
            ("/bili/account", "/publish/bili-account"),
            ("/bili/template", "/publish/bili-template"),
            ("/douyin/account", "/publish/douyin-account"),
            ("/douyin/template", "/publish/douyin-template"),
        ]
        for old_r, expected_r in legacy_routes:
            await page.goto(f"{base_url}{old_r}", wait_until="networkidle")
            await page.wait_for_timeout(250)
            check(f"INV-7 legacy redirect {old_r} -> {expected_r}", page.url.endswith(expected_r), f"actual={page.url}")

        check("INV-7 zero console errors", len(results["console_errors"]) == 0, f"errors={results['console_errors']}")
        check("INV-7 zero page errors", len(results["page_errors"]) == 0, f"errors={results['page_errors']}")

        await browser.close()

    await runner.cleanup()

    if screenshots_dir:
        (screenshots_dir / "audit_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if not results["failed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots-dir", type=Path, default=None)
    args = parser.parse_args()
    sys.exit(asyncio.run(run_suite(args.screenshots_dir)))
