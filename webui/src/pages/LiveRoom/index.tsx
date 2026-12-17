import PageHeader from '@/components/PageHeader';
import { REQUEST_HOST } from '@/constants';
import services from '@/services/luboman';
import {
  formatRelative,
  getPlatformMeta,
  PLATFORM_OPTIONS,
  proxyImg,
  STORAGE_LABELS,
} from '@/utils/format';
import {
  AppstoreOutlined,
  DeleteOutlined,
  EditOutlined,
  ExportOutlined,
  FolderOpenOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  TableOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  DrawerForm,
  ProFormDateTimePicker,
  ProFormDependency,
  ProFormRadio,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
} from '@ant-design/pro-components';
import { history, useSearchParams } from '@umijs/max';
import {
  Avatar,
  Button,
  Collapse,
  Descriptions,
  Empty,
  Form,
  Input,
  Popconfirm,
  Segmented,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tag,
  Tooltip,
  Upload,
  message,
} from 'antd';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import defaultRoomImg from '../../assets/default.jpg';
import styles from './index.less';

const {
  listLiveRoom,
  addLiveRoom,
  updateLiveRoom,
  deleteLiveRoom,
  probeLiveRoom,
} = services.LiveRoom;
const { listBiliUploadTemplate } = services.BiliUploadTemplate;
const { listDouyinUploadTemplate } = services.DouyinUploadTemplate;
const { uploadCover } = services.Upload;

const VIEW_KEY = 'luboman_liveRoomView';
type ViewMode = 'table' | 'card';
type StatusFilter = 'all' | 'live' | 'active' | 'inactive';

const STORAGE_PLATFORM_OPTIONS = [
  { label: '不上传', value: '' },
  { label: '百度网盘', value: 'bdpan' },
  { label: '阿里云盘', value: 'alipan' },
  { label: '夸克网盘', value: 'quark' },
];

const VIDEO_FORMAT_OPTIONS = [
  { label: 'flv（推荐）', value: 'flv' },
  { label: 'ts', value: 'ts' },
  { label: 'fmp4', value: 'fmp4' },
];

const COVER_MODE_OPTIONS = [
  { label: '跟随模板', value: '' },
  { label: '自定义上传', value: 'custom' },
  { label: '最近直播封面', value: 'latest_live' },
  { label: '不设置', value: 'none' },
];

/** 直播间链接「自动探测」按钮 */
const ProbeButton: React.FC = () => {
  const form = Form.useFormInstance();
  const [probing, setProbing] = useState(false);

  const handleProbe = async () => {
    const url = (form.getFieldValue('room_url') || '').trim();
    if (!url) {
      message.warning('请先输入直播间链接');
      return;
    }
    setProbing(true);
    try {
      const info = await probeLiveRoom(url);
      if (info.room_name) {
        form.setFieldsValue({ room_name: info.room_name });
      }
      const platform = getPlatformMeta(info.room_platform).label;
      if (info.live_state === 1) {
        message.success(
          `探测成功：${platform}${info.room_title ? `｜${info.room_title}` : ''}`,
        );
      } else if (info.room_name) {
        message.info(`已识别 ${platform}，主播未开播，已自动回填房间名`);
      } else {
        message.warning(
          `已识别平台：${platform}；主播未开播，请手动填写房间名`,
        );
      }
    } catch {
      // 统一错误层已弹 toast
    } finally {
      setProbing(false);
    }
  };

  return (
    <Button
      type="link"
      size="small"
      icon={<SearchOutlined />}
      loading={probing}
      onClick={handleProbe}
      style={{ paddingInline: 4 }}
    >
      探测
    </Button>
  );
};

/** 自定义封面上传组件 */
const CoverUploadField: React.FC = () => {
  const form = Form.useFormInstance();
  const coverPath = Form.useWatch('custom_cover_path', form);
  const [uploading, setUploading] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string>();

  const shownUrl =
    previewUrl ||
    (coverPath
      ? `${REQUEST_HOST}/public/cover/custom/${coverPath.split('/').pop()}`
      : '');

  return (
    <Form.Item label="自定义封面图" required>
      <Space direction="vertical" size={8}>
        <Space size={8}>
          <Upload
            accept=".jpg,.jpeg,.png,.webp"
            showUploadList={false}
            customRequest={async ({ file, onSuccess, onError }) => {
              setUploading(true);
              try {
                const res = await uploadCover(file as File);
                form.setFieldsValue({ custom_cover_path: res.path });
                setPreviewUrl(`${REQUEST_HOST}${res.url}`);
                onSuccess?.(res);
                message.success('封面已上传');
              } catch (e) {
                onError?.(e as Error);
              } finally {
                setUploading(false);
              }
            }}
          >
            <Button loading={uploading} icon={<UploadOutlined />}>
              {coverPath ? '重新上传' : '上传封面'}
            </Button>
          </Upload>
          {coverPath ? (
            <Button
              size="small"
              type="link"
              onClick={() => {
                form.setFieldsValue({ custom_cover_path: null });
                setPreviewUrl(undefined);
              }}
            >
              移除
            </Button>
          ) : null}
        </Space>
        {shownUrl ? (
          <img
            src={shownUrl}
            alt="自定义封面预览"
            style={{ width: 220, borderRadius: 8, display: 'block' }}
          />
        ) : (
          <span className="lb-muted" style={{ fontSize: 12 }}>
            未上传时将回退使用投稿模板封面
          </span>
        )}
      </Space>
    </Form.Item>
  );
};

const LiveCoverPreview: React.FC = () => {
  const form = Form.useFormInstance();
  const coverUrl = form.getFieldValue('room_cover_url');
  return (
    <Form.Item label="当前缓存封面">
      {coverUrl ? (
        <img
          src={proxyImg(coverUrl)}
          alt="最近直播封面"
          style={{ width: 220, borderRadius: 8, display: 'block' }}
        />
      ) : (
        <span className="lb-muted" style={{ fontSize: 12 }}>
          开播后自动缓存最新封面；获取失败时回退使用投稿模板封面
        </span>
      )}
    </Form.Item>
  );
};

/**
 * 分区清晰的直播间配置表单：
 * 1. 基础信息与探测  2. 录制与自动切片  3. 多平台分发与封面  4. 高级时段（渐进式披露）
 */
const RoomFormFields: React.FC = () => (
  <div className={styles.drawerFormBody}>
    <section className={styles.formSection}>
      <h3 className={styles.formSectionTitle}>基础信息</h3>
      <ProFormText
        name="room_url"
        label="直播间链接"
        placeholder="粘贴斗鱼 / 抖音 / 虎牙 / B站 / SOOP 等直播间地址"
        rules={[{ required: true, message: '请输入直播间链接' }]}
        fieldProps={{ suffix: <ProbeButton /> }}
      />
      <div className={styles.twoCol}>
        <ProFormText
          name="room_name"
          label="直播间名称"
          placeholder="探测可自动回填"
        />
        <ProFormSwitch name="active_state" label="启用自动监控与录制" />
      </div>
    </section>

    <section className={styles.formSection}>
      <h3 className={styles.formSectionTitle}>录制与自动切片</h3>
      <div className={styles.twoCol}>
        <ProFormSelect
          name="stream_video_format"
          label="流封装格式"
          options={VIDEO_FORMAT_OPTIONS}
          placeholder="默认 flv"
        />
        <ProFormSelect
          name="upload_storage_platform"
          label="网盘备份"
          options={STORAGE_PLATFORM_OPTIONS}
          placeholder="可选"
        />
      </div>
      <ProFormText
        name="custom_filename"
        label="自定义文件名模板"
        placeholder="{room_name}.%Y_%m_%d_%H_%M_%S.{title}"
        extra="留空使用全局规则；支持 {room_name} {title} 与 strftime 变量"
      />
      <div className={styles.switchStack}>
        <ProFormSwitch
          name="auto_dance_clip"
          label="自动探测舞蹈切片"
          extra="录制分段结束后自动识别三分屏舞蹈画面并切片，跨分段舞蹈自动拼接"
        />
        <ProFormDependency name={['auto_dance_clip']}>
          {({ auto_dance_clip }) => (
            <ProFormSwitch
              name="bili_upload_clips_only"
              label="仅自动投稿切片（不投整场录像）"
              disabled={!auto_dance_clip}
              extra={
                auto_dance_clip
                  ? '开启后下播不再自动上传整场录像到 B 站和网盘；手动投稿不受影响'
                  : '需先开启「自动探测舞蹈切片」'
              }
            />
          )}
        </ProFormDependency>
      </div>
    </section>

    <section className={styles.formSection}>
      <h3 className={styles.formSectionTitle}>多平台投稿分发</h3>
      <ProFormSelect
        name="bili_upload_template_ids"
        label="B 站投稿模板"
        request={async () => {
          const list = await listBiliUploadTemplate();
          return (list || []).map((t) => ({
            label: t.template_name,
            value: t.id,
          }));
        }}
        placeholder="可多选，一份录播可自动投往多个 B 站账号"
        fieldProps={{ mode: 'multiple' }}
        allowClear
      />
      <ProFormSwitch
        name="bili_upower_enabled"
        label="B 站充电专属投稿"
        extra="档位需在「发布配置 → B 站账号」中配置；账号未设档位时仍发普通稿"
      />
      <ProFormRadio.Group
        name="cover_mode"
        label="B 站投稿封面"
        options={COVER_MODE_OPTIONS}
        extra="不设置 = 由 B 站自动截帧；跟随模板 = 使用所选模板的封面"
      />
      <ProFormDependency name={['cover_mode']}>
        {({ cover_mode }) => {
          if (cover_mode === 'custom') {
            return (
              <>
                <Form.Item name="custom_cover_path" hidden />
                <CoverUploadField />
              </>
            );
          }
          if (cover_mode === 'latest_live') {
            return <LiveCoverPreview />;
          }
          return null;
        }}
      </ProFormDependency>
      <ProFormSelect
        name="douyin_upload_template_ids"
        label="抖音投稿模板（仅作用于切片）"
        request={async () => {
          const list = await listDouyinUploadTemplate();
          return (list || []).map((t) => ({
            label: t.template_name,
            value: t.id,
          }));
        }}
        placeholder="选择抖音投稿模板"
        extra="抖音查重严格，建议一个直播间只绑定一个抖音模板"
        fieldProps={{ mode: 'multiple' }}
        allowClear
      />
    </section>

    <Collapse
      ghost
      className={styles.advancedCollapse}
      items={[
        {
          key: 'schedule',
          label: '高级选项：生效时段限制（可选）',
          children: (
            <div className={styles.twoCol}>
              <ProFormDateTimePicker name="active_begin" label="激活起始时间" />
              <ProFormDateTimePicker name="active_end" label="激活截止时间" />
            </div>
          ),
        },
      ]}
    />
  </div>
);

const LiveRoomList: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const [list, setList] = useState<API.LiveRoomInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [togglingId, setTogglingId] = useState<number>();
  const [templateMap, setTemplateMap] = useState<Record<number, string>>({});
  const [douyinTemplateMap, setDouyinTemplateMap] = useState<
    Record<number, string>
  >({});

  const [keyword, setKeyword] = useState('');
  const [platformFilter, setPlatformFilter] = useState<string>();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>(() => {
    const f = searchParams.get('filter');
    if (f === 'live' || f === 'active' || f === 'inactive') return f;
    return 'all';
  });
  const [view, setView] = useState<ViewMode>(() =>
    localStorage.getItem(VIEW_KEY) === 'card' ? 'card' : 'table',
  );
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<API.LiveRoomInfo>();

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listLiveRoom();
      setList(Array.isArray(data) ? data : []);
    } catch {
      setList([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchData();
    listBiliUploadTemplate({ skipErrorHandler: true })
      .then((res) => {
        const map: Record<number, string> = {};
        (res || []).forEach((t) => {
          if (t.id != null) map[t.id] = t.template_name;
        });
        setTemplateMap(map);
      })
      .catch(() => {});
    listDouyinUploadTemplate({ skipErrorHandler: true })
      .then((res) => {
        const map: Record<number, string> = {};
        (res || []).forEach((t) => {
          if (t.id != null) map[t.id] = t.template_name;
        });
        setDouyinTemplateMap(map);
      })
      .catch(() => {});
  }, [fetchData]);

  // 响应从总览页跳转过来的 ?create=1 或 ?editId=X
  useEffect(() => {
    if (searchParams.get('create') === '1') {
      setCreateOpen(true);
      const next = new URLSearchParams(searchParams);
      next.delete('create');
      setSearchParams(next, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  useEffect(() => {
    const editIdParam = searchParams.get('editId');
    if (editIdParam && list.length > 0) {
      const target = list.find((r) => String(r.id) === editIdParam);
      if (target) {
        setEditing(target);
        const next = new URLSearchParams(searchParams);
        next.delete('editId');
        setSearchParams(next, { replace: true });
      }
    }
  }, [searchParams, setSearchParams, list]);

  const changeView = (v: ViewMode) => {
    setView(v);
    localStorage.setItem(VIEW_KEY, v);
  };

  const handleDelete = async (id: number) => {
    await deleteLiveRoom(id);
    message.success('直播间已删除');
    fetchData();
  };

  const handleToggleActive = async (room: API.LiveRoomInfo, nextActive: boolean) => {
    if (!room.id) return;
    setTogglingId(room.id);
    try {
      await updateLiveRoom({
        id: room.id,
        active_state: nextActive ? 1 : 0,
      });
      message.success(
        nextActive
          ? `已开启「${room.room_name || room.room_url}」监控`
          : `已停用「${room.room_name || room.room_url}」监控`,
      );
      fetchData();
    } finally {
      setTogglingId(undefined);
    }
  };

  const templateLabels = (r: API.LiveRoomInfo): string[] => {
    const ids =
      r.bili_upload_template_ids && r.bili_upload_template_ids.length > 0
        ? r.bili_upload_template_ids
        : r.bili_upload_template_id != null
          ? [r.bili_upload_template_id]
          : [];
    return ids.map((id) => templateMap[id] || `B站模板 #${id}`);
  };

  const douyinTemplateLabels = (r: API.LiveRoomInfo): string[] =>
    (r.douyin_upload_template_ids || []).map(
      (id) => douyinTemplateMap[id] || `抖音模板 #${id}`,
    );

  const filteredList = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return list.filter((r) => {
      if (statusFilter === 'live' && r.live_state !== 1) return false;
      if (statusFilter === 'active' && r.active_state !== 1) return false;
      if (statusFilter === 'inactive' && r.active_state === 1) return false;
      if (
        platformFilter &&
        (r.room_platform || '').toLowerCase() !== platformFilter.toLowerCase()
      ) {
        return false;
      }
      if (kw) {
        const hay = [r.room_name, r.room_owner, r.room_title, r.room_url]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [list, keyword, platformFilter, statusFilter]);

  const liveCount = useMemo(
    () => list.filter((r) => r.live_state === 1).length,
    [list],
  );
  const recordingCount = useMemo(
    () => list.filter((r) => r.status === 'WORKING').length,
    [list],
  );

  const renderDispatchTags = (r: API.LiveRoomInfo) => {
    const items: { label: string; color: string }[] = [
      ...templateLabels(r).map((label) => ({ label, color: 'blue' })),
      ...douyinTemplateLabels(r).map((label) => ({ label, color: 'magenta' })),
    ];
    if (r.upload_storage_platform) {
      items.push({
        label:
          STORAGE_LABELS[r.upload_storage_platform] ||
          r.upload_storage_platform,
        color: 'geekblue',
      });
    }
    if (!items.length) return <span className="lb-muted">仅本地录制</span>;
    const shown = items.slice(0, 2);
    const rest = items.slice(2);
    return (
      <Space size={4} wrap>
        {shown.map((item) => (
          <Tag key={`${item.color}-${item.label}`} color={item.color}>
            {item.label}
          </Tag>
        ))}
        {rest.length > 0 ? (
          <Tooltip title={rest.map((x) => x.label).join('、')}>
            <Tag>+{rest.length}</Tag>
          </Tooltip>
        ) : null}
      </Space>
    );
  };

  return (
    <div className="lb-page">
      <PageHeader
        title="直播间监控"
        subtitle={`共 ${list.length} 个直播间 · ${liveCount} 直播中 · ${recordingCount} 录制中`}
        extra={
          <>
            <Segmented
              value={view}
              onChange={(v) => changeView(v as ViewMode)}
              options={[
                { label: '表格', value: 'table', icon: <TableOutlined /> },
                { label: '卡片', value: 'card', icon: <AppstoreOutlined /> },
              ]}
            />
            <Button icon={<ReloadOutlined />} loading={loading} onClick={fetchData}>
              刷新
            </Button>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => setCreateOpen(true)}
            >
              新建直播间
            </Button>
          </>
        }
      />

      {/* 紧凑筛选工具条 */}
      <div className={styles.filterBar}>
        <Input
          allowClear
          prefix={<SearchOutlined className="lb-muted" />}
          placeholder="搜索房间名 / 主播 / 标题 / 链接"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          className={styles.searchInput}
        />
        <Select
          allowClear
          placeholder="全部平台"
          value={platformFilter}
          onChange={setPlatformFilter}
          options={PLATFORM_OPTIONS}
          className={styles.platformSelect}
        />
        <Segmented
          value={statusFilter}
          onChange={(v) => setStatusFilter(v as StatusFilter)}
          options={[
            { label: `全部 (${list.length})`, value: 'all' },
            { label: `直播中 (${liveCount})`, value: 'live' },
            { label: '已激活', value: 'active' },
            { label: '已停用', value: 'inactive' },
          ]}
        />
      </div>

      {view === 'table' ? (
        <div className="lb-panel">
          <Table<API.LiveRoomInfo>
            rowKey="id"
            dataSource={filteredList}
            loading={loading}
            pagination={false}
            size="middle"
            scroll={{ x: 960 }}
            locale={{
              emptyText: (
                <Empty
                  description={
                    list.length ? '无匹配的直播间' : '尚未添加任何直播间'
                  }
                />
              ),
            }}
            expandable={{
              rowExpandable: (r) =>
                !!(r.custom_filename || r.active_begin || r.active_end),
              expandedRowRender: (r) => (
                <Descriptions
                  size="small"
                  column={{ xs: 1, sm: 2, md: 3 }}
                  colon={false}
                  style={{ paddingLeft: 12 }}
                >
                  <Descriptions.Item label="流封装格式">
                    <span className="lb-mono">
                      {r.stream_video_format || 'flv'}
                    </span>
                  </Descriptions.Item>
                  <Descriptions.Item label="生效时段">
                    <span className="lb-mono">
                      {r.active_begin || '不限'} ~ {r.active_end || '不限'}
                    </span>
                  </Descriptions.Item>
                  <Descriptions.Item label="自动切片">
                    {r.auto_dance_clip === 1
                      ? r.bili_upload_clips_only === 1
                        ? '开启（仅投切片）'
                        : '开启（整录+切片）'
                      : '关闭'}
                  </Descriptions.Item>
                  <Descriptions.Item label="文件名模板" span={3}>
                    <code className={styles.codeInline}>
                      {r.custom_filename || '使用全局默认规则'}
                    </code>
                  </Descriptions.Item>
                </Descriptions>
              ),
            }}
            columns={[
              {
                title: '直播间',
                dataIndex: 'room_name',
                width: 280,
                render: (_, r) => (
                  <div className={styles.roomCell}>
                    <Avatar
                      src={proxyImg(r.room_owner_avatar, 64, 64) || undefined}
                      size={36}
                      className={styles.cellAvatar}
                    >
                      {(r.room_name || '?').slice(0, 1)}
                    </Avatar>
                    <div className={styles.roomCellInfo}>
                      <div className={styles.roomNameLine}>
                        <a
                          href={r.room_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className={styles.roomCellName}
                          title={r.room_name || r.room_url}
                        >
                          {r.room_name || r.room_url}
                        </a>
                        {r.auto_dance_clip === 1 ? (
                          <Tag color="purple" className={styles.miniTag}>
                            切片
                          </Tag>
                        ) : null}
                        {r.bili_upower_enabled === 1 ? (
                          <Tag color="gold" className={styles.miniTag}>
                            充电
                          </Tag>
                        ) : null}
                      </div>
                      <div
                        className={styles.roomCellSub}
                        title={r.room_title || r.room_owner || ''}
                      >
                        {r.room_title ||
                          (r.room_owner ? `@${r.room_owner}` : '暂无标题')}
                      </div>
                    </div>
                  </div>
                ),
              },
              {
                title: '平台',
                dataIndex: 'room_platform',
                width: 86,
                render: (_, r) => {
                  const p = getPlatformMeta(r.room_platform);
                  return <Tag color={p.color}>{p.label}</Tag>;
                },
              },
              {
                title: '状态',
                width: 140,
                render: (_, r) => (
                  <Space size={6} wrap>
                    <span
                      className={`${styles.stateDot} ${
                        r.live_state === 1 ? styles.dotLive : styles.dotOff
                      }`}
                    >
                      {r.live_state === 1 ? '直播中' : '未开播'}
                    </span>
                    {r.status === 'WORKING' ? (
                      <Tag color="cyan">录制中</Tag>
                    ) : null}
                  </Space>
                ),
              },
              {
                title: '自动分发',
                width: 210,
                render: (_, r) => renderDispatchTags(r),
              },
              {
                title: '最后直播',
                dataIndex: 'last_living_time',
                width: 110,
                render: (_, r) => {
                  const rel = formatRelative(r.last_living_time);
                  return rel ? (
                    <Tooltip title={r.last_living_time}>
                      <span className="lb-muted lb-num">{rel}</span>
                    </Tooltip>
                  ) : (
                    <span className="lb-muted">从未</span>
                  );
                },
              },
              {
                title: '监控',
                dataIndex: 'active_state',
                width: 84,
                render: (_, r) => {
                  const active = r.active_state === 1;
                  const isWorking = r.status === 'WORKING';
                  const sw = (
                    <Switch
                      size="small"
                      checked={active}
                      loading={togglingId === r.id}
                      aria-label={`切换 ${r.room_name || '直播间'} 监控状态`}
                      onChange={(checked) => {
                        if (!checked && isWorking) return;
                        handleToggleActive(r, checked);
                      }}
                    />
                  );
                  if (active && isWorking) {
                    return (
                      <Popconfirm
                        title="停用正在录制的直播间？"
                        description="停用后将中断当前录制任务，确认继续？"
                        okText="确认停用"
                        cancelText="取消"
                        onConfirm={() => handleToggleActive(r, false)}
                      >
                        <span>{sw}</span>
                      </Popconfirm>
                    );
                  }
                  return sw;
                },
              },
              {
                title: '操作',
                key: 'option',
                width: 150,
                fixed: 'right',
                render: (_, r) => (
                  <Space size={10}>
                    <a
                      onClick={() =>
                        r.id != null &&
                        history.push(`/recordFile?roomId=${r.id}`)
                      }
                    >
                      录像
                    </a>
                    <a onClick={() => setEditing(r)}>编辑</a>
                    <Popconfirm
                      title={`删除「${r.room_name || r.room_url}」？`}
                      description="删除后将停止该直播间的录制监控，已录制的本地文件不受影响。"
                      okText="删除"
                      okButtonProps={{ danger: true }}
                      cancelText="取消"
                      onConfirm={() => r.id && handleDelete(r.id)}
                    >
                      <a className="lb-danger-link">删除</a>
                    </Popconfirm>
                  </Space>
                ),
              },
            ]}
          />
        </div>
      ) : loading ? (
        <div className={styles.center}>
          <Spin size="large" />
        </div>
      ) : !filteredList.length ? (
        <div className={styles.emptyBox}>
          <Empty
            description={list.length ? '无匹配的直播间' : '暂无直播间'}
          />
        </div>
      ) : (
        <div className={styles.cardsGrid}>
          {filteredList.map((r) => {
            const isLive = r.live_state === 1;
            const recording = r.status === 'WORKING';
            const platform = getPlatformMeta(r.room_platform);
            return (
              <article key={r.id ?? r.room_url} className={styles.card}>
                <div className={styles.imageContainer}>
                  <img
                    src={proxyImg(r.room_cover_url, 440, 248) || defaultRoomImg}
                    alt={r.room_name || '直播间封面'}
                    style={{ opacity: isLive ? 1 : 0.4 }}
                    onError={(e) => {
                      e.currentTarget.onerror = null;
                      e.currentTarget.src = defaultRoomImg;
                    }}
                  />
                  <div className={styles.cardOverlayTop}>
                    <span
                      className={`${styles.liveStatus} ${
                        isLive ? styles.live : styles.offline
                      }`}
                    >
                      {isLive ? 'LIVE' : '未开播'}
                    </span>
                    <span className={styles.platformTag}>{platform.label}</span>
                  </div>
                  {recording ? (
                    <div className={styles.recBadge}>REC 录制中</div>
                  ) : null}
                </div>

                <div className={styles.roomInfo}>
                  <div className={styles.streamerInfo}>
                    <Avatar
                      src={proxyImg(r.room_owner_avatar, 64, 64) || undefined}
                      size={34}
                      className={styles.cellAvatar}
                    >
                      {(r.room_name || '?').slice(0, 1)}
                    </Avatar>
                    <div className={styles.roomDetails}>
                      <div className={styles.roomName}>
                        <a
                          href={r.room_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={r.room_name}
                        >
                          {r.room_name || r.room_url}
                        </a>
                      </div>
                      <div
                        className={styles.roomTitle}
                        title={r.room_title || ''}
                      >
                        {r.room_title || '暂无标题'}
                      </div>
                      <div className={`${styles.lastLiveTime} lb-num`}>
                        {isLive
                          ? '正在直播'
                          : formatRelative(r.last_living_time) || '从未直播'}
                      </div>
                    </div>
                  </div>

                  <div className={styles.cardTags}>
                    {renderDispatchTags(r)}
                    {r.active_state !== 1 ? <Tag>已停用</Tag> : null}
                  </div>

                  <div className={styles.cardActions}>
                    <Button
                      size="small"
                      type="text"
                      icon={<FolderOpenOutlined />}
                      onClick={() =>
                        r.id != null &&
                        history.push(`/recordFile?roomId=${r.id}`)
                      }
                    >
                      录像
                    </Button>
                    <Button
                      size="small"
                      type="text"
                      icon={<EditOutlined />}
                      onClick={() => setEditing(r)}
                    >
                      编辑
                    </Button>
                    <Tooltip title="打开原链接">
                      <Button
                        size="small"
                        type="text"
                        icon={<ExportOutlined />}
                        href={r.room_url}
                        target="_blank"
                        rel="noopener noreferrer"
                      />
                    </Tooltip>
                    <Popconfirm
                      title={`删除「${r.room_name || r.room_url}」？`}
                      description="删除后将停止录制监控，本地录像文件不受影响。"
                      okText="删除"
                      okButtonProps={{ danger: true }}
                      cancelText="取消"
                      onConfirm={() => r.id && handleDelete(r.id)}
                    >
                      <Button
                        size="small"
                        type="text"
                        danger
                        icon={<DeleteOutlined />}
                        aria-label={`删除 ${r.room_name || '直播间'}`}
                      />
                    </Popconfirm>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <DrawerForm
        title="新建直播间"
        width={580}
        open={createOpen}
        onOpenChange={setCreateOpen}
        drawerProps={{ destroyOnClose: true }}
        initialValues={{
          active_state: true,
          auto_dance_clip: false,
          bili_upload_clips_only: false,
          bili_upower_enabled: false,
          cover_mode: '',
        }}
        onFinish={async (values) => {
          if (values.cover_mode === 'custom' && !values.custom_cover_path) {
            message.warning('请上传自定义封面图片，或改用其他封面模式');
            return false;
          }
          await addLiveRoom({
            ...values,
            active_state: values.active_state ? 1 : 0,
            auto_dance_clip: values.auto_dance_clip ? 1 : 0,
            bili_upload_clips_only: values.bili_upload_clips_only ? 1 : 0,
            bili_upower_enabled: values.bili_upower_enabled ? 1 : 0,
          } as API.LiveRoomInfo);
          message.success('直播间已创建');
          fetchData();
          return true;
        }}
      >
        <RoomFormFields />
      </DrawerForm>

      <DrawerForm
        key={editing?.id ?? 'closed'}
        title={`编辑直播间${editing?.room_name ? ` · ${editing.room_name}` : ''}`}
        width={580}
        open={!!editing}
        onOpenChange={(open) => {
          if (!open) setEditing(undefined);
        }}
        drawerProps={{ destroyOnClose: true }}
        initialValues={
          editing
            ? {
                ...editing,
                active_state: editing.active_state === 1,
                auto_dance_clip: editing.auto_dance_clip === 1,
                bili_upload_clips_only: editing.bili_upload_clips_only === 1,
                bili_upower_enabled:
                  editing.bili_upower_enabled === 1 ||
                  !!editing.bili_upower_level_id,
                bili_upload_template_ids:
                  editing.bili_upload_template_ids ??
                  (editing.bili_upload_template_id != null
                    ? [editing.bili_upload_template_id]
                    : undefined),
                douyin_upload_template_ids:
                  editing.douyin_upload_template_ids ?? undefined,
                cover_mode: editing.cover_mode ?? '',
              }
            : undefined
        }
        onFinish={async (values) => {
          if (!editing?.id) return false;
          if (values.cover_mode === 'custom' && !values.custom_cover_path) {
            message.warning('请上传自定义封面图片，或改用其他封面模式');
            return false;
          }
          await updateLiveRoom({
            id: editing.id,
            ...values,
            active_state: values.active_state ? 1 : 0,
            auto_dance_clip: values.auto_dance_clip ? 1 : 0,
            bili_upload_clips_only: values.bili_upload_clips_only ? 1 : 0,
            bili_upower_enabled: values.bili_upower_enabled ? 1 : 0,
          });
          message.success('直播间配置已保存');
          fetchData();
          return true;
        }}
      >
        <RoomFormFields />
      </DrawerForm>
    </div>
  );
};

export default LiveRoomList;
