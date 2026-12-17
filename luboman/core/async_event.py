import asyncio
import inspect
import itertools
import logging
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from luboman.core.async_utils import run_blocking

logger = logging.getLogger('luboman')

# 全局序列号生成器，确保事件的唯一性
_event_sequence = itertools.count()
_dataclass_kwargs = {'slots': True} if sys.version_info >= (3, 10) else {}


@dataclass(**_dataclass_kwargs)
class AsyncEvent:
    """异步事件对象"""
    type_: str  # 事件类型
    args: tuple = ()
    data: dict = field(default_factory=dict)  # 事件数据
    room_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    priority: int = 0  # 优先级，数字越小优先级越高
    sequence: int = field(default_factory=lambda: next(_event_sequence))  # 序列号，用于比较

    def __post_init__(self):
        if self.room_id is None and isinstance(self.data, dict):
            room_id = self.data.get('room_id')
            if room_id is not None:
                self.room_id = str(room_id)
        elif self.room_id is not None and isinstance(self.data, dict):
            self.room_id = str(self.room_id)
            self.data.setdefault('room_id', self.room_id)

    def __lt__(self, other):
        """定义小于比较，首先按优先级，然后按序列号"""
        if not isinstance(other, AsyncEvent):
            return NotImplemented
        if self.priority != other.priority:
            return self.priority < other.priority
        return self.sequence < other.sequence

    def __le__(self, other):
        if not isinstance(other, AsyncEvent):
            return NotImplemented
        return self < other or self == other

    def __gt__(self, other):
        if not isinstance(other, AsyncEvent):
            return NotImplemented
        return not self <= other

    def __ge__(self, other):
        if not isinstance(other, AsyncEvent):
            return NotImplemented
        return not self < other

    def __eq__(self, other):
        """定义相等比较，基于序列号（每个事件都是唯一的）"""
        if not isinstance(other, AsyncEvent):
            return NotImplemented
        return self.sequence == other.sequence

    def __hash__(self):
        return hash(self.sequence)


@dataclass(**_dataclass_kwargs)
class _HandlerEntry:
    """不可变处理器注册项：不修改调用方函数对象属性，支持同函数多 room_id 注册。"""
    priority: int
    room_id: Optional[str]
    handler: Callable
    is_coro: bool


def _insert_sorted(entries: List[_HandlerEntry], entry: _HandlerEntry) -> None:
    """按 priority 升序稳定插入。"""
    for i, existing in enumerate(entries):
        if existing.priority > entry.priority:
            entries.insert(i, entry)
            return
    entries.append(entry)


class AsyncEventManager:
    """异步事件管理器 - 基于 (event_type, room_id) O(1) 路由与单协程零 Task 直调"""

    def __init__(self, worker_count: int = 4, queue_size: int = 5000):
        self.event_queue = asyncio.PriorityQueue(maxsize=queue_size)
        # 全局处理器（room_id=None）与房间作用域处理器分开索引，消除 O(R) 线性扫描
        self._global_handlers: Dict[str, List[_HandlerEntry]] = {}
        self._room_handlers: Dict[str, Dict[str, List[_HandlerEntry]]] = {}
        self._handlers_count = 0
        self.running = False
        self.worker_tasks: List[asyncio.Task] = []
        self.stats_task: Optional[asyncio.Task] = None
        self.worker_count = worker_count

        self.stats = {
            'events_processed': 0,
            'events_failed': 0,
            'events_dropped': 0,
            'average_processing_time': 0.0,
            'queue_size': 0,
        }

        # 惰性初始化同步处理器兜底线程池，避免无同步处理器时空占线程
        self._thread_pool: Optional[ThreadPoolExecutor] = None
        self._thread_pool_shutdown = False

    @property
    def thread_pool(self) -> ThreadPoolExecutor:
        if self._thread_pool is None or self._thread_pool_shutdown:
            self._thread_pool = ThreadPoolExecutor(
                max_workers=4,
                thread_name_prefix='AsyncEvent-Sync',
            )
            self._thread_pool_shutdown = False
        return self._thread_pool

    async def start(self):
        """启动异步事件管理器"""
        if self.running:
            return

        self.running = True
        logger.info(f"启动异步事件管理器，工作进程数: {self.worker_count}")

        for i in range(self.worker_count):
            task = asyncio.create_task(
                self._event_worker(f"async-worker-{i}"),
                name=f"async-worker-{i}",
            )
            self.worker_tasks.append(task)

        self.stats_task = asyncio.create_task(
            self._stats_reporter(),
            name="async-stats-reporter",
        )
        logger.info("异步事件管理器启动完成")

    async def stop(self):
        """停止异步事件管理器"""
        if not self.running:
            return

        logger.info("正在关闭异步事件管理器...")
        self.running = False

        if self.stats_task and not self.stats_task.done():
            self.stats_task.cancel()

        tasks = list(self.worker_tasks)
        if self.stats_task:
            tasks.append(self.stats_task)

        if tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True),
                    timeout=5.0,
                )
            except asyncio.TimeoutError:
                logger.warning("异步事件管理器关闭超时，强制终止")
                for task in tasks:
                    if not task.done():
                        task.cancel()

        self._drain_event_queue()

        if self._thread_pool is not None and not self._thread_pool_shutdown:
            self._thread_pool.shutdown(wait=True)
            self._thread_pool_shutdown = True

        self._global_handlers.clear()
        self._room_handlers.clear()
        self._handlers_count = 0
        self.worker_tasks.clear()
        self.stats_task = None
        logger.info("异步事件管理器已关闭")

    def _drain_event_queue(self):
        """释放关闭时仍留在队列中的事件引用。"""
        drained = 0
        while True:
            try:
                self.event_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            self.event_queue.task_done()
            drained += 1

        self.stats['queue_size'] = self.event_queue.qsize()
        if drained:
            logger.info(f"已清理 {drained} 个未处理的异步事件")

    async def _event_worker(self, worker_name: str):
        """事件处理工作器"""
        while self.running:
            try:
                try:
                    event = await asyncio.wait_for(
                        self.event_queue.get(),
                        timeout=1.0,
                    )
                except asyncio.TimeoutError:
                    continue

                start_time = time.perf_counter()
                try:
                    await self._process_event_async(event, worker_name)

                    processing_time = time.perf_counter() - start_time
                    total_events = self.stats['events_processed'] + 1
                    self.stats['events_processed'] = total_events
                    old_avg = self.stats['average_processing_time']
                    self.stats['average_processing_time'] = (
                        (old_avg * (total_events - 1) + processing_time) / total_events
                    )
                finally:
                    self.event_queue.task_done()

            except asyncio.CancelledError:
                break
            except Exception as e:
                self.stats['events_failed'] += 1
                logger.error(f"事件工作器 {worker_name} 处理事件失败: {e}")
                logger.debug(f"错误详情: {traceback.format_exc()}")

    async def _dispatch_return_events(self, result: Any):
        if isinstance(result, AsyncEvent):
            await self.send_event(result)
        elif isinstance(result, (list, tuple)):
            for sub_event in result:
                if isinstance(sub_event, AsyncEvent):
                    await self.send_event(sub_event)

    async def _process_event_async(self, event: AsyncEvent, worker_name: str):
        """异步处理单个事件：O(1) 定位目标处理器，单处理器零 Task 直调。"""
        if not self.running:
            return

        event_type = event.type_
        global_entries = self._global_handlers.get(event_type)
        room_entries = None
        event_room_id = event.room_id
        if event_room_id is not None:
            room_bucket = self._room_handlers.get(event_type)
            if room_bucket is not None:
                room_entries = room_bucket.get(event_room_id)

        if not global_entries and not room_entries:
            return

        # 99% 热路径：单一匹配处理器，免 create_task 与 gather 分配开销
        if room_entries and not global_entries and len(room_entries) == 1:
            entry = room_entries[0]
            try:
                result = await (
                    entry.handler(event)
                    if entry.is_coro
                    else self._run_sync_handler(entry.handler, event)
                )
            except Exception as exc:
                logger.error(f"事件处理器执行失败 ({worker_name}): {exc}")
                return
            if result:
                await self._dispatch_return_events(result)
            return

        if global_entries and not room_entries and len(global_entries) == 1:
            entry = global_entries[0]
            try:
                result = await (
                    entry.handler(event)
                    if entry.is_coro
                    else self._run_sync_handler(entry.handler, event)
                )
            except Exception as exc:
                logger.error(f"事件处理器执行失败 ({worker_name}): {exc}")
                return
            if result:
                await self._dispatch_return_events(result)
            return

        # 多处理器并发路径
        matched: List[_HandlerEntry] = []
        if global_entries:
            matched.extend(global_entries)
        if room_entries:
            matched.extend(room_entries)
        if global_entries and room_entries:
            matched.sort(key=lambda e: e.priority)

        handler_tasks = [
            asyncio.create_task(self._run_entry(entry, event))
            for entry in matched
        ]
        results = await asyncio.gather(*handler_tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.error(f"事件处理器执行失败 ({worker_name}): {result}")
            elif result:
                await self._dispatch_return_events(result)

    async def _run_entry(self, entry: _HandlerEntry, event: AsyncEvent):
        if entry.is_coro:
            return await entry.handler(event)
        return await self._run_sync_handler(entry.handler, event)

    async def _run_sync_handler(self, handler: Callable, event: AsyncEvent):
        result = await run_blocking(handler, event, executor=self.thread_pool)
        if inspect.isawaitable(result):
            return await result
        return result

    async def _run_handler(self, handler: Callable, event: AsyncEvent):
        """运行单个事件处理器，统一支持同步、异步和返回 awaitable 的处理器。"""
        if asyncio.iscoroutinefunction(handler):
            return await handler(event)
        return await self._run_sync_handler(handler, event)

    async def send_event(self, event: AsyncEvent):
        """发送事件到异步队列"""
        if not self.running:
            return

        try:
            self.event_queue.put_nowait(event)
            self.stats['queue_size'] = self.event_queue.qsize()
        except asyncio.QueueFull:
            if event.priority <= 1:
                try:
                    await asyncio.wait_for(self.event_queue.put(event), timeout=0.1)
                    self.stats['queue_size'] = self.event_queue.qsize()
                    return
                except (asyncio.QueueFull, asyncio.TimeoutError):
                    pass

            self.stats['events_failed'] += 1
            self.stats['events_dropped'] += 1
            logger.warning(f"异步事件队列饱和，丢弃事件: {event.type_}")

    def register_handler(self, event_type: str, handler: Callable, priority: int = 0,
                         room_id: Optional[str] = None):
        """注册事件处理器（不修改函数对象属性，按 room_id 分桶实现 O(1) 派发）。"""
        scoped_room_id = str(room_id) if room_id is not None else None
        entry = _HandlerEntry(
            priority=priority,
            room_id=scoped_room_id,
            handler=handler,
            is_coro=asyncio.iscoroutinefunction(handler),
        )

        if scoped_room_id is None:
            bucket = self._global_handlers.setdefault(event_type, [])
            _insert_sorted(bucket, entry)
        else:
            room_map = self._room_handlers.setdefault(event_type, {})
            bucket = room_map.setdefault(scoped_room_id, [])
            _insert_sorted(bucket, entry)

        self._handlers_count += 1
        return handler

    def unregister_handler(self, event_type: str, handler: Callable,
                           room_id: Optional[str] = None):
        """注销事件处理器。指定 room_id 时 O(1) 定位，未指定时同时清理全局与房间桶。"""
        removed = 0

        if room_id is None:
            global_bucket = self._global_handlers.get(event_type)
            if global_bucket:
                before = len(global_bucket)
                global_bucket[:] = [e for e in global_bucket if e.handler != handler]
                removed += before - len(global_bucket)
                if not global_bucket:
                    del self._global_handlers[event_type]

            room_map = self._room_handlers.get(event_type)
            if room_map:
                empty_rooms = []
                for rid, bucket in room_map.items():
                    before = len(bucket)
                    bucket[:] = [e for e in bucket if e.handler != handler]
                    removed += before - len(bucket)
                    if not bucket:
                        empty_rooms.append(rid)
                for rid in empty_rooms:
                    del room_map[rid]
                if not room_map:
                    del self._room_handlers[event_type]
        else:
            scoped_room_id = str(room_id)
            room_map = self._room_handlers.get(event_type)
            if room_map and scoped_room_id in room_map:
                bucket = room_map[scoped_room_id]
                before = len(bucket)
                bucket[:] = [e for e in bucket if e.handler != handler]
                removed += before - len(bucket)
                if not bucket:
                    del room_map[scoped_room_id]
                if not room_map:
                    del self._room_handlers[event_type]

        self._handlers_count = max(0, self._handlers_count - removed)

    def register(self, event_type: str, priority: int = 0,
                 handler_priority: Optional[int] = None,
                 room_id: Optional[str] = None):
        """装饰器：注册事件处理器"""
        actual_priority = priority if handler_priority is None else handler_priority

        def decorator(func):
            return self.register_handler(
                event_type,
                func,
                priority=actual_priority,
                room_id=room_id,
            )

        return decorator

    async def _stats_reporter(self):
        """定期报告性能统计"""
        while self.running:
            try:
                await asyncio.sleep(300)
                if self.stats['events_processed'] > 0:
                    logger.info(
                        f"异步事件统计 - "
                        f"已处理: {self.stats['events_processed']}, "
                        f"失败: {self.stats['events_failed']}, "
                        f"队列大小: {self.stats['queue_size']}, "
                        f"平均处理时间: {self.stats['average_processing_time']:.3f}s"
                    )
                    if self.stats['queue_size'] > 1000:
                        logger.warning(f"异步事件队列积压严重: {self.stats['queue_size']}")
                    if self.stats['average_processing_time'] > 1.0:
                        logger.warning(f"事件处理平均耗时过高: {self.stats['average_processing_time']:.3f}s")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"统计报告失败: {e}")

    def get_stats(self) -> Dict[str, Any]:
        """获取当前统计信息"""
        return {
            **self.stats,
            'queue_size': self.event_queue.qsize(),
            'worker_count': len(self.worker_tasks),
            'handlers_count': self._handlers_count,
        }


class AsyncEventType:
    """异步事件类型定义"""
    EVENT_CHECK_STATUS = "check-status"
    EVENT_DOWNLOAD_ASSET = "download-asset"
    EVENT_UPDATE_DB_ROOM_DATA = "update-db-room-data"
    EVENT_REFRESH_ROOM_INFO = "refresh-room-info"
    EVENT_PRE_RECORD = "pre-record"
    EVENT_RECORD = "record"
    EVENT_RECORD_COMPLETED = "record-completed"
    EVENT_RECORD_SEGMENT = "record-segment"
    EVENT_NOTIFY = "notify-event"
    EVENT_UPLOAD_BILI = "upload-bili"
    EVENT_UPLOAD_BILI_COMPLETED = "upload-bili-completed"
    EVENT_UPLOAD = "upload"
    EVENT_UPLOAD_COMPLETED = "upload-completed"

    EVENT_BATCH_CHECK_STATUS = "batch-check-status"
    EVENT_BATCH_UPDATE_DB = "batch-update-db"
    EVENT_BATCH_DOWNLOAD_ASSETS = "batch-download-assets"


# 全局异步事件管理器实例
async_event_manager = AsyncEventManager(worker_count=6, queue_size=10000)
