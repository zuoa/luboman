import logging
import os
import threading
import time
from datetime import datetime, timedelta

from peewee import JOIN, fn
from playhouse.shortcuts import model_to_dict

from .models import (
    db, LiveRoom, GlobalConfig, BiliAccount, BiliUploadTemplate, RecordFile, SubmissionTask, ClipTask,
    DouyinAccount, DouyinUploadTemplate,
)

logger = logging.getLogger('luboman')

RECORD_FILE_STATUS_RECORDING = 'RECORDING'
RECORD_FILE_STATUS_COMPLETED = 'COMPLETED'

SUBMISSION_TASK_STATUS_PENDING = 'PENDING'
SUBMISSION_TASK_STATUS_RUNNING = 'RUNNING'
SUBMISSION_TASK_STATUS_RETRYING = 'RETRYING'
SUBMISSION_TASK_STATUS_SUCCESS = 'SUCCESS'
SUBMISSION_TASK_STATUS_FAILED = 'FAILED'

PUBLISH_STATUS_REVIEWING = 'REVIEWING'
PUBLISH_STATUS_PUBLISHED = 'PUBLISHED'
PUBLISH_WATCH_HOURS = 8

SUBMISSION_TASK_SOURCE_AUTO = 'AUTO'
SUBMISSION_TASK_SOURCE_FILE_MANAGER = 'FILE_MANAGER'

CLIP_TASK_STATUS_PENDING = 'PENDING'
CLIP_TASK_STATUS_RUNNING = 'RUNNING'
CLIP_TASK_STATUS_SUCCESS = 'SUCCESS'
CLIP_TASK_STATUS_FAILED = 'FAILED'

CLIP_RECORD_SERIES_PREFIX = 'CLIP:'

BILI_SUBMISSION_PLATFORMS = (
    'biliup-rs', 'biliup', 'biliup_cli', 'biliweb', 'bili_web', 'bili-web',
)
BILI_CLAIM_STATUSES = (
    SUBMISSION_TASK_STATUS_PENDING,
    SUBMISSION_TASK_STATUS_RUNNING,
    SUBMISSION_TASK_STATUS_RETRYING,
    SUBMISSION_TASK_STATUS_SUCCESS,
)


def _is_bili_submission_platform(platform):
    return (platform or '').strip() in BILI_SUBMISSION_PLATFORMS


def struct_time_to_datetime(date: time.struct_time):
    return datetime.fromtimestamp(time.mktime(date))


def datetime_to_struct_time(date: datetime):
    return time.localtime(date.timestamp())


def resolve_room_template_ids(room_data, multi_key, single_key=None):
    """解析直播间绑定的投稿模板id列表。

    优先读多值字段 multi_key（列表）；为空时回退旧单值字段 single_key
    （兼容迁移前的数据与旧客户端）。去重、保序、过滤非法值。
    """
    room_data = room_data or {}
    raw = room_data.get(multi_key)
    if not raw and single_key:
        single = room_data.get(single_key)
        raw = [single] if single else []
    if not isinstance(raw, (list, tuple)):
        raw = [raw] if raw else []
    ids = []
    for item in raw:
        try:
            tid = int(item)
        except (TypeError, ValueError):
            continue
        if tid not in ids:
            ids.append(tid)
    return ids


def resolve_room_bili_template_ids(room_data):
    """解析直播间绑定的B站投稿模板id列表（全后端唯一权威读取点）。"""
    return resolve_room_template_ids(room_data, 'bili_upload_template_ids', 'bili_upload_template_id')


def resolve_room_douyin_template_ids(room_data):
    """解析直播间绑定的抖音投稿模板id列表（全后端唯一权威读取点）。"""
    return resolve_room_template_ids(room_data, 'douyin_upload_template_ids')


def is_upload_clips_only(room_data) -> bool:
    """只投稿切片开关（B 站与网盘共用）。

    字段名 bili_upload_clips_only 是历史列名；缺字段 / 0 / 非法值一律视为关。
    """
    try:
        return int((room_data or {}).get('bili_upload_clips_only') or 0) == 1
    except (TypeError, ValueError):
        return False


def should_auto_upload_full(room_data) -> bool:
    """录制结束后是否自动投稿/上传整场录像（B 站 + 网盘）。

    只投稿切片时跳过整录，舞蹈切片仍走 auto_submit_clip_records。
    """
    return not is_upload_clips_only(room_data)


# 旧名兼容：早期只拦 B 站整录
should_auto_upload_full_bili = should_auto_upload_full


class DB:
    """数据库交互类"""

    @classmethod
    def init(cls):
        """初始化数据库"""
        GlobalConfig.create_table(safe=True)
        LiveRoom.create_table(safe=True)
        BiliAccount.create_table(safe=True)
        BiliUploadTemplate.create_table(safe=True)
        DouyinAccount.create_table(safe=True)
        DouyinUploadTemplate.create_table(safe=True)
        RecordFile.create_table(safe=True)
        # 旧库必须先补列再 create_table：Peewee 不会给已存在的表加列，但仍会给
        # index=True 的字段建索引，缺 bvid 时会直接 ERROR column does not exist。
        cls._ensure_submission_task_publish_schema()
        SubmissionTask.create_table(safe=True)
        ClipTask.create_table(safe=True)
        cls._ensure_legacy_columns()
        cls.recover_interrupted_submission_tasks()
        cls.recover_interrupted_clip_tasks()
        # 兼容已有库：补建 (live_room_id, begin_time) 复合索引（create_table 的 safe=True
        # 不会为已存在的表补索引）。大表上建索引耗时，放后台守护线程异步进行，绝不阻塞/阻断启动。
        threading.Thread(target=cls._ensure_record_file_index, daemon=True, name='recordfile-index').start()

    @classmethod
    def _ensure_legacy_columns(cls):
        """兼容旧库：统一声明式补齐历史新增列与约束迁移，替代多段重复 DDL 样板。"""
        rf_table = RecordFile._meta.table_name
        room_table = LiveRoom._meta.table_name
        bili_table = BiliAccount._meta.table_name
        clip_table = ClipTask._meta.table_name

        migrations = (
            ('RecordFile 录制状态字段', (
                f'ALTER TABLE "{rf_table}" ADD COLUMN IF NOT EXISTS status VARCHAR(32) NOT NULL DEFAULT \'{RECORD_FILE_STATUS_COMPLETED}\'',
                f'ALTER TABLE "{rf_table}" ADD COLUMN IF NOT EXISTS duration_seconds INTEGER NOT NULL DEFAULT 0',
                f'ALTER TABLE "{rf_table}" ALTER COLUMN end_time DROP NOT NULL',
            )),
            ('LiveRoom 扩展字段', (
                f'ALTER TABLE "{room_table}" ADD COLUMN IF NOT EXISTS auto_dance_clip INTEGER NOT NULL DEFAULT 0',
                f'ALTER TABLE "{room_table}" ADD COLUMN IF NOT EXISTS bili_upload_clips_only INTEGER NOT NULL DEFAULT 0',
                f'ALTER TABLE "{room_table}" ADD COLUMN IF NOT EXISTS bili_upload_template_ids JSON',
                f'UPDATE "{room_table}" SET bili_upload_template_ids = json_build_array(bili_upload_template_id) '
                f'WHERE bili_upload_template_id IS NOT NULL AND bili_upload_template_ids IS NULL',
                f'ALTER TABLE "{room_table}" ADD COLUMN IF NOT EXISTS douyin_upload_template_ids JSON',
                f'ALTER TABLE "{room_table}" ADD COLUMN IF NOT EXISTS cover_mode VARCHAR(16)',
                f'ALTER TABLE "{room_table}" ADD COLUMN IF NOT EXISTS custom_cover_path VARCHAR(255)',
                f'ALTER TABLE "{room_table}" ADD COLUMN IF NOT EXISTS bili_upower_enabled INTEGER NOT NULL DEFAULT 0',
            )),
            ('BiliAccount 片头与充电字段', (
                f'ALTER TABLE "{bili_table}" ADD COLUMN IF NOT EXISTS intro_video_path VARCHAR(255)',
                f'ALTER TABLE "{bili_table}" ADD COLUMN IF NOT EXISTS upower_level_id VARCHAR(64)',
            )),
            ('ClipTask 任务来源字段', (
                f'ALTER TABLE "{clip_table}" ADD COLUMN IF NOT EXISTS source VARCHAR(16) NOT NULL DEFAULT \'MANUAL\'',
            )),
        )

        for label, statements in migrations:
            try:
                with db.atomic():
                    for sql in statements:
                        db.execute_sql(sql)
                logger.info('%s就绪', label)
            except Exception:
                logger.warning('补齐%s失败', label, exc_info=True)

    @classmethod
    def _ensure_submission_task_publish_schema(cls):
        """兼容旧库：补齐投稿任务 BV 号与发布状态列及索引。

        必须在 SubmissionTask.create_table(safe=True) 之前调用。Peewee 对已存在
        的表不会补列，但仍会给 index=True 的字段执行 CREATE INDEX；旧表缺列时
        会报 column "bvid" does not exist，后续补列也走不到。
        """
        table = SubmissionTask._meta.table_name
        if not SubmissionTask.table_exists():
            return
        columns = {
            'bvid': 'VARCHAR(32)',
            'publish_status': 'VARCHAR(16)',
            'publish_checked_at': 'TIMESTAMP',
        }
        indexes = ('bvid', 'publish_status')
        try:
            with db.atomic():
                existing = {c.name for c in db.get_columns(table)}
                for name, ddl in columns.items():
                    if name not in existing:
                        db.execute_sql(
                            f'ALTER TABLE "{table}" ADD COLUMN {name} {ddl}'
                        )
                for name in indexes:
                    db.execute_sql(
                        f'CREATE INDEX IF NOT EXISTS "{table}_{name}" '
                        f'ON "{table}" ("{name}")'
                    )
            logger.info('SubmissionTask 发布状态字段就绪')
        except Exception:
            logger.warning('补齐 SubmissionTask 发布状态字段失败', exc_info=True)

    @classmethod
    def _ensure_record_file_index(cls):
        """后台建 RecordFile(live_room_id, begin_time) 索引；大表上耗时，故事务内临时关闭
        statement_timeout，并用 try/except 兜底——失败仅影响列表性能，不应让应用起不来。
        成功一次后 IF NOT EXISTS 使后续启动近乎零成本。"""
        table = RecordFile._meta.table_name
        try:
            with db.atomic():
                # SET LOCAL 仅在事务内有效，退出即回退，不会污染连接池里该连接后续的默认超时
                db.execute_sql('SET LOCAL statement_timeout = 0')
                db.execute_sql(
                    f'CREATE INDEX IF NOT EXISTS "idx_{table}_live_room_begin" '
                    f'ON "{table}" (live_room_id, begin_time)'
                )
            logger.info('RecordFile(live_room_id, begin_time) 索引就绪')
        except Exception:
            logger.warning(
                '创建 RecordFile(live_room_id, begin_time) 索引失败，'
                '录像列表仍可用但可能偏慢；表越大建索引越久，可稍后重试或手动清理死记录',
                exc_info=True,
            )
        finally:
            # 后台线程用完即归还连接，避免连接泄漏
            try:
                db.close()
            except Exception:
                pass

    @staticmethod
    def filter_model_data(model, data, allowed_columns=None, include_id=False):
        fields = set(model._meta.fields.keys())
        if allowed_columns is not None:
            fields &= set(allowed_columns)
        if not include_id:
            fields.discard("id")
        return {key: value for key, value in (data or {}).items() if key in fields}

    @classmethod
    def create_live_room(cls, data):
        with db.connection_context():
            room = LiveRoom.create(**cls.filter_model_data(LiveRoom, data))
            return model_to_dict(room)

    @classmethod
    def get_live_room_data(cls, row_id):
        with db.connection_context():
            return model_to_dict(LiveRoom.get_by_id(row_id))

    @classmethod
    def delete_live_room(cls, row_id):
        with db.connection_context():
            return LiveRoom.delete_by_id(row_id)

    @classmethod
    def create_bili_account(cls, data):
        with db.connection_context():
            account = BiliAccount.create(**cls.filter_model_data(BiliAccount, data))
            return model_to_dict(account)

    @classmethod
    def create_bili_upload_template(cls, data):
        with db.connection_context():
            template = BiliUploadTemplate.create(**cls.filter_model_data(BiliUploadTemplate, data))
            return template.id

    @classmethod
    def delete_bili_upload_template(cls, template_id):
        with db.connection_context():
            result = BiliUploadTemplate.delete_by_id(template_id)
        cls._remove_template_from_rooms(template_id)
        return result

    @classmethod
    def _remove_template_id_from_rooms(cls, list_col, template_id, sync_single_col=None):
        """删除模板后，从所有房间的多模板 JSON 列表中剔除残留 id；可选同步旧单模板列。"""
        table = LiveRoom._meta.table_name
        try:
            tid = int(template_id)
            with db.atomic():
                db.execute_sql(
                    f'UPDATE "{table}" SET {list_col} = COALESCE('
                    f"(SELECT json_agg(e) FROM json_array_elements({list_col}) e "
                    f"WHERE (e #>> '{{}}')::int != {tid}), '[]'::json) "
                    f'WHERE {list_col} IS NOT NULL '
                    f'AND {list_col}::jsonb @> to_jsonb({tid})'
                )
                if sync_single_col:
                    db.execute_sql(
                        f'UPDATE "{table}" '
                        f"SET {sync_single_col} = ({list_col} #>> '{{0}}')::int "
                        f'WHERE {list_col} IS NOT NULL'
                    )
        except Exception:
            logger.warning('清理房间中残留的投稿模板id失败: col=%s template_id=%s', list_col, template_id, exc_info=True)

    @classmethod
    def _remove_template_from_rooms(cls, template_id):
        cls._remove_template_id_from_rooms('bili_upload_template_ids', template_id, 'bili_upload_template_id')

    @classmethod
    def update_bili_upload_template(cls, data):
        with db.connection_context():
            update_columns = [
                "template_name", "bili_account_id", "title", "tags",
                "description", "tid", "copyright", "cover_path", "dynamic",
                "dtime", "dolby", "hires", "open_elec", "no_reprint",
                "credits", "up_selection_reply", "up_close_reply",
                "up_close_danmu", "threads", "lines"
            ]
            update_data = cls.filter_model_data(BiliUploadTemplate, data, update_columns)

            if not update_data:
                return 0

            return BiliUploadTemplate.update(**update_data).where(BiliUploadTemplate.id == data["id"]).execute()

    @classmethod
    def update_bili_account(cls, data):
        with db.connection_context():
            update_columns = [
                "account_name", "account_avatar", "bili_cookies_filepath",
                "bili_cookies", "state_active", "intro_video_path",
                "upower_level_id",
            ]
            update_data = cls.filter_model_data(BiliAccount, data, update_columns)

            if "upower_level_id" in update_data and not update_data["upower_level_id"]:
                update_data["upower_level_id"] = None

            if not update_data:
                return 0

            return BiliAccount.update(**update_data).where(BiliAccount.id == data["id"]).execute()

    @classmethod
    def create_douyin_account(cls, data):
        with db.connection_context():
            account = DouyinAccount.create(**cls.filter_model_data(DouyinAccount, data))
            return model_to_dict(account)

    @classmethod
    def update_douyin_account(cls, data):
        with db.connection_context():
            update_columns = [
                "account_name", "account_avatar", "douyin_cookies_filepath",
                "douyin_cookies", "state_active"
            ]
            update_data = cls.filter_model_data(DouyinAccount, data, update_columns)

            if not update_data:
                return 0

            return DouyinAccount.update(**update_data).where(DouyinAccount.id == data["id"]).execute()

    @classmethod
    def delete_douyin_account(cls, row_id):
        with db.connection_context():
            return DouyinAccount.delete_by_id(row_id)

    @classmethod
    def list_douyin_account(cls):
        with db.connection_context():
            return [model_to_dict(item) for item in DouyinAccount.select()]

    @classmethod
    def create_douyin_upload_template(cls, data):
        with db.connection_context():
            template = DouyinUploadTemplate.create(**cls.filter_model_data(DouyinUploadTemplate, data))
            return template.id

    @classmethod
    def update_douyin_upload_template(cls, data):
        with db.connection_context():
            update_columns = [
                "template_name", "douyin_account_id", "title", "description",
                "tags", "cover_path", "dtime", "self_declaration", "vertical_crop"
            ]
            update_data = cls.filter_model_data(DouyinUploadTemplate, data, update_columns)

            if not update_data:
                return 0

            return DouyinUploadTemplate.update(**update_data).where(DouyinUploadTemplate.id == data["id"]).execute()

    @classmethod
    def delete_douyin_upload_template(cls, template_id):
        with db.connection_context():
            result = DouyinUploadTemplate.delete_by_id(template_id)
        cls._remove_douyin_template_from_rooms(template_id)
        return result

    @classmethod
    def _remove_douyin_template_from_rooms(cls, template_id):
        cls._remove_template_id_from_rooms('douyin_upload_template_ids', template_id)

    @classmethod
    def list_douyin_upload_template(cls):
        with db.connection_context():
            return [model_to_dict(item) for item in DouyinUploadTemplate.select()]

    @classmethod
    def update_live_room(cls, data):
        with db.connection_context():
            update_columns = ["room_name", "room_url", "custom_filename", "bili_upload_template_id", "bili_upload_template_ids",
                              "douyin_upload_template_ids",
                              "upload_storage_platform",
                              "stream_video_format", "active_state", "active_begin", "active_end", "ffmpeg_options",
                              "patron", "patron_link", "notify_platform", "notify_token", "bili_upower_level_id",
                              "bili_upower_enabled",
                              "auto_dance_clip", "bili_upload_clips_only", "cover_mode", "custom_cover_path"]
            update_data = cls.filter_model_data(LiveRoom, data, update_columns)

            # 封面模式规范化：非法值/空串归一为 None（跟随投稿模板 cover_path）
            if "cover_mode" in update_data:
                cover_mode = update_data["cover_mode"]
                if cover_mode not in ("custom", "latest_live", "none"):
                    cover_mode = None
                update_data["cover_mode"] = cover_mode
                if cover_mode != "custom":
                    update_data["custom_cover_path"] = None
            elif "custom_cover_path" in update_data and not update_data["custom_cover_path"]:
                update_data["custom_cover_path"] = None

            # 新列表字段为权威：写入时规范化并把旧单模板列同步为首元素（旧客户端退化为"只投第一个"）
            if "bili_upload_template_ids" in update_data:
                ids = resolve_room_bili_template_ids({'bili_upload_template_ids': update_data["bili_upload_template_ids"]})
                update_data["bili_upload_template_ids"] = ids
                update_data["bili_upload_template_id"] = ids[0] if ids else None

            if "douyin_upload_template_ids" in update_data:
                update_data["douyin_upload_template_ids"] = resolve_room_douyin_template_ids(
                    {'douyin_upload_template_ids': update_data["douyin_upload_template_ids"]}
                )

            if "bili_upower_enabled" in update_data:
                try:
                    enabled = 1 if int(update_data["bili_upower_enabled"] or 0) == 1 else 0
                except (TypeError, ValueError):
                    enabled = 1 if update_data["bili_upower_enabled"] else 0
                update_data["bili_upower_enabled"] = enabled
                if enabled != 1:
                    # 关掉充电投稿时清掉房间旧档位，避免 resolve_bili_upower 把旧数据当成仍开启
                    update_data["bili_upower_level_id"] = None

            update_data["gmt_updated"] = datetime.now()

            return LiveRoom.update(**update_data).where(LiveRoom.id == data["id"]).execute()

    @classmethod
    def update_live_room_operation_data(cls, data):
        with db.connection_context():
            update_columns = ["room_platform", "room_id", "room_title", "room_owner_id", "room_owner", "room_owner_avatar",
                              "room_owner_title", "room_cover_url", "room_cover_frame_url", "live_state", "status", "last_living_time"]
            update_data = cls.filter_model_data(LiveRoom, data, update_columns)
            update_data["gmt_updated"] = datetime.now()

            if "room_cover_url" in update_data and update_data["room_cover_url"] == "":
                update_data.pop("room_cover_url")

            if "room_cover_frame_url" in update_data and update_data["room_cover_frame_url"] == "":
                update_data.pop("room_cover_frame_url")

            row_id = data["id"]
            return LiveRoom.update(**update_data).where(LiveRoom.id == row_id).execute()

    @classmethod
    def batch_update_live_rooms(cls, room_data_list):
        """批量更新直播间运行数据，按字段集合分组以减少数据库往返。"""
        update_columns = {
            "room_platform", "room_id", "room_title", "room_owner_id",
            "room_owner", "room_owner_avatar", "room_owner_title",
            "room_cover_url", "room_cover_frame_url", "live_state",
            "status", "last_living_time", "gmt_updated"
        }

        latest_by_id = {}
        for room_data in room_data_list:
            row_id = room_data.get("id")
            if not row_id:
                continue

            update_data = cls.filter_model_data(LiveRoom, room_data, update_columns)
            update_data["gmt_updated"] = datetime.now()

            if update_data.get("room_cover_url") == "":
                update_data.pop("room_cover_url")

            if update_data.get("room_cover_frame_url") == "":
                update_data.pop("room_cover_frame_url")

            if update_data:
                latest_by_id[row_id] = update_data

        if not latest_by_id:
            return 0

        grouped = {}
        for row_id, update_data in latest_by_id.items():
            fields_key = tuple(sorted(update_data.keys()))
            grouped.setdefault(fields_key, []).append((row_id, update_data))

        success_count = 0
        with db.connection_context():
            with db.atomic():
                for fields_key, rows in grouped.items():
                    fields = [getattr(LiveRoom, field_name) for field_name in fields_key]
                    models = [
                        LiveRoom(id=row_id, **update_data)
                        for row_id, update_data in rows
                    ]
                    LiveRoom.bulk_update(models, fields=fields, batch_size=100)
                    success_count += len(models)

        return success_count

    @classmethod
    def list_room(cls):
        with db.connection_context():
            res = []
            for ls in LiveRoom.select().order_by(LiveRoom.live_state.desc(), LiveRoom.last_living_time.desc()):
                temp = model_to_dict(ls)
                res.append(temp)
            return res

    @classmethod
    def list_active_rooms(cls):
        with db.connection_context():
            return [
                model_to_dict(room)
                for room in LiveRoom.select().where(LiveRoom.active_state == 1)
            ]

    @classmethod
    def deactivate_expired_rooms(cls, now=None):
        """把激活截止时间已过的直播间自动置为未激活。

        active_end 为空视为永久激活，永不到期；返回本次被停用的直播间数据列表
        （active_state 已置 0），调用方据此停止对应 worker。
        """
        now = now or datetime.now()
        with db.connection_context():
            expired = list(LiveRoom.select().where(
                (LiveRoom.active_state == 1)
                & (LiveRoom.active_end.is_null(False))
                & (LiveRoom.active_end <= now)
            ))
            if not expired:
                return []

            room_ids = [room.id for room in expired]
            LiveRoom.update(active_state=0, gmt_updated=now).where(LiveRoom.id.in_(room_ids)).execute()

            result = []
            for room in expired:
                room.active_state = 0
                result.append(model_to_dict(room))
            return result

    @classmethod
    def list_bili_account(cls):
        with db.connection_context():
            return [model_to_dict(item) for item in BiliAccount.select()]

    @classmethod
    def list_bili_upload_template(cls):
        with db.connection_context():
            return [model_to_dict(item) for item in BiliUploadTemplate.select()]

    @staticmethod
    def _record_duration_seconds(begin_time, end_time=None):
        if not begin_time:
            return 0
        end_time = end_time or datetime.now()
        try:
            return max(0, int((end_time - begin_time).total_seconds()))
        except Exception:
            return 0

    @classmethod
    def create_record_file_started(cls, data):
        """录制片段开始时立即创建文件记录，供文件管理页展示 RECORDING 状态。"""
        with db.connection_context():
            payload = cls.filter_model_data(RecordFile, data)
            payload.setdefault('begin_time', datetime.now())
            payload.setdefault('end_time', None)
            payload['status'] = RECORD_FILE_STATUS_RECORDING
            payload['duration_seconds'] = 0
            record = RecordFile.create(**payload)
            return model_to_dict(record)

    @classmethod
    def complete_record_file(cls, record_id, data=None):
        """录制片段结束时把记录标记为 COMPLETED，并固化结束时间与时长。"""
        if not record_id:
            return 0

        data = data or {}
        end_time = data.get('end_time') or datetime.now()

        with db.connection_context():
            try:
                record = RecordFile.get_by_id(record_id)
            except RecordFile.DoesNotExist:
                return 0

            update_data = cls.filter_model_data(
                RecordFile,
                data,
                allowed_columns=['video', 'end_time', 'duration_seconds', 'status', 'upload_info', 'series_code'],
            )
            update_data['end_time'] = end_time
            update_data['duration_seconds'] = cls._record_duration_seconds(record.begin_time, end_time)
            update_data['status'] = RECORD_FILE_STATUS_COMPLETED

            return (
                RecordFile.update(**update_data)
                .where(RecordFile.id == record_id)
                .execute()
            )

    @classmethod
    def cleanup_stale_recording_files(cls, timeout_seconds=3600):
        """把长时间无文件写入活动的 RECORDING 记录收敛为 COMPLETED。

        判断依据优先使用最终文件或 .part 文件的 mtime。只看 begin_time 会误伤长直播；
        mtime 超过 timeout_seconds 未变化才认为录制进程已经异常退出。
        """
        try:
            timeout_seconds = max(60, int(timeout_seconds or 3600))
        except (TypeError, ValueError):
            timeout_seconds = 3600
        now = datetime.now()
        cutoff = now - timedelta(seconds=timeout_seconds)
        completed = 0

        with db.connection_context():
            query = RecordFile.select().where(RecordFile.status == RECORD_FILE_STATUS_RECORDING)
            for record in query:
                latest_mtime = None
                for path in (record.video, f'{record.video}.part' if record.video else None):
                    if not path:
                        continue
                    try:
                        mtime = os.path.getmtime(path)
                    except OSError:
                        continue
                    latest_mtime = max(latest_mtime or mtime, mtime)

                if latest_mtime is not None:
                    latest_dt = datetime.fromtimestamp(latest_mtime)
                    if latest_dt > cutoff:
                        continue
                    end_time = latest_dt
                else:
                    if record.begin_time and record.begin_time > cutoff:
                        continue
                    end_time = now

                duration_seconds = cls._record_duration_seconds(record.begin_time, end_time)
                completed += (
                    RecordFile.update(
                        status=RECORD_FILE_STATUS_COMPLETED,
                        end_time=end_time,
                        duration_seconds=duration_seconds,
                    )
                    .where(RecordFile.id == record.id)
                    .execute()
                )

        return completed

    @staticmethod
    def _apply_record_file_filters(query, filters):
        filters = filters or {}
        if filters.get('live_room_id') is not None:
            query = query.where(RecordFile.live_room_id == filters['live_room_id'])

        date_str = (filters.get('date') or '').strip()
        if date_str:
            try:
                day = datetime.strptime(date_str, '%Y-%m-%d')
                day_start = datetime(day.year, day.month, day.day)
                day_end = day_start + timedelta(days=1)
                query = query.where(
                    (RecordFile.begin_time >= day_start) & (RecordFile.begin_time < day_end)
                )
            except ValueError:
                pass

        room_name = (filters.get('room_name') or '').strip()
        platform = (filters.get('platform') or '').strip()
        keyword = (filters.get('keyword') or '').strip()
        if room_name or platform or keyword:
            query = query.join(
                LiveRoom, JOIN.LEFT_OUTER, on=(RecordFile.live_room_id == LiveRoom.id)
            )
            if room_name:
                query = query.where(LiveRoom.room_name.contains(room_name))
            if platform:
                query = query.where(LiveRoom.room_platform == platform)
            if keyword:
                query = query.where(
                    RecordFile.video.contains(keyword) | LiveRoom.room_name.contains(keyword)
                )
        return query

    @classmethod
    def _enrich_record_file_dicts(cls, records):
        """批量回填 room_name/room_platform/_video_real/duration_seconds（按目录缓存 realpath 减少系统调用）。"""
        if not records:
            return records

        room_ids = {r['live_room_id'] for r in records if r.get('live_room_id') is not None}
        room_map = {}
        if room_ids:
            for rid, rname, rplat in (
                LiveRoom
                .select(LiveRoom.id, LiveRoom.room_name, LiveRoom.room_platform)
                .where(LiveRoom.id.in_(list(room_ids)))
                .tuples()
            ):
                room_map[rid] = (rname, rplat)

        dir_real_cache = {}
        now = datetime.now()
        for record in records:
            rinfo = room_map.get(record.get('live_room_id'))
            record_status = record.get('status') or RECORD_FILE_STATUS_COMPLETED
            record['room_name'] = rinfo[0] if rinfo else None
            record['room_platform'] = rinfo[1] if rinfo else None

            video = record.get('video') or ''
            if video:
                dname, fname = os.path.split(video)
                if dname:
                    dreal = dir_real_cache.get(dname)
                    if dreal is None:
                        dreal = os.path.realpath(dname)
                        dir_real_cache[dname] = dreal
                    candidate = os.path.join(dreal, fname)
                    record['_video_real'] = os.path.realpath(candidate) if os.path.islink(candidate) else candidate
                else:
                    record['_video_real'] = os.path.realpath(video)
            else:
                record['_video_real'] = ''

            record['status'] = record_status
            begin_time = record.get('begin_time')
            end_time = record.get('end_time') if record_status != RECORD_FILE_STATUS_RECORDING else now
            record['duration_seconds'] = cls._record_duration_seconds(begin_time, end_time)

        return records

    @classmethod
    def iter_record_file_scan_rows(cls, filters=None, include_begin_time=True, chunk_size=500):
        """流式直出底层游标元组，按批 fetchmany 避免全表路径字符串常驻内存。"""
        with db.connection_context():
            if include_begin_time:
                cols = (
                    RecordFile.id,
                    RecordFile.live_room_id,
                    RecordFile.begin_time,
                    RecordFile.video,
                    RecordFile.status,
                )
            else:
                cols = (
                    RecordFile.id,
                    RecordFile.video,
                    RecordFile.status,
                )
            query = cls._apply_record_file_filters(RecordFile.select(*cols), filters)
            query = query.order_by(RecordFile.begin_time.desc())
            sql, params = query.sql()
            cursor = db.execute_sql(sql, params)
            while True:
                batch = cursor.fetchmany(chunk_size)
                if not batch:
                    break
                for row in batch:
                    yield row

    @classmethod
    def list_record_file_scan_rows(cls, filters=None, include_begin_time=True):
        return list(cls.iter_record_file_scan_rows(filters=filters, include_begin_time=include_begin_time))

    @classmethod
    def get_record_files_by_ids(cls, record_ids):
        """按给定 id 顺序批量加载完整 RecordFile 字典（仅用于单页结果，2 次 IN 查询）。"""
        if not record_ids:
            return []
        with db.connection_context():
            by_id = {
                row['id']: row
                for row in RecordFile.select().where(RecordFile.id.in_(list(record_ids))).dicts()
            }
            ordered = [by_id[rid] for rid in record_ids if rid in by_id]
            return cls._enrich_record_file_dicts(ordered)

    @classmethod
    def list_record_file(cls, filters=None, page=None, page_size=None):
        """查询录像文件记录（纯数据库驱动，过滤+排序+分页全部下推 SQL）。

        返回 (records, total)，total 为匹配的数据库记录总数（分页前）。
        """
        with db.connection_context():
            query = cls._apply_record_file_filters(RecordFile.select(), filters)
            if page and page_size:
                total = query.count()
                query = query.order_by(RecordFile.begin_time.desc()).paginate(page, page_size)
                records = list(query.dicts())
            else:
                query = query.order_by(RecordFile.begin_time.desc())
                records = list(query.dicts())
                total = len(records)

            cls._enrich_record_file_dicts(records)
            return records, total

    @classmethod
    def list_room_summary_skeleton(cls):
        """仅加载直播间基础汇总骨架（不执行 RecordFile GROUP BY），供 exists_only=True 快速聚合。"""
        with db.connection_context():
            return [
                {
                    'live_room_id': rid,
                    'room_name': rname,
                    'room_platform': rplat,
                    'room_owner': rowner,
                    'room_url': rurl,
                    'live_state': lstate,
                    'file_count': 0,
                    'last_begin_time': None,
                }
                for rid, rname, rplat, rowner, rurl, lstate in (
                    LiveRoom
                    .select(
                        LiveRoom.id, LiveRoom.room_name, LiveRoom.room_platform,
                        LiveRoom.room_owner, LiveRoom.room_url, LiveRoom.live_state,
                    )
                    .order_by(
                        LiveRoom.live_state.desc(),
                        LiveRoom.last_living_time.desc(),
                        LiveRoom.id.asc(),
                    )
                    .tuples()
                )
            ]

    @classmethod
    def list_record_file_room_summary(cls):
        """按直播间汇总录像文件数量，用于文件管理页的直播间维度入口。"""
        with db.connection_context():
            summary_list = cls.list_room_summary_skeleton()
            summary_map = {item['live_room_id']: item for item in summary_list}

            rows = (
                RecordFile.select(
                    RecordFile.live_room_id,
                    fn.COUNT(RecordFile.id).alias('file_count'),
                    fn.MAX(RecordFile.begin_time).alias('last_begin_time'),
                )
                .group_by(RecordFile.live_room_id)
                .dicts()
            )

            orphaned = []
            for row in rows:
                room_id = row.get('live_room_id')
                target = summary_map.get(room_id)
                if target is None:
                    target = {
                        'live_room_id': room_id,
                        'room_name': f'未关联直播间 #{room_id}' if room_id is not None else '未关联直播间',
                        'room_platform': None,
                        'room_owner': None,
                        'room_url': None,
                        'live_state': None,
                        'file_count': 0,
                        'last_begin_time': None,
                    }
                    orphaned.append(target)

                target['file_count'] = row.get('file_count') or 0
                target['last_begin_time'] = row.get('last_begin_time')

            return summary_list + orphaned

    @classmethod
    def delete_record_files_under_path(cls, path_prefix):
        """删除 video 路径位于 path_prefix 之下的录像记录（清理过期目录时配套清理死记录）。"""
        if not path_prefix:
            return 0
        with db.connection_context():
            return RecordFile.delete().where(RecordFile.video.startswith(path_prefix)).execute()

    @classmethod
    def list_claimed_bili_record_file_ids(cls):
        """已被活跃或成功的 B 站投稿任务占用的 RecordFile id。

        不能看 RecordFile.upload_info：抖音即投会整份覆盖该字段。
        """
        claimed = set()
        with db.connection_context():
            query = (
                SubmissionTask
                .select(SubmissionTask.record_file_ids)
                .where(
                    SubmissionTask.platform.in_(list(BILI_SUBMISSION_PLATFORMS)),
                    SubmissionTask.status.in_(list(BILI_CLAIM_STATUSES)),
                    SubmissionTask.record_file_ids.is_null(False),
                )
            )
            for task in query:
                for item in task.record_file_ids or []:
                    try:
                        claimed.add(int(item))
                    except (TypeError, ValueError):
                        continue
        return claimed

    @classmethod
    def list_pending_daily_bili_clips(cls, live_room_id=None):
        """尚未进入 B 站稿件的舞蹈切片（文件仍在磁盘上），按开始时间排序。"""
        claimed = cls.list_claimed_bili_record_file_ids()
        with db.connection_context():
            query = RecordFile.select().where(
                RecordFile.series_code.startswith(CLIP_RECORD_SERIES_PREFIX),
            )
            if live_room_id is not None:
                query = query.where(RecordFile.live_room_id == live_room_id)
            query = query.order_by(RecordFile.begin_time.asc(), RecordFile.id.asc())
            rows = []
            for record in query:
                if record.id in claimed:
                    continue
                video = record.video
                if not video or not os.path.isfile(video):
                    continue
                rows.append(model_to_dict(record))
            return rows

    @classmethod
    def create_submission_task(cls, data):
        """创建投稿任务记录。task_id 由上传调度器共享，用于后续状态回写。"""
        with db.connection_context():
            payload = cls.filter_model_data(SubmissionTask, data)
            payload.setdefault('created_at', datetime.now())
            payload.setdefault('updated_at', datetime.now())
            payload.setdefault('status', SUBMISSION_TASK_STATUS_PENDING)
            payload.setdefault('source', SUBMISSION_TASK_SOURCE_AUTO)
            file_list = payload.get('file_list') or []
            payload.setdefault('file_count', len(file_list))
            task = SubmissionTask.create(**payload)
            return model_to_dict(task)

    @classmethod
    def mark_submission_task_running(cls, task_id, retry_count=0):
        with db.connection_context():
            try:
                task = SubmissionTask.get(SubmissionTask.task_id == task_id)
            except SubmissionTask.DoesNotExist:
                return None

            task.status = SUBMISSION_TASK_STATUS_RUNNING
            task.retry_count = retry_count or 0
            task.updated_at = datetime.now()
            if task.started_at is None:
                task.started_at = task.updated_at
            task.save()
            return model_to_dict(task)

    @classmethod
    def mark_submission_task_retrying(cls, task_id, retry_count, error_message=None):
        with db.connection_context():
            try:
                task = SubmissionTask.get(SubmissionTask.task_id == task_id)
            except SubmissionTask.DoesNotExist:
                return None

            task.status = SUBMISSION_TASK_STATUS_RETRYING
            task.retry_count = retry_count or 0
            task.error_message = error_message
            task.updated_at = datetime.now()
            task.save()
            return model_to_dict(task)

    @classmethod
    def finish_submission_task(cls, task_id, success, result=None, error_message=None):
        with db.connection_context():
            try:
                task = SubmissionTask.get(SubmissionTask.task_id == task_id)
            except SubmissionTask.DoesNotExist:
                return None

            now = datetime.now()
            task.status = SUBMISSION_TASK_STATUS_SUCCESS if success else SUBMISSION_TASK_STATUS_FAILED
            task.error_message = None if success else error_message
            task.result = result
            task.updated_at = now
            task.finished_at = now

            bvid = None
            if success and _is_bili_submission_platform(task.platform):
                from luboman.core.bili_publish import extract_bvid
                bvid = extract_bvid(result) or extract_bvid(task.result)
                if bvid:
                    task.bvid = bvid
                if task.publish_status != PUBLISH_STATUS_PUBLISHED:
                    task.publish_status = PUBLISH_STATUS_REVIEWING

            task.save()

            record_file_ids = task.record_file_ids or []
            if success and record_file_ids:
                upload_info = {
                    'task_id': task.task_id,
                    'platform': task.platform,
                    'status': SUBMISSION_TASK_STATUS_SUCCESS,
                    'finished_at': str(now),
                    'result': result,
                }
                if _is_bili_submission_platform(task.platform):
                    upload_info['publish_status'] = task.publish_status or PUBLISH_STATUS_REVIEWING
                    if bvid or task.bvid:
                        upload_info['bvid'] = bvid or task.bvid
                RecordFile.update(upload_info=upload_info).where(
                    RecordFile.id.in_(record_file_ids)
                ).execute()

            return model_to_dict(task)

    @classmethod
    def mark_submission_task_failed(cls, task_id, error_message, result=None):
        return cls.finish_submission_task(
            task_id,
            success=False,
            result=result,
            error_message=error_message,
        )

    @classmethod
    def list_bili_publish_watch_tasks(cls, now=None, hours=PUBLISH_WATCH_HOURS):
        """8 小时窗口内、尚未公开的 B 站成功投稿，供轮询探测。"""
        now = now or datetime.now()
        cutoff = now - timedelta(hours=hours)
        with db.connection_context():
            query = (
                SubmissionTask
                .select()
                .where(
                    SubmissionTask.platform.in_(list(BILI_SUBMISSION_PLATFORMS)),
                    SubmissionTask.status == SUBMISSION_TASK_STATUS_SUCCESS,
                    (
                        SubmissionTask.publish_status.is_null() |
                        (SubmissionTask.publish_status == PUBLISH_STATUS_REVIEWING)
                    ),
                    (
                        (SubmissionTask.finished_at.is_null() & (SubmissionTask.created_at >= cutoff)) |
                        (SubmissionTask.finished_at >= cutoff)
                    ),
                )
                .order_by(SubmissionTask.finished_at.asc(), SubmissionTask.id.asc())
            )
            return [model_to_dict(item) for item in query]

    @classmethod
    def save_submission_task_bvid(cls, task_id, bvid):
        """补写从上传结果里解析出的 BV 号，不改变已发布状态。"""
        if not task_id or not bvid:
            return None
        with db.connection_context():
            try:
                task = SubmissionTask.get(SubmissionTask.task_id == task_id)
            except SubmissionTask.DoesNotExist:
                return None
            task.bvid = bvid
            if task.publish_status != PUBLISH_STATUS_PUBLISHED:
                task.publish_status = PUBLISH_STATUS_REVIEWING
            task.updated_at = datetime.now()
            task.save()
            cls._merge_record_files_upload_info(task.record_file_ids or [], {
                'bvid': bvid,
                'publish_status': task.publish_status,
            })
            return model_to_dict(task)

    @classmethod
    def mark_submission_task_publish_checked(cls, task_id, checked_at=None):
        with db.connection_context():
            try:
                task = SubmissionTask.get(SubmissionTask.task_id == task_id)
            except SubmissionTask.DoesNotExist:
                return None
            task.publish_checked_at = checked_at or datetime.now()
            task.updated_at = datetime.now()
            task.save()
            return model_to_dict(task)

    @classmethod
    def mark_submission_task_published(cls, task_id, bvid=None, checked_at=None):
        """稿件已在 B 站公开，停止探测。"""
        with db.connection_context():
            try:
                task = SubmissionTask.get(SubmissionTask.task_id == task_id)
            except SubmissionTask.DoesNotExist:
                return None
            now = checked_at or datetime.now()
            if bvid:
                task.bvid = bvid
            task.publish_status = PUBLISH_STATUS_PUBLISHED
            task.publish_checked_at = now
            task.updated_at = now
            task.save()
            extra = {
                'publish_status': PUBLISH_STATUS_PUBLISHED,
            }
            if task.bvid:
                extra['bvid'] = task.bvid
            cls._merge_record_files_upload_info(task.record_file_ids or [], extra)
            return model_to_dict(task)

    @classmethod
    def _merge_record_files_upload_info(cls, record_file_ids, extra):
        if not record_file_ids or not extra:
            return
        records = list(RecordFile.select().where(RecordFile.id.in_(list(record_file_ids))))
        for rec in records:
            info = rec.upload_info if isinstance(rec.upload_info, dict) else {}
            rec.upload_info = {**info, **extra}
            rec.save()

    @classmethod
    def recover_interrupted_submission_tasks(cls):
        """服务重启后内存上传队列不可恢复，收敛旧的未终态任务。"""
        with db.connection_context():
            now = datetime.now()
            return (
                SubmissionTask
                .update(
                    status=SUBMISSION_TASK_STATUS_FAILED,
                    error_message='service restarted before task finished',
                    updated_at=now,
                    finished_at=now,
                )
                .where(SubmissionTask.status.in_([
                    SUBMISSION_TASK_STATUS_PENDING,
                    SUBMISSION_TASK_STATUS_RUNNING,
                    SUBMISSION_TASK_STATUS_RETRYING,
                ]))
                .execute()
            )

    @classmethod
    def list_submission_task(cls, filters=None, page=None, page_size=None):
        filters = filters or {}
        with db.connection_context():
            query = SubmissionTask.select()

            status = (filters.get('status') or '').strip()
            publish_status = (filters.get('publish_status') or '').strip()
            if status == PUBLISH_STATUS_REVIEWING:
                query = query.where(
                    SubmissionTask.platform.in_(list(BILI_SUBMISSION_PLATFORMS)),
                    SubmissionTask.status == SUBMISSION_TASK_STATUS_SUCCESS,
                    (
                        SubmissionTask.publish_status.is_null() |
                        (SubmissionTask.publish_status == PUBLISH_STATUS_REVIEWING)
                    ),
                )
            elif status == PUBLISH_STATUS_PUBLISHED:
                query = query.where(SubmissionTask.publish_status == PUBLISH_STATUS_PUBLISHED)
            elif status:
                query = query.where(SubmissionTask.status == status)

            if publish_status == PUBLISH_STATUS_REVIEWING:
                query = query.where(
                    SubmissionTask.platform.in_(list(BILI_SUBMISSION_PLATFORMS)),
                    SubmissionTask.status == SUBMISSION_TASK_STATUS_SUCCESS,
                    (
                        SubmissionTask.publish_status.is_null() |
                        (SubmissionTask.publish_status == PUBLISH_STATUS_REVIEWING)
                    ),
                )
            elif publish_status == PUBLISH_STATUS_PUBLISHED:
                query = query.where(SubmissionTask.publish_status == PUBLISH_STATUS_PUBLISHED)
            elif publish_status:
                query = query.where(SubmissionTask.publish_status == publish_status)

            source = (filters.get('source') or '').strip()
            if source:
                query = query.where(SubmissionTask.source == source)

            platform = (filters.get('platform') or '').strip()
            if platform:
                query = query.where(SubmissionTask.platform == platform)

            live_room_id = filters.get('live_room_id')
            if live_room_id is not None:
                query = query.where(SubmissionTask.live_room_id == live_room_id)

            keyword = (filters.get('keyword') or '').strip()
            if keyword:
                query = query.where(
                    SubmissionTask.task_id.contains(keyword) |
                    SubmissionTask.room_name.contains(keyword) |
                    SubmissionTask.uploader.contains(keyword) |
                    SubmissionTask.bili_upload_template_name.contains(keyword) |
                    SubmissionTask.bvid.contains(keyword)
                )

            total = query.count()
            query = query.order_by(SubmissionTask.created_at.desc())
            if page and page_size:
                query = query.paginate(page, page_size)

            return [model_to_dict(item) for item in query], total

    @classmethod
    def get_submission_task(cls, task_id=None, row_id=None):
        with db.connection_context():
            if row_id:
                return model_to_dict(SubmissionTask.get_by_id(row_id))
            if task_id:
                return model_to_dict(SubmissionTask.get(SubmissionTask.task_id == task_id))
            raise ValueError('task_id or id is required')

    @classmethod
    def get_submission_task_stats(cls):
        with db.connection_context():
            by_status = {
                row['status']: row['count']
                for row in (
                    SubmissionTask
                    .select(SubmissionTask.status, fn.COUNT(SubmissionTask.id).alias('count'))
                    .group_by(SubmissionTask.status)
                    .dicts()
                )
            }
            by_source = {
                row['source']: row['count']
                for row in (
                    SubmissionTask
                    .select(SubmissionTask.source, fn.COUNT(SubmissionTask.id).alias('count'))
                    .group_by(SubmissionTask.source)
                    .dicts()
                )
            }
            active = sum(by_status.get(status, 0) for status in (
                SUBMISSION_TASK_STATUS_PENDING,
                SUBMISSION_TASK_STATUS_RUNNING,
                SUBMISSION_TASK_STATUS_RETRYING,
            ))
            published = (
                SubmissionTask
                .select()
                .where(SubmissionTask.publish_status == PUBLISH_STATUS_PUBLISHED)
                .count()
            )
            reviewing = (
                SubmissionTask
                .select()
                .where(
                    SubmissionTask.platform.in_(list(BILI_SUBMISSION_PLATFORMS)),
                    SubmissionTask.status == SUBMISSION_TASK_STATUS_SUCCESS,
                    (
                        SubmissionTask.publish_status.is_null() |
                        (SubmissionTask.publish_status == PUBLISH_STATUS_REVIEWING)
                    ),
                )
                .count()
            )
            return {
                'by_status': by_status,
                'by_source': by_source,
                'active': active,
                'reviewing': reviewing,
                'published': published,
                'total': sum(by_status.values()),
            }

    @classmethod
    def get_first_bili_account(cls):
        with db.connection_context():
            return BiliAccount.select().where(BiliAccount.state_active == 1).first()

    # ---------------- 三分屏探测切片任务 ----------------

    @classmethod
    def create_clip_task(cls, data):
        """创建切片任务记录。task_id 由调度器共享，用于后续状态回写。"""
        with db.connection_context():
            payload = cls.filter_model_data(ClipTask, data)
            payload.setdefault('created_at', datetime.now())
            payload.setdefault('updated_at', datetime.now())
            payload.setdefault('status', CLIP_TASK_STATUS_PENDING)
            ids = payload.get('source_record_file_ids') or []
            payload.setdefault('record_file_count', len(ids))
            task = ClipTask.create(**payload)
            return model_to_dict(task)

    @classmethod
    def mark_clip_task_running(cls, task_id):
        with db.connection_context():
            try:
                task = ClipTask.get(ClipTask.task_id == task_id)
            except ClipTask.DoesNotExist:
                return None

            task.status = CLIP_TASK_STATUS_RUNNING
            task.updated_at = datetime.now()
            if task.started_at is None:
                task.started_at = task.updated_at
            task.save()
            return model_to_dict(task)

    @classmethod
    def update_clip_task_progress(cls, task_id, progress, intervals=None):
        """按文件粒度回写进度与已探测区间。"""
        with db.connection_context():
            try:
                task = ClipTask.get(ClipTask.task_id == task_id)
            except ClipTask.DoesNotExist:
                return None

            task.progress = max(0, min(100, int(progress)))
            if intervals is not None:
                task.intervals = intervals
            task.updated_at = datetime.now()
            task.save()
            return model_to_dict(task)

    @classmethod
    def finish_clip_task(cls, task_id, success, clip_record_file_ids=None, intervals=None,
                         error_message=None, only_if_active=False):
        with db.connection_context():
            try:
                task = ClipTask.get(ClipTask.task_id == task_id)
            except ClipTask.DoesNotExist:
                return None

            # only_if_active：看门狗/重试已把任务收敛到终态后，不允许迟到的回写覆盖
            if only_if_active and task.status not in (
                CLIP_TASK_STATUS_PENDING, CLIP_TASK_STATUS_RUNNING,
            ):
                return model_to_dict(task)

            now = datetime.now()
            task.status = CLIP_TASK_STATUS_SUCCESS if success else CLIP_TASK_STATUS_FAILED
            task.error_message = None if success else error_message
            if clip_record_file_ids is not None:
                task.clip_record_file_ids = clip_record_file_ids
                task.clip_count = len(clip_record_file_ids)
            if intervals is not None:
                task.intervals = intervals
            if success:
                task.progress = 100
            task.updated_at = now
            task.finished_at = now
            task.save()
            return model_to_dict(task)

    @classmethod
    def list_stale_running_clip_tasks(cls, timeout_hours):
        """RUNNING 且 updated_at 超过 timeout_hours 未刷新的任务（卡死嫌疑），返回 task_id 列表。"""
        with db.connection_context():
            deadline = datetime.now() - timedelta(hours=float(timeout_hours))
            rows = (
                ClipTask
                .select(ClipTask.task_id)
                .where(
                    (ClipTask.status == CLIP_TASK_STATUS_RUNNING) &
                    (ClipTask.updated_at.is_null(False)) &
                    (ClipTask.updated_at < deadline)
                )
            )
            return [row.task_id for row in rows]

    @classmethod
    def reset_clip_task_for_retry(cls, task_id):
        """把失败任务重置为 PENDING 供重新排队。非失败态拒绝重置（防止重复执行）。"""
        with db.connection_context():
            try:
                task = ClipTask.get(ClipTask.task_id == task_id)
            except ClipTask.DoesNotExist:
                raise ValueError(f'切片任务不存在: {task_id}')
            if task.status != CLIP_TASK_STATUS_FAILED:
                raise ValueError(f'仅失败的任务可重试（当前状态: {task.status}）')
            task.status = CLIP_TASK_STATUS_PENDING
            task.progress = 0
            task.error_message = None
            task.started_at = None
            task.finished_at = None
            task.updated_at = datetime.now()
            task.save()
            return model_to_dict(task)

    @classmethod
    def recover_interrupted_clip_tasks(cls):
        """服务重启后内存队列不可恢复，收敛旧的未终态切片任务。"""
        with db.connection_context():
            now = datetime.now()
            return (
                ClipTask
                .update(
                    status=CLIP_TASK_STATUS_FAILED,
                    error_message='service restarted before task finished',
                    updated_at=now,
                    finished_at=now,
                )
                .where(ClipTask.status.in_([
                    CLIP_TASK_STATUS_PENDING,
                    CLIP_TASK_STATUS_RUNNING,
                ]))
                .execute()
            )

    @classmethod
    def get_record_file(cls, row_id):
        with db.connection_context():
            return model_to_dict(RecordFile.get_by_id(row_id))

    @classmethod
    def _get_template_with_account(cls, template_model, account_model, account_id_attr, account_key, template_id):
        with db.connection_context():
            template = template_model.get_by_id(template_id)
            account_id = getattr(template, account_id_attr, None)
            if account_id is None:
                raise ValueError(f'{template_model._meta.table_name} has no {account_id_attr}')
            account = account_model.get_by_id(account_id)
            template_info = model_to_dict(template)
            template_info[account_key] = model_to_dict(account)
            return template_info

    @classmethod
    def _get_templates_with_accounts(cls, template_model, account_model, account_id_attr, account_key, template_ids, label):
        """2 次 IN 查询批量加载模板与绑定账号，保序并跳过单个失效条目。"""
        ids = list(template_ids or [])
        if not ids:
            return []
        with db.connection_context():
            tpl_map = {
                row['id']: row
                for row in template_model.select().where(template_model.id.in_(ids)).dicts()
            }
            account_ids = {
                row[account_id_attr]
                for row in tpl_map.values()
                if row.get(account_id_attr) is not None
            }
            acc_map = (
                {
                    row['id']: row
                    for row in account_model.select().where(account_model.id.in_(list(account_ids))).dicts()
                }
                if account_ids else {}
            )

        templates = []
        for tid in ids:
            tpl = tpl_map.get(tid)
            if not tpl:
                logger.warning('加载%s失败（模板不存在），已跳过: template_id=%s', label, tid)
                continue
            acc_id = tpl.get(account_id_attr)
            acc = acc_map.get(acc_id) if acc_id is not None else None
            if acc is None:
                logger.warning('加载%s失败（绑定账号无效），已跳过: template_id=%s', label, tid)
                continue
            item = dict(tpl)
            item[account_key] = dict(acc)
            templates.append(item)
        return templates

    @classmethod
    def get_bili_template_with_account(cls, template_id):
        """加载投稿模板及其绑定的账号，返回附带 bili_account 的模板字典。"""
        return cls._get_template_with_account(
            BiliUploadTemplate, BiliAccount, 'bili_account_id', 'bili_account', template_id
        )

    @classmethod
    def get_bili_templates_with_accounts(cls, template_ids):
        """批量加载投稿模板及其绑定账号；单个失效（不存在/无账号）记 warning 跳过，不拖死整批。"""
        return cls._get_templates_with_accounts(
            BiliUploadTemplate, BiliAccount, 'bili_account_id', 'bili_account', template_ids, 'B站投稿模板'
        )

    @classmethod
    def get_douyin_template_with_account(cls, template_id):
        """加载抖音投稿模板及其绑定的账号，返回附带 douyin_account 的模板字典。"""
        return cls._get_template_with_account(
            DouyinUploadTemplate, DouyinAccount, 'douyin_account_id', 'douyin_account', template_id
        )

    @classmethod
    def get_douyin_templates_with_accounts(cls, template_ids):
        """批量加载抖音投稿模板及其绑定账号；单个失效（不存在/无账号）记 warning 跳过，不拖死整批。"""
        return cls._get_templates_with_accounts(
            DouyinUploadTemplate, DouyinAccount, 'douyin_account_id', 'douyin_account', template_ids, '抖音投稿模板'
        )

    @classmethod
    def list_clip_task(cls, filters=None, page=None, page_size=None):
        filters = filters or {}
        with db.connection_context():
            query = ClipTask.select()

            status = (filters.get('status') or '').strip()
            if status:
                query = query.where(ClipTask.status == status)

            live_room_id = filters.get('live_room_id')
            if live_room_id is not None:
                query = query.where(ClipTask.live_room_id == live_room_id)

            keyword = (filters.get('keyword') or '').strip()
            if keyword:
                query = query.where(
                    ClipTask.task_id.contains(keyword) |
                    ClipTask.room_name.contains(keyword)
                )

            total = query.count()
            query = query.order_by(ClipTask.created_at.desc())
            if page and page_size:
                query = query.paginate(page, page_size)

            return [model_to_dict(item) for item in query], total

    @classmethod
    def get_clip_task(cls, task_id=None, row_id=None):
        with db.connection_context():
            if row_id:
                return model_to_dict(ClipTask.get_by_id(row_id))
            if task_id:
                return model_to_dict(ClipTask.get(ClipTask.task_id == task_id))
            raise ValueError('task_id or id is required')

    @classmethod
    def get_clip_task_stats(cls):
        with db.connection_context():
            by_status = {
                row['status']: row['count']
                for row in (
                    ClipTask
                    .select(ClipTask.status, fn.COUNT(ClipTask.id).alias('count'))
                    .group_by(ClipTask.status)
                    .dicts()
                )
            }
            active = sum(by_status.get(status, 0) for status in (
                CLIP_TASK_STATUS_PENDING,
                CLIP_TASK_STATUS_RUNNING,
            ))
            return {
                'by_status': by_status,
                'active': active,
                'total': sum(by_status.values()),
            }

    @classmethod
    def upsert_clip_record_file(cls, data):
        """按 video 路径查重插入/更新切片文件记录，返回 (record_dict, created)。"""
        video = data.get('video')
        if not video:
            raise ValueError('video is required')
        with db.connection_context():
            payload = cls.filter_model_data(RecordFile, data)
            payload['status'] = RECORD_FILE_STATUS_COMPLETED
            try:
                record = RecordFile.get(RecordFile.video == video)
            except RecordFile.DoesNotExist:
                record = RecordFile.create(**payload)
                return model_to_dict(record), True

            for key, value in payload.items():
                setattr(record, key, value)
            record.save()
            return model_to_dict(record), False

    @classmethod
    def load_config(cls):
        with db.connection_context():
            res = {}
            for ls in GlobalConfig.select():
                res[ls.key] = ls.value

            return res

    def backup(self):
        """备份数据库"""
        pass
