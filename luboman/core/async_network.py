import asyncio
from collections import OrderedDict
import json
import logging
import time
from typing import List, Dict, Optional, Tuple, Any
from dataclasses import dataclass

logger = logging.getLogger('luboman')


@dataclass
class NetworkRequest:
    """网络请求数据结构"""
    url: str
    method: str = 'GET'
    headers: Optional[Dict[str, str]] = None
    data: Optional[Any] = None
    timeout: float = 30.0
    room_id: Optional[str] = None
    request_type: str = 'general'  # status_check, download, api
    priority: int = 0


@dataclass
class NetworkResponse:
    """网络响应数据结构"""
    success: bool
    status_code: Optional[int] = None
    data: Optional[Any] = None
    error: Optional[str] = None
    response_time: float = 0.0
    room_id: Optional[str] = None
    request_type: str = 'general'


class AsyncNetworkManager:
    """异步网络请求管理器 - 解决网络IO阻塞问题"""
    
    def __init__(self, max_concurrent: int = 100, max_per_host: int = 20):
        self.max_concurrent = max_concurrent
        self.max_per_host = max_per_host
        self.session: Optional[Any] = None
        self.semaphore = asyncio.Semaphore(max_concurrent)
        
        # 性能统计
        self.stats = {
            'requests_total': 0,
            'requests_success': 0,
            'requests_failed': 0,
            'average_response_time': 0.0,
            'concurrent_requests': 0
        }
        
        # 请求缓存 (O(1) OrderedDict LRU 缓存，按精确键避免哈希碰撞)
        self.cache: OrderedDict[Tuple[str, str, Tuple[Tuple[str, str], ...]], Tuple[Any, float]] = OrderedDict()
        self.cache_ttl = 30.0  # 缓存30秒
        self.max_cache_size = 1000
        self.max_cache_payload_size = 512 * 1024
        self.max_response_payload_size = 20 * 1024 * 1024

        self._aiohttp = None
        self._closed = False
    
    async def __aenter__(self):
        """异步上下文管理器入口"""
        await self.start()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """异步上下文管理器出口"""
        await self.close()
    
    async def start(self):
        """启动网络管理器"""
        if self.session and not self.session.closed:
            return

        import aiohttp
        self._aiohttp = aiohttp
        
        # 配置连接器
        connector = aiohttp.TCPConnector(
            limit=self.max_concurrent * 2,  # 总连接池大小
            limit_per_host=self.max_per_host,
            ttl_dns_cache=300,  # DNS缓存5分钟
            use_dns_cache=True,
            enable_cleanup_closed=True,
            keepalive_timeout=60
        )
        
        # 配置超时
        timeout = aiohttp.ClientTimeout(
            total=30,  # 总超时
            connect=10,  # 连接超时
            sock_read=20  # 读取超时
        )
        
        self.session = aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
        )
        
        logger.info(f"异步网络管理器启动，最大并发: {self.max_concurrent}")
        self._closed = False
    
    async def close(self):
        """关闭网络管理器"""
        if self._closed:
            return
            
        self._closed = True
        
        if self.session and not self.session.closed:
            await self.session.close()
            # 等待连接完全关闭
            await asyncio.sleep(0.1)
        
        # 清理缓存
        self.cache.clear()
        self.stats['concurrent_requests'] = 0
        
        logger.info("异步网络管理器已关闭")
    
    def _get_cache_key(self, request: NetworkRequest) -> Tuple[str, str, Tuple[Tuple[str, str], ...]]:
        """生成确定性精确缓存键（避免 hash() 碰撞导致跨头/跨用户缓存污染）。"""
        headers = tuple(sorted(request.headers.items())) if request.headers else ()
        return (request.method, request.url, headers)

    def _is_cacheable(self, request: NetworkRequest, data: Optional[Any] = None) -> bool:
        """判断请求/响应是否适合放入内存缓存。"""
        if request.method != 'GET' or request.request_type == 'download':
            return False

        if data is None:
            return True

        try:
            if isinstance(data, (bytes, bytearray, str)) and len(data) > self.max_cache_payload_size:
                return False
        except Exception:
            return False

        return True

    def _check_cache(self, cache_key) -> Optional[Any]:
        """O(1) 检查并刷新 LRU 缓存。"""
        entry = self.cache.get(cache_key)
        if entry is None:
            return None
        data, timestamp = entry
        if time.monotonic() - timestamp < self.cache_ttl:
            self.cache.move_to_end(cache_key)
            return data
        del self.cache[cache_key]
        return None

    def _set_cache(self, cache_key, data: Any):
        """O(1) 写入 LRU 缓存并在超容量时淘汰最久未使用条目。"""
        if isinstance(data, (bytes, bytearray, str)) and len(data) > self.max_cache_payload_size:
            return

        now = time.monotonic()
        if cache_key in self.cache:
            self.cache.move_to_end(cache_key)
        self.cache[cache_key] = (data, now)

        while len(self.cache) > self.max_cache_size:
            self.cache.popitem(last=False)

    async def _read_limited_response_bytes(self, response) -> bytes:
        content_length = response.headers.get('Content-Length')
        if content_length:
            try:
                if int(content_length) > self.max_response_payload_size:
                    raise ValueError(f"响应体过大: {content_length} bytes")
            except ValueError as e:
                if "响应体过大" in str(e):
                    raise

        data = await response.content.read(self.max_response_payload_size + 1)
        if len(data) > self.max_response_payload_size:
            raise ValueError(f"响应体超过限制: {self.max_response_payload_size} bytes")
        return data

    def _decode_response_text(self, response, data: bytes) -> str:
        charset = response.charset or 'utf-8'
        return data.decode(charset, errors='replace')

    def _is_binary_response(self, request: NetworkRequest, content_type: str) -> bool:
        if request.request_type == 'download':
            return True
        return any(
            binary_type in content_type
            for binary_type in ['image/', 'video/', 'audio/', 'application/octet-stream']
        )

    async def _read_response_data(self, response, request: NetworkRequest, content_type: str):
        data = await self._read_limited_response_bytes(response)
        if 'application/json' in content_type:
            return json.loads(self._decode_response_text(response, data))
        if self._is_binary_response(request, content_type):
            return data
        return self._decode_response_text(response, data)
    
    async def single_request(self, request: NetworkRequest) -> NetworkResponse:
        """执行单个网络请求"""
        if self._closed:
            return NetworkResponse(
                success=False,
                error="网络管理器已关闭",
                room_id=request.room_id,
                request_type=request.request_type
            )

        if not self.session or self.session.closed:
            await self.start()
        
        # 仅对可缓存请求构造键并查缓存
        cacheable = self._is_cacheable(request)
        cache_key = self._get_cache_key(request) if cacheable else None
        if cacheable:
            cached_data = self._check_cache(cache_key)
            if cached_data is not None:
                return NetworkResponse(
                    success=True,
                    status_code=200,
                    data=cached_data,
                    response_time=0.001,  # 缓存响应时间
                    room_id=request.room_id,
                    request_type=request.request_type
                )
        
        start_time = time.time()
        counted_concurrency = False
        
        try:
            async with self.semaphore:  # 控制并发数
                self.stats['concurrent_requests'] += 1
                counted_concurrency = True

                aiohttp = self._aiohttp
                if aiohttp is None:
                    import aiohttp as _aiohttp
                    self._aiohttp = aiohttp = _aiohttp
                
                # 准备请求参数
                kwargs = {
                    'headers': request.headers or {},
                    'timeout': aiohttp.ClientTimeout(total=request.timeout)
                }
                
                if request.data is not None:
                    if request.method in ['POST', 'PUT', 'PATCH']:
                        if isinstance(request.data, dict):
                            kwargs['json'] = request.data
                        else:
                            kwargs['data'] = request.data
                
                # 执行请求
                async with self.session.request(
                    request.method,
                    request.url,
                    **kwargs
                ) as response:
                    response_time = time.time() - start_time
                    self.stats['requests_total'] += 1
                    
                    # 读取响应数据
                    content_type = response.headers.get('Content-Type', '').lower()
                    try:
                        response_data = await self._read_response_data(response, request, content_type)
                    except Exception as e:
                        self.stats['requests_failed'] += 1
                        return NetworkResponse(
                            success=False,
                            status_code=response.status,
                            error=f"读取响应失败: {e}",
                            response_time=response_time,
                            room_id=request.room_id,
                            request_type=request.request_type
                        )
                    
                    if response.status < 400:
                        self.stats['requests_success'] += 1
                        
                        # 缓存成功的GET请求
                        if response.status == 200 and self._is_cacheable(request, response_data):
                            self._set_cache(cache_key, response_data)
                        
                        # 更新平均响应时间
                        total_requests = self.stats['requests_success']
                        old_avg = self.stats['average_response_time']
                        self.stats['average_response_time'] = (
                            (old_avg * (total_requests - 1) + response_time) / total_requests
                        )
                        
                        return NetworkResponse(
                            success=True,
                            status_code=response.status,
                            data=response_data,
                            response_time=response_time,
                            room_id=request.room_id,
                            request_type=request.request_type
                        )
                    else:
                        self.stats['requests_failed'] += 1
                        return NetworkResponse(
                            success=False,
                            status_code=response.status,
                            error=f"HTTP {response.status}: {response_data}",
                            response_time=response_time,
                            room_id=request.room_id,
                            request_type=request.request_type
                        )
        
        except asyncio.TimeoutError:
            self.stats['requests_failed'] += 1
            return NetworkResponse(
                success=False,
                error="请求超时",
                response_time=time.time() - start_time,
                room_id=request.room_id,
                request_type=request.request_type
            )
        
        except Exception as e:
            self.stats['requests_failed'] += 1
            return NetworkResponse(
                success=False,
                error=f"请求异常: {str(e)}",
                response_time=time.time() - start_time,
                room_id=request.room_id,
                request_type=request.request_type
            )
        finally:
            if counted_concurrency:
                self.stats['concurrent_requests'] = max(0, self.stats['concurrent_requests'] - 1)
    
    async def batch_requests(self, requests: List[NetworkRequest]) -> List[NetworkResponse]:
        """批量执行网络请求"""
        if not requests:
            return []
        
        # 精简频繁debug日志：批量请求信息会在完成时的info日志中体现
        start_time = time.time()
        
        # 按优先级执行，但保持返回顺序与输入列表一致。
        indexed_requests = sorted(
            enumerate(requests),
            key=lambda item: (item[1].priority, item[0])
        )

        final_responses: List[Optional[NetworkResponse]] = [None] * len(requests)
        request_iter = iter(indexed_requests)
        worker_count = min(len(indexed_requests), max(1, self.max_concurrent))

        async def worker():
            while True:
                try:
                    original_index, request = next(request_iter)
                except StopIteration:
                    return

                try:
                    response = await self.single_request(request)
                except Exception as e:
                    response = NetworkResponse(
                        success=False,
                        error=f"批量请求异常: {str(e)}",
                        room_id=request.room_id,
                        request_type=request.request_type
                    )

                final_responses[original_index] = response

        await asyncio.gather(*(worker() for _ in range(worker_count)))

        final_responses = [response for response in final_responses if response is not None]
        
        total_time = time.time() - start_time
        success_count = sum(1 for r in final_responses if r.success)
        
        logger.info(
            f"批量网络请求完成 - "
            f"总数: {len(requests)}, "
            f"成功: {success_count}, "
            f"耗时: {total_time:.2f}s, "
            f"平均: {total_time/len(requests):.3f}s/req"
        )
        
        return final_responses
    
    async def batch_status_check(self, room_list: List[Dict]) -> List[NetworkResponse]:
        """批量检查直播状态"""
        requests = []
        
        for room in room_list:
            # 根据房间平台构造状态检查请求
            request = self._create_status_check_request(room)
            if request:
                requests.append(request)
        
        return await self.batch_requests(requests)
    
    def _create_status_check_request(self, room_data: Dict) -> Optional[NetworkRequest]:
        """根据房间数据创建状态检查请求"""
        platform = room_data.get('room_platform', '').lower()
        room_url = room_data.get('room_url', '')
        room_id = str(room_data.get('id', ''))
        
        if not room_url:
            return None
        
        # 这里需要根据实际的平台API来构造请求
        # 示例：针对不同平台的API
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': room_url
        }
        
        return NetworkRequest(
            url=room_url,  # 实际应用中应该是平台的API地址
            method='GET',
            headers=headers,
            timeout=15.0,
            room_id=room_id,
            request_type='status_check',
            priority=1  # 状态检查优先级
        )
    
    async def batch_download_assets(self, asset_list: List[Dict]) -> List[NetworkResponse]:
        """批量下载资源（封面、头像等）"""
        requests = []
        
        for asset in asset_list:
            request = NetworkRequest(
                url=asset['url'],
                method='GET',
                headers=asset.get('headers', {}),
                timeout=30.0,
                room_id=asset.get('room_id'),
                request_type='download',
                priority=2  # 下载优先级较低
            )
            requests.append(request)
        
        return await self.batch_requests(requests)
    
    def get_stats(self) -> Dict[str, Any]:
        """获取网络管理器统计信息"""
        return {
            **self.stats,
            'cache_size': len(self.cache),
            'session_closed': self.session is None or self.session.closed if self.session else True
        }
    
    async def stop(self):
        """停止网络管理器 - 兼容组件接口"""
        await self.close()
    
    async def health_check(self) -> bool:
        """健康检查"""
        try:
            request = NetworkRequest(
                url='https://www.baidu.com',
                method='GET',
                timeout=5.0,
                request_type='health_check'
            )
            
            response = await self.single_request(request)
            return response.success
        except Exception:
            return False


# 全局异步网络管理器实例
async_network_manager = AsyncNetworkManager(max_concurrent=150, max_per_host=30)
