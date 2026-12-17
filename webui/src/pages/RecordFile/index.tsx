import PageHeader from '@/components/PageHeader';
import services from '@/services/luboman';
import {
  boolFromFormValue,
  extractBvid,
  formatRelative,
  formatRelativeMs,
  getPlatformMeta,
  humanDuration,
  humanSize,
  isBiliUploadInfo,
  PLATFORM_OPTIONS,
  STORAGE_LABELS,
  STORAGE_PLATFORM_OPTIONS,
} from '@/utils/format';
import {
  CloudServerOutlined,
  CloudUploadOutlined,
  DownOutlined,
  RedoOutlined,
  ReloadOutlined,
  ScissorOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import {
  ModalForm,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
} from '@ant-design/pro-components';
import { history, useSearchParams } from '@umijs/max';
import {
  Alert,
  Button,
  Collapse,
  DatePicker,
  Dropdown,
  Empty,
  Input,
  Modal,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tag,
  Tooltip,
  message,
  notification,
} from 'antd';
import type { MenuProps } from 'antd';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import FlvPlayer from './FlvPlayer';
import styles from './index.less';

const {
  getRecordFileDownloadUrl,
  getRecordFileStreamUrl,
  listRecordFile,
  listRecordFileRoomSummary,
  publishRecordFileToBili,
  publishRecordFileToDouyin,
  publishRecordFileToStorage,
} = services.RecordFile;
const { detectDanceClip } = services.ClipTask;
const { listLiveRoom } = services.LiveRoom;
const { listBiliUploadTemplate } = services.BiliUploadTemplate;
const { listDouyinUploadTemplate } = services.DouyinUploadTemplate;

const ALL_ROOM_KEY = 'all';
type RoomFilterKey = typeof ALL_ROOM_KEY | number;
const RECORD_STATUS_RECORDING = 'RECORDING';
const RECORD_STATUS_COMPLETED = 'COMPLETED';

function roomSummaryName(room: API.RecordFileRoomSummary): string {
  return (
    room.room_name ||
    (room.live_room_id ? `直播间 #${room.live_room_id}` : '未命名直播间')
  );
}

function isRecordCompleted(row: API.RecordFileInfo): boolean {
  return (row.status || RECORD_STATUS_COMPLETED) === RECORD_STATUS_COMPLETED;
}

function isClipRecord(row: API.RecordFileInfo): boolean {
  return !!row.series_code && row.series_code.startsWith('CLIP:');
}

function isFlvRecord(row?: API.RecordFileInfo): boolean {
  if (!row) return false;
  const path = row.stream_url || row.video || row.filename || '';
  return /\.flv(?:$|\?)/i.test(path);
}

function renderPublishStatus(info?: any) {
  if (!info) return <span className="lb-muted">未投稿</span>;
  const bvid = extractBvid(info);
  if (isBiliUploadInfo(info)) {
    const published = info.publish_status === 'PUBLISHED';
    const tag = published ? (
      <Tag color="success">已发布</Tag>
    ) : (
      <Tag color="warning">审核中</Tag>
    );
    if (bvid) {
      return (
        <a
          href={`https://www.bilibili.com/video/${bvid}`}
          target="_blank"
          rel="noopener noreferrer"
          title={`前往 B 站查看 ${bvid}`}
        >
          {tag}
        </a>
      );
    }
    return tag;
  }
  const tag = <Tag color="success">已投稿</Tag>;
  if (bvid) {
    return (
      <a
        href={`https://www.bilibili.com/video/${bvid}`}
        target="_blank"
        rel="noopener noreferrer"
      >
        {tag}
      </a>
    );
  }
  return tag;
}

const RecordFileList: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();

  // 左侧直播间汇总
  const [roomSummary, setRoomSummary] = useState<API.RecordFileRoomSummary[]>(
    [],
  );
  const [roomsLoading, setRoomsLoading] = useState(false);
  const [roomSearch, setRoomSearch] = useState('');

  // 从 URL 初始化房间上下文（支持跨页面跳转和刷新保留）
  const [activeRoomKey, setActiveRoomKey] = useState<RoomFilterKey>(() => {
    const rid = searchParams.get('roomId');
    if (rid && !Number.isNaN(Number(rid))) return Number(rid);
    return ALL_ROOM_KEY;
  });

  // 筛选条件
  const [keyword, setKeyword] = useState(() => searchParams.get('keyword') || '');
  const [appliedKeyword, setAppliedKeyword] = useState(
    () => searchParams.get('keyword') || '',
  );
  const [platform, setPlatform] = useState<string | undefined>(
    () => searchParams.get('platform') || undefined,
  );
  const [dateStr, setDateStr] = useState<string | undefined>();
  const [existsOnly, setExistsOnly] = useState(true);

  // 列表数据与分页
  const [dataSource, setDataSource] = useState<API.RecordFileInfo[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [loading, setLoading] = useState(false);

  // 勾选与弹窗
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);
  const [selectedRows, setSelectedRows] = useState<API.RecordFileInfo[]>([]);
  const [publishOpen, setPublishOpen] = useState(false);
  const [publishDouyinOpen, setPublishDouyinOpen] = useState(false);
  const [publishStorageOpen, setPublishStorageOpen] = useState(false);
  const [publishTarget, setPublishTarget] = useState<API.RecordFileInfo[]>([]);
  const [publishResetDefault, setPublishResetDefault] = useState(false);
  const [publishUpowerDefault, setPublishUpowerDefault] = useState(false);
  const [storagePlatformDefault, setStoragePlatformDefault] = useState<string>();
  const [playTarget, setPlayTarget] = useState<API.RecordFileInfo>();

  const activeRoomId =
    activeRoomKey === ALL_ROOM_KEY ? undefined : activeRoomKey;

  const activeRoom = useMemo(
    () =>
      activeRoomId == null
        ? undefined
        : roomSummary.find((room) => room.live_room_id === activeRoomId),
    [activeRoomId, roomSummary],
  );

  const totalFileCount = useMemo(
    () => roomSummary.reduce((sum, room) => sum + (room.file_count || 0), 0),
    [roomSummary],
  );

  const filteredRooms = useMemo(() => {
    const valid = roomSummary.filter((r) => typeof r.live_room_id === 'number');
    const kw = roomSearch.trim().toLowerCase();
    if (!kw) return valid;
    return valid.filter((r) =>
      roomSummaryName(r).toLowerCase().includes(kw),
    );
  }, [roomSummary, roomSearch]);

  const hasRecordingSelection = selectedRows.some(
    (row) => !isRecordCompleted(row),
  );
  const clipEligible =
    selectedRows.length > 0 &&
    !hasRecordingSelection &&
    selectedRows.every((row) => row.id != null && row.exists);

  const playUrl = playTarget ? getRecordFileStreamUrl(playTarget) : undefined;

  const publishDefaultRoomId = useMemo(() => {
    if (activeRoomId != null) return activeRoomId;
    const roomIds = Array.from(
      new Set(
        publishTarget
          .map((row) => row.live_room_id)
          .filter((id): id is number => typeof id === 'number'),
      ),
    );
    return roomIds.length === 1 ? roomIds[0] : undefined;
  }, [activeRoomId, publishTarget]);

  const fetchRoomSummary = useCallback(async (onlyExists: boolean) => {
    setRoomsLoading(true);
    try {
      const list = await listRecordFileRoomSummary({
        exists_only: onlyExists,
      });
      setRoomSummary(Array.isArray(list) ? list : []);
    } catch {
      setRoomSummary([]);
    } finally {
      setRoomsLoading(false);
    }
  }, []);

  const fetchList = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listRecordFile({
        page,
        page_size: pageSize,
        live_room_id: activeRoomId,
        platform,
        keyword: appliedKeyword || undefined,
        date: dateStr,
        exists_only: existsOnly,
      });
      setDataSource(res?.list || []);
      setTotal(res?.total || 0);
    } catch {
      setDataSource([]);
      setTotal(0);
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, activeRoomId, platform, appliedKeyword, dateStr, existsOnly]);

  useEffect(() => {
    fetchRoomSummary(existsOnly);
  }, [fetchRoomSummary, existsOnly]);

  useEffect(() => {
    fetchList();
  }, [fetchList]);

  const clearSelection = () => {
    setSelectedRowKeys([]);
    setSelectedRows([]);
  };

  const switchRoom = (roomKey: RoomFilterKey) => {
    setActiveRoomKey(roomKey);
    setPage(1);
    clearSelection();
    const next = new URLSearchParams(searchParams);
    if (roomKey === ALL_ROOM_KEY) {
      next.delete('roomId');
    } else {
      next.set('roomId', String(roomKey));
    }
    setSearchParams(next, { replace: true });
  };

  const reloadAll = () => {
    fetchRoomSummary(existsOnly);
    fetchList();
  };

  const resetFilters = () => {
    setKeyword('');
    setAppliedKeyword('');
    setPlatform(undefined);
    setDateStr(undefined);
    setPage(1);
  };

  const openPublish = async (
    rows: API.RecordFileInfo[],
    resetTimestamps = false,
  ) => {
    if (!rows.length) return;
    setPublishTarget(rows);
    setPublishResetDefault(resetTimestamps);
    const roomIds = Array.from(
      new Set(
        rows
          .map((row) => row.live_room_id)
          .filter((id): id is number => typeof id === 'number'),
      ),
    );
    const defaultRoomId =
      activeRoomId != null
        ? activeRoomId
        : roomIds.length === 1
          ? roomIds[0]
          : undefined;
    try {
      const list = await listLiveRoom({ skipErrorHandler: true });
      const room = (list || []).find((item) => item.id === defaultRoomId);
      setPublishUpowerDefault(
        room?.bili_upower_enabled === 1 || !!room?.bili_upower_level_id,
      );
    } catch {
      setPublishUpowerDefault(false);
    }
    setPublishOpen(true);
  };

  const openPublishDouyin = (rows: API.RecordFileInfo[]) => {
    if (!rows.length) return;
    setPublishTarget(rows);
    setPublishDouyinOpen(true);
  };

  const openPublishStorage = async (rows: API.RecordFileInfo[]) => {
    if (!rows.length) return;
    setPublishTarget(rows);
    let inferred: string | undefined;
    try {
      const list = await listLiveRoom({ skipErrorHandler: true });
      const roomIds = new Set(
        rows
          .map((row) => row.live_room_id)
          .filter((id): id is number => typeof id === 'number'),
      );
      const platforms = Array.from(
        new Set(
          (list || [])
            .filter(
              (room) =>
                room.id != null &&
                roomIds.has(room.id) &&
                room.upload_storage_platform,
            )
            .map((room) => room.upload_storage_platform as string),
        ),
      );
      inferred = platforms.length === 1 ? platforms[0] : undefined;
    } catch {
      inferred = undefined;
    }
    setStoragePlatformDefault(inferred);
    setPublishStorageOpen(true);
  };

  const openPlayer = (row: API.RecordFileInfo) => {
    if (row.id == null || !row.exists || !isRecordCompleted(row)) return;
    setPlayTarget(row);
  };

  const triggerDetectDanceClip = (rows: API.RecordFileInfo[]) => {
    const target = rows.filter(
      (row) => row.id != null && row.exists && isRecordCompleted(row),
    );
    if (!target.length) {
      message.warning('仅支持对已完成的本地数据库录像发起切片探测');
      return;
    }
    Modal.confirm({
      title: `探测三分屏舞蹈片段（${target.length} 个文件）`,
      content:
        '将检测所选录像中的三分屏舞蹈画面并自动切片，任务在后台异步执行，产出的切片会自动出现在本列表中。',
      okText: '开始探测',
      cancelText: '取消',
      onOk: async () => {
        try {
          const res = await detectDanceClip({
            file_ids: target.map((row) => row.id as number),
          });
          clearSelection();
          notification.success({
            message: '切片探测任务已入队',
            description: `任务 ID：${res.task_id}，共 ${res.file_count} 个文件。`,
            btn: (
              <Button
                type="primary"
                size="small"
                onClick={() => {
                  notification.destroy();
                  history.push('/tasks/clips');
                }}
              >
                查看进度
              </Button>
            ),
          });
        } catch {
          // 统一错误层已弹 toast
        }
      },
    });
  };

  const notifyTaskCreated = (title: string, description: string) => {
    notification.success({
      message: title,
      description,
      btn: (
        <Button
          type="primary"
          size="small"
          onClick={() => {
            notification.destroy();
            history.push('/tasks/submissions');
          }}
        >
          查看投稿任务
        </Button>
      ),
    });
  };

  const handlePublish = async (values: any) => {
    const { bili_upload_template_ids, live_room_id, room_data } = values;
    const resetTimestamps = boolFromFormValue(values.reset_timestamps, false);
    const upowerEnabled = boolFromFormValue(values.bili_upower_enabled, false);
    const target = publishTarget;
    if (target.some((row) => !isRecordCompleted(row))) {
      message.warning('录制中的文件不能发布');
      return false;
    }
    const allHaveId = target.length > 0 && target.every((r) => r.id != null);
    const roomData = room_data
      ? Object.fromEntries(
          Object.entries(room_data).filter(([, v]) => v != null && v !== ''),
        )
      : undefined;
    try {
      const res = await publishRecordFileToBili({
        bili_upload_template_ids,
        live_room_id,
        reset_timestamps: resetTimestamps,
        bili_upower_enabled: upowerEnabled,
        ...(allHaveId
          ? { file_ids: target.map((r) => r.id as number) }
          : { videos: target.map((r) => r.video) }),
        ...(roomData && Object.keys(roomData).length
          ? { room_data: roomData }
          : {}),
      });
      const taskCount = res.tasks?.length ?? 0;
      const errCount = res.errors?.length ?? 0;
      const resetHint = resetTimestamps ? '（将先重置时间戳）' : '';
      if (errCount > 0) {
        message.warning(
          `已创建 ${taskCount} 个任务${resetHint}，${errCount} 个模板失败：${res.errors
            .map((e) => `模板 ${e.bili_upload_template_id}(${e.error})`)
            .join('；')}`,
        );
      } else {
        notifyTaskCreated(
          'B 站投稿任务已创建',
          `共创建 ${taskCount} 个任务${resetHint}（${bili_upload_template_ids.length} 个模板 × ${target.length} 个文件）`,
        );
      }
      clearSelection();
      fetchList();
      return true;
    } catch {
      return false;
    }
  };

  const handlePublishDouyin = async (values: any) => {
    const { douyin_upload_template_ids, live_room_id, room_data } = values;
    const target = publishTarget;
    if (target.some((row) => !isRecordCompleted(row))) {
      message.warning('录制中的文件不能发布');
      return false;
    }
    const allHaveId = target.length > 0 && target.every((r) => r.id != null);
    const roomData = room_data
      ? Object.fromEntries(
          Object.entries(room_data).filter(([, v]) => v != null && v !== ''),
        )
      : undefined;
    try {
      const res = await publishRecordFileToDouyin({
        douyin_upload_template_ids,
        live_room_id,
        ...(allHaveId
          ? { file_ids: target.map((r) => r.id as number) }
          : { videos: target.map((r) => r.video) }),
        ...(roomData && Object.keys(roomData).length
          ? { room_data: roomData }
          : {}),
      });
      const taskCount = res.tasks?.length ?? 0;
      const errCount = res.errors?.length ?? 0;
      if (errCount > 0) {
        message.warning(
          `已创建 ${taskCount} 个抖音投稿任务，${errCount} 个模板失败：${res.errors
            .map((e) => `模板 ${e.douyin_upload_template_id}(${e.error})`)
            .join('；')}`,
        );
      } else {
        notifyTaskCreated(
          '抖音投稿任务已创建',
          `共创建 ${taskCount} 个任务（${douyin_upload_template_ids.length} 个模板 × ${target.length} 个文件）`,
        );
      }
      clearSelection();
      fetchList();
      return true;
    } catch {
      return false;
    }
  };

  const handlePublishStorage = async (values: any) => {
    const { upload_storage_platform, live_room_id } = values;
    const target = publishTarget;
    if (target.some((row) => !isRecordCompleted(row))) {
      message.warning('录制中的文件不能上传网盘');
      return false;
    }
    const allHaveId = target.length > 0 && target.every((r) => r.id != null);
    try {
      const res = await publishRecordFileToStorage({
        upload_storage_platform,
        live_room_id,
        ...(allHaveId
          ? { file_ids: target.map((r) => r.id as number) }
          : { videos: target.map((r) => r.video) }),
      });
      const taskCount = res.tasks?.length ?? 0;
      const platformName =
        STORAGE_LABELS[upload_storage_platform] || upload_storage_platform;
      notifyTaskCreated(
        '网盘上传任务已创建',
        `共创建 ${taskCount} 个任务（${platformName} × ${target.length} 个文件）`,
      );
      clearSelection();
      fetchList();
      return true;
    } catch {
      return false;
    }
  };

  const rowDispatchMenu = (r: API.RecordFileInfo): MenuProps['items'] => [
    {
      key: 'bili',
      icon: <CloudUploadOutlined />,
      label: '发布到 B 站',
      onClick: () => openPublish([r]),
    },
    {
      key: 'biliReset',
      icon: <RedoOutlined />,
      label: '重置时间戳后投 B 站',
      onClick: () => openPublish([r], true),
    },
    {
      key: 'douyin',
      icon: <CloudUploadOutlined />,
      label: '发布到抖音',
      onClick: () => openPublishDouyin([r]),
    },
    {
      key: 'storage',
      icon: <CloudServerOutlined />,
      label: '存到网盘',
      onClick: () => openPublishStorage([r]),
    },
    { type: 'divider' },
    {
      key: 'clip',
      icon: <ScissorOutlined />,
      label: '探测舞蹈切片',
      onClick: () => triggerDetectDanceClip([r]),
    },
  ];

  return (
    <div className="lb-page">
      <PageHeader
        title="录像与切片"
        subtitle={
          activeRoom
            ? `当前筛选：${roomSummaryName(activeRoom)} · 共 ${total} 个文件`
            : `全部直播间本地媒体库 · 共 ${total} 个文件`
        }
        extra={
          <Space size={12} wrap>
            <label className={styles.existsToggle}>
              <span>仅磁盘存在</span>
              <Switch
                size="small"
                checked={existsOnly}
                onChange={(checked) => {
                  setExistsOnly(checked);
                  setPage(1);
                }}
              />
            </label>
            <Button icon={<ReloadOutlined />} loading={loading} onClick={reloadAll}>
              刷新
            </Button>
          </Space>
        }
      />

      <div className={styles.pageShell}>
        {/* 左侧直播间筛选栏（中性数字胶囊，消除红色错误角标误导） */}
        <aside className={styles.roomPanel} aria-label="按直播间筛选">
          <div className={styles.roomPanelHeader}>
            <span>直播间</span>
            {roomsLoading ? <Spin size="small" /> : null}
          </div>
          {roomSummary.length > 5 ? (
            <Input
              size="small"
              allowClear
              prefix={<SearchOutlined className="lb-muted" />}
              placeholder="筛选直播间"
              value={roomSearch}
              onChange={(e) => setRoomSearch(e.target.value)}
              className={styles.roomSearch}
            />
          ) : null}
          <div className={styles.roomList}>
            <button
              type="button"
              className={`${styles.roomItem} ${
                activeRoomKey === ALL_ROOM_KEY ? styles.roomItemActive : ''
              }`}
              onClick={() => switchRoom(ALL_ROOM_KEY)}
            >
              <div className={styles.roomItemTop}>
                <span className={styles.roomItemName}>全部录像</span>
                <span className={`${styles.countPill} lb-num`}>
                  {totalFileCount}
                </span>
              </div>
              <div className={styles.roomItemMeta}>
                <span>{roomSummary.length} 个直播间</span>
              </div>
            </button>

            {filteredRooms.length ? (
              filteredRooms.map((room) => {
                const roomId = room.live_room_id as number;
                const active = activeRoomKey === roomId;
                const plat = getPlatformMeta(room.room_platform);
                return (
                  <button
                    key={roomId}
                    type="button"
                    className={`${styles.roomItem} ${
                      active ? styles.roomItemActive : ''
                    }`}
                    onClick={() => switchRoom(roomId)}
                  >
                    <div className={styles.roomItemTop}>
                      <span
                        className={styles.roomItemName}
                        title={roomSummaryName(room)}
                      >
                        {room.live_state === 1 ? (
                          <span className={styles.liveTinyDot} title="直播中" />
                        ) : null}
                        {roomSummaryName(room)}
                      </span>
                      <span className={`${styles.countPill} lb-num`}>
                        {room.file_count || 0}
                      </span>
                    </div>
                    <div className={styles.roomItemMeta}>
                      <span>{plat.label}</span>
                      <span className="lb-num">
                        {formatRelative(room.last_begin_time) || '-'}
                      </span>
                    </div>
                  </button>
                );
              })
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无匹配直播间"
              />
            )}
          </div>
        </aside>

        {/* 右侧主体：单行筛选条 + 勾选上下文批量操作坞 + 自适应宽表 */}
        <div className={styles.tablePanel}>
          <div className={styles.filterBar}>
            <Input
              allowClear
              prefix={<SearchOutlined className="lb-muted" />}
              placeholder="搜索文件名 / 房间名，回车查询"
              value={keyword}
              onChange={(e) => {
                setKeyword(e.target.value);
                if (!e.target.value) {
                  setAppliedKeyword('');
                  setPage(1);
                }
              }}
              onPressEnter={() => {
                setAppliedKeyword(keyword.trim());
                setPage(1);
              }}
              className={styles.keywordInput}
            />
            <Select
              allowClear
              placeholder="全部平台"
              value={platform}
              onChange={(v) => {
                setPlatform(v);
                setPage(1);
              }}
              options={PLATFORM_OPTIONS}
              className={styles.selectSmall}
            />
            <DatePicker
              placeholder="录制日期"
              onChange={(_, str) => {
                setDateStr(typeof str === 'string' && str ? str : undefined);
                setPage(1);
              }}
              className={styles.dateInput}
            />
            <Button
              type="primary"
              ghost
              onClick={() => {
                setAppliedKeyword(keyword.trim());
                setPage(1);
              }}
            >
              查询
            </Button>
            {appliedKeyword || platform || dateStr ? (
              <Button type="link" size="small" onClick={resetFilters}>
                清空筛选
              </Button>
            ) : null}
          </div>

          {/* 上下文批量操作坞：仅勾选时出现，清晰反馈已选数量与禁用原因 */}
          {selectedRows.length > 0 ? (
            <div className={styles.batchBar}>
              <div className={styles.batchSummary}>
                <span className="lb-num">
                  已选 <strong>{selectedRows.length}</strong> 个文件
                </span>
                {hasRecordingSelection ? (
                  <Tag color="warning">含录制中文件，暂不可发布或切片</Tag>
                ) : null}
                <Button type="link" size="small" onClick={clearSelection}>
                  取消选择
                </Button>
              </div>
              <Space size={8} wrap>
                <Button
                  size="small"
                  type="primary"
                  icon={<CloudUploadOutlined />}
                  disabled={hasRecordingSelection}
                  onClick={() => openPublish(selectedRows)}
                >
                  发 B 站
                </Button>
                <Button
                  size="small"
                  icon={<RedoOutlined />}
                  disabled={hasRecordingSelection}
                  onClick={() => openPublish(selectedRows, true)}
                >
                  重置后投 B 站
                </Button>
                <Button
                  size="small"
                  icon={<CloudUploadOutlined />}
                  disabled={hasRecordingSelection}
                  onClick={() => openPublishDouyin(selectedRows)}
                >
                  发抖音
                </Button>
                <Button
                  size="small"
                  icon={<CloudServerOutlined />}
                  disabled={hasRecordingSelection}
                  onClick={() => openPublishStorage(selectedRows)}
                >
                  存网盘
                </Button>
                <Button
                  size="small"
                  icon={<ScissorOutlined />}
                  disabled={!clipEligible}
                  onClick={() => triggerDetectDanceClip(selectedRows)}
                >
                  探测切片
                </Button>
              </Space>
            </div>
          ) : null}

          <div className="lb-panel">
            <Table<API.RecordFileInfo>
              rowKey="video"
              loading={loading}
              dataSource={dataSource}
              size="middle"
              tableLayout="fixed"
              scroll={{ x: 820 }}
              rowSelection={{
                selectedRowKeys,
                onChange: (keys, rows) => {
                  setSelectedRowKeys(keys);
                  setSelectedRows(rows);
                },
              }}
              pagination={{
                current: page,
                pageSize,
                total,
                showSizeChanger: true,
                pageSizeOptions: ['20', '50', '100', '200'],
                showTotal: (t) => `共 ${t} 个文件`,
                onChange: (nextPage, nextSize) => {
                  setPage(nextPage);
                  setPageSize(nextSize);
                },
              }}
              columns={[
                {
                  title: '文件与来源',
                  dataIndex: 'filename',
                  ellipsis: true,
                  width: 270,
                  render: (_, r) => {
                    const plat = getPlatformMeta(r.room_platform);
                    return (
                      <div className={styles.fileCell}>
                        <Tooltip title={r.video}>
                          <div className={styles.fileName}>
                            {r.filename || r.video}
                          </div>
                        </Tooltip>
                        <div className={styles.fileSub}>
                          <span>{r.room_name || '未知房间'}</span>
                          <Tag color={plat.color} className={styles.miniTag}>
                            {plat.label}
                          </Tag>
                          {isClipRecord(r) ? (
                            <Tag color="purple" className={styles.miniTag}>
                              舞蹈切片
                            </Tag>
                          ) : null}
                          {r.source === 'disk' ? (
                            <Tag className={styles.miniTag}>仅磁盘</Tag>
                          ) : null}
                        </div>
                      </div>
                    );
                  },
                },
                {
                  title: '状态',
                  dataIndex: 'status',
                  width: 78,
                  render: (_, r) =>
                    r.status === RECORD_STATUS_RECORDING ? (
                      <Tag color="cyan">录制中</Tag>
                    ) : (
                      <Tag color="success">已完成</Tag>
                    ),
                },
                {
                  title: '时长 / 大小',
                  width: 102,
                  render: (_, r) => (
                    <div className={`${styles.metaStack} lb-num`}>
                      <span>{humanDuration(r.duration_seconds)}</span>
                      <span className="lb-muted">{humanSize(r.size)}</span>
                    </div>
                  ),
                },
                {
                  title: '修改时间',
                  dataIndex: 'mtime',
                  width: 90,
                  render: (_, r) =>
                    r.mtime ? (
                      <Tooltip title={new Date(r.mtime * 1000).toLocaleString()}>
                        <span className="lb-muted lb-num">
                          {formatRelativeMs(r.mtime * 1000)}
                        </span>
                      </Tooltip>
                    ) : (
                      <span className="lb-muted">-</span>
                    ),
                },
                {
                  title: '发布状态',
                  dataIndex: 'upload_info',
                  width: 84,
                  render: (_, r) => renderPublishStatus(r.upload_info),
                },
                {
                  title: '操作',
                  key: 'actions',
                  width: 146,
                  render: (_, r) => {
                    const canOperate =
                      r.id != null && r.exists && isRecordCompleted(r);
                    if (!canOperate) {
                      return (
                        <Tooltip
                          title={
                            !isRecordCompleted(r)
                              ? '文件正在录制中，录制完成后可播放与投稿'
                              : !r.exists
                                ? '本地磁盘文件已不存在'
                                : '未入库磁盘文件，请通过多选批量投稿'
                          }
                        >
                          <span className="lb-muted" style={{ whiteSpace: 'nowrap' }}>
                            暂不可操作
                          </span>
                        </Tooltip>
                      );
                    }
                    return (
                      <Space size={10} style={{ whiteSpace: 'nowrap' }}>
                        <a onClick={() => openPlayer(r)}>播放</a>
                        <a href={getRecordFileDownloadUrl(r)}>下载</a>
                        <Dropdown
                          menu={{ items: rowDispatchMenu(r) }}
                          trigger={['click']}
                        >
                          <a onClick={(e) => e.preventDefault()}>
                            分发 <DownOutlined style={{ fontSize: 10 }} />
                          </a>
                        </Dropdown>
                      </Space>
                    );
                  },
                },
              ]}
            />
          </div>
        </div>
      </div>

      {/* 在线播放弹窗 */}
      <Modal
        title={playTarget?.filename || '在线播放'}
        width={900}
        open={!!playTarget}
        footer={null}
        destroyOnClose
        onCancel={() => setPlayTarget(undefined)}
      >
        {playUrl ? (
          isFlvRecord(playTarget) ? (
            <FlvPlayer url={playUrl} />
          ) : (
            <video
              className={styles.player}
              src={playUrl}
              controls
              playsInline
              preload="metadata"
            />
          )
        ) : null}
        <div className={`${styles.playerMeta} lb-mono`}>
          {playTarget?.video || ''}
        </div>
      </Modal>

      {/* 发布到 B 站弹窗（高级覆盖项默认折叠，降低认知噪音） */}
      <ModalForm
        title={`${
          publishResetDefault ? '重置时间戳并发布到 B 站' : '发布到 B 站'
        }（${publishTarget.length} 个文件）`}
        width={560}
        key={`bili-publish-${publishDefaultRoomId || 'none'}-${publishResetDefault}-${publishUpowerDefault}`}
        open={publishOpen}
        onOpenChange={setPublishOpen}
        modalProps={{ destroyOnClose: true }}
        onFinish={handlePublish}
        initialValues={{
          live_room_id: publishDefaultRoomId,
          reset_timestamps: publishResetDefault,
          bili_upower_enabled: publishUpowerDefault,
        }}
      >
        <Alert
          type={publishResetDefault ? 'warning' : 'info'}
          showIcon
          style={{ marginBottom: 16 }}
          message={
            publishResetDefault
              ? '将先使用 ffmpeg 重置音频时间戳（视频直拷）再上传，适用于补投因时间戳跳变被退回的录像。'
              : '投稿为后台异步任务，提交后可在「任务中心 → 投稿与上传」追踪上传与过审状态。'
          }
        />
        <ProFormSelect
          name="bili_upload_template_ids"
          label="B 站投稿模板"
          rules={[{ required: true, message: '请至少选择一个投稿模板' }]}
          request={async () => {
            const list = await listBiliUploadTemplate();
            return (list || []).map((t) => ({
              label: t.template_name,
              value: t.id,
            }));
          }}
          placeholder="可多选，每个模板绑定一个 B 站账号"
          fieldProps={{ mode: 'multiple' }}
        />
        <ProFormSelect
          name="live_room_id"
          label="关联直播间"
          allowClear
          request={async () => {
            const list = await listLiveRoom();
            return (list || []).map((r) => ({
              label: r.room_name || `#${r.id}`,
              value: r.id,
            }));
          }}
          placeholder="可选，用于回填封面、分区与标题变量"
        />
        <Space size={24} wrap style={{ marginBottom: 8 }}>
          <ProFormSwitch
            name="reset_timestamps"
            label="重置时间戳后再投稿"
          />
          <ProFormSwitch
            name="bili_upower_enabled"
            label="发为充电专属视频"
          />
        </Space>
        <Collapse
          ghost
          className={styles.overrideCollapse}
          items={[
            {
              key: 'override',
              label: '高级选项：临时覆盖房间上下文变量（可选）',
              children: (
                <>
                  <ProFormText
                    name={['room_data', 'room_name']}
                    label="房间名"
                    placeholder="留空则使用模板/房间默认值"
                  />
                  <ProFormText
                    name={['room_data', 'room_title']}
                    label="房间标题"
                    placeholder="覆盖标题变量 {title}"
                  />
                  <ProFormText
                    name={['room_data', 'room_owner']}
                    label="主播昵称"
                    placeholder="覆盖主播变量 {streamer}"
                  />
                  <ProFormSelect
                    name={['room_data', 'room_platform']}
                    label="来源平台"
                    options={PLATFORM_OPTIONS}
                    placeholder="覆盖来源平台"
                    allowClear
                  />
                </>
              ),
            },
          ]}
        />
      </ModalForm>

      {/* 发布到抖音弹窗 */}
      <ModalForm
        title={`发布到抖音（${publishTarget.length} 个文件）`}
        width={560}
        open={publishDouyinOpen}
        onOpenChange={setPublishDouyinOpen}
        modalProps={{ destroyOnClose: true }}
        onFinish={handlePublishDouyin}
        initialValues={{ live_room_id: publishDefaultRoomId }}
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message="抖音单视频限 ≤4GB 且 ≤15 分钟；切片按模板自动裁 9:16 竖屏。查重严格，请勿同切片多号重复发布。"
        />
        <ProFormSelect
          name="douyin_upload_template_ids"
          label="抖音投稿模板"
          rules={[{ required: true, message: '请至少选择一个抖音投稿模板' }]}
          request={async () => {
            const list = await listDouyinUploadTemplate();
            return (list || []).map((t) => ({
              label: t.template_name,
              value: t.id,
            }));
          }}
          placeholder="选择抖音投稿模板"
          fieldProps={{ mode: 'multiple' }}
        />
        <ProFormSelect
          name="live_room_id"
          label="关联直播间"
          allowClear
          request={async () => {
            const list = await listLiveRoom();
            return (list || []).map((r) => ({
              label: r.room_name || `#${r.id}`,
              value: r.id,
            }));
          }}
          placeholder="可选，用于回填标题变量"
        />
        <Collapse
          ghost
          className={styles.overrideCollapse}
          items={[
            {
              key: 'override',
              label: '高级选项：临时覆盖标题上下文（可选）',
              children: (
                <>
                  <ProFormText
                    name={['room_data', 'room_name']}
                    label="房间名"
                    placeholder="覆盖房间名"
                  />
                  <ProFormText
                    name={['room_data', 'room_title']}
                    label="房间标题"
                    placeholder="覆盖房间标题"
                  />
                  <ProFormText
                    name={['room_data', 'room_owner']}
                    label="主播昵称"
                    placeholder="覆盖主播名"
                  />
                </>
              ),
            },
          ]}
        />
      </ModalForm>

      {/* 存到网盘弹窗 */}
      <ModalForm
        key={`storage-${storagePlatformDefault || 'none'}-${publishDefaultRoomId || 'none'}`}
        title={`存到网盘（${publishTarget.length} 个文件）`}
        width={500}
        open={publishStorageOpen}
        onOpenChange={setPublishStorageOpen}
        modalProps={{ destroyOnClose: true }}
        onFinish={handlePublishStorage}
        initialValues={{
          live_room_id: publishDefaultRoomId,
          upload_storage_platform: storagePlatformDefault,
        }}
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message="上传为后台异步任务，提交后可在「任务中心 → 投稿与上传」查看进度。默认回填直播间已绑定的网盘。"
        />
        <ProFormSelect
          name="upload_storage_platform"
          label="目标网盘"
          rules={[{ required: true, message: '请选择目标网盘' }]}
          options={STORAGE_PLATFORM_OPTIONS}
          placeholder="选择夸克 / 阿里云盘 / 百度网盘"
        />
        <ProFormSelect
          name="live_room_id"
          label="关联直播间"
          allowClear
          request={async () => {
            const list = await listLiveRoom();
            return (list || []).map((r) => ({
              label: r.room_name || `#${r.id}`,
              value: r.id,
            }));
          }}
          placeholder="可选，用于归档到对应主播子目录"
        />
      </ModalForm>
    </div>
  );
};

export default RecordFileList;
