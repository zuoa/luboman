import PageHeader from '@/components/PageHeader';
import QrLoginPanel from '@/components/QrLoginPanel';
import services from '@/services/luboman';
import {
  BellOutlined,
  CheckCircleOutlined,
  InfoCircleOutlined,
  KeyOutlined,
  QrcodeOutlined,
  ReloadOutlined,
  SaveOutlined,
  ScissorOutlined,
  VideoCameraOutlined,
} from '@ant-design/icons';
import {
  Button,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Spin,
  Tabs,
  Tag,
  message,
} from 'antd';
import React, { useCallback, useEffect, useState } from 'react';
import styles from './index.less';

type ConfigSection = 'recording' | 'clip' | 'notify' | 'platforms';

const INITIAL_CONFIG_VALUES: Record<string, any> = {
  custom_filename: '{room_name}.%Y_%m_%d_%H_%M_%S.{title}',
  live_offline_judge_delay: 300,
  notify_platform: 'bark',
  notify_token: '',
  segment_duration: '01:00:00',
  segment_file_size: undefined,
  filtering_threshold_file_size: 10,
  local_video_file_remain_days: 3,
  record_file_stale_timeout_seconds: 3600,
  dance_clip_sample_interval: 2,
  dance_clip_merge_gap_seconds: 30,
  dance_clip_min_clip_seconds: 60,
  dance_clip_pad_seconds: 2,
  dance_clip_accurate_cut: 'false',
  dance_clip_concurrency: 1,
  dance_clip_boundary_gap_seconds: 10,
  dance_clip_title_template: '【{room_name}】%Y年%m月%d日 %H时 舞蹈片段{seq}',
  dance_clip_daily_title_template: '【{room_name}】%Y年%m月%d日 舞蹈切片',
  dance_clip_bili_daily_merge: 'true',
  dance_clip_douyin_title_template: '【{room_name}】舞蹈片段{seq}',
  douyin_cookies: '',
  douyu_cookie: '',
  douyu_ltp0: '',
  douyu_refresh_device_id: '',
  douyu_auto_refresh: 'true',
  douyucdn: '',
  douyu_rate: '0',
  douyu_codec: 'AVC',
  douyu_api_mode: 'auto',
  douyu_force_hs: 'false',
  afreecatv_username: '',
  afreecatv_password: '',
  quark_cookie: '',
  quark_root_dir: '',
};

const NUMERIC_KEYS = [
  'live_offline_judge_delay',
  'segment_file_size',
  'filtering_threshold_file_size',
  'local_video_file_remain_days',
  'record_file_stale_timeout_seconds',
  'dance_clip_sample_interval',
  'dance_clip_merge_gap_seconds',
  'dance_clip_min_clip_seconds',
  'dance_clip_pad_seconds',
  'dance_clip_concurrency',
  'dance_clip_boundary_gap_seconds',
];

const BOOL_STRING_KEYS = [
  'dance_clip_accurate_cut',
  'dance_clip_bili_daily_merge',
  'douyu_auto_refresh',
  'douyu_force_hs',
];

function normalizeLoadedConfig(data?: Record<string, any>) {
  const merged: Record<string, any> = {
    ...INITIAL_CONFIG_VALUES,
    ...(data || {}),
  };
  NUMERIC_KEYS.forEach((k) => {
    if (merged[k] === '' || merged[k] == null) {
      merged[k] = undefined;
    } else {
      const n = Number(merged[k]);
      if (!Number.isNaN(n)) merged[k] = n;
    }
  });
  BOOL_STRING_KEYS.forEach((k) => {
    if (merged[k] == null || merged[k] === '') return;
    const on = ['1', 'true', 'yes', 'on'].includes(
      String(merged[k]).toLowerCase(),
    );
    merged[k] = on ? 'true' : 'false';
  });
  if (merged.douyu_rate != null && merged.douyu_rate !== '') {
    merged.douyu_rate = String(merged.douyu_rate);
  }
  return merged;
}

const SECTION_NAV: {
  key: ConfigSection;
  label: string;
  desc: string;
  icon: React.ReactNode;
}[] = [
  {
    key: 'recording',
    label: '录制与存储',
    desc: '命名、分段与清理',
    icon: <VideoCameraOutlined />,
  },
  {
    key: 'clip',
    label: '切片与日结',
    desc: '三分屏探测与标题',
    icon: <ScissorOutlined />,
  },
  {
    key: 'notify',
    label: '消息推送',
    desc: '开播与异常通知',
    icon: <BellOutlined />,
  },
  {
    key: 'platforms',
    label: '平台凭据与取流',
    desc: '斗鱼、夸克、抖音、SOOP',
    icon: <KeyOutlined />,
  },
];

const ConfigPage: React.FC = () => {
  const [form] = Form.useForm();
  const [activeSection, setActiveSection] =
    useState<ConfigSection>('recording');
  const [initialLoading, setInitialLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [snapshot, setSnapshot] = useState<Record<string, any>>(
    INITIAL_CONFIG_VALUES,
  );

  const [douyuTesting, setDouyuTesting] = useState(false);
  const [douyuRefreshing, setDouyuRefreshing] = useState(false);

  const [loginOpen, setLoginOpen] = useState(false);
  const [loginLoading, setLoginLoading] = useState(false);
  const [loginSession, setLoginSession] = useState<API.QuarkLoginSession>();

  const [douyuLoginOpen, setDouyuLoginOpen] = useState(false);
  const [douyuLoginLoading, setDouyuLoginLoading] = useState(false);
  const [douyuLoginSession, setDouyuLoginSession] =
    useState<API.DouyuLoginSession>();

  const {
    getConfig,
    setConfig,
    validateDouyuCookie,
    refreshDouyuCookie,
    startDouyuLogin,
    getDouyuLoginStatus,
    stopDouyuLogin,
  } = services.Config;
  const { startQuarkLogin, getQuarkLoginStatus, stopQuarkLogin } =
    services.QuarkAccount;

  const loadConfig = useCallback(async () => {
    setInitialLoading(true);
    try {
      const data = await getConfig();
      const normalized = normalizeLoadedConfig(data);
      setSnapshot(normalized);
      form.setFieldsValue(normalized);
      setDirty(false);
    } catch {
      setSnapshot(INITIAL_CONFIG_VALUES);
      form.setFieldsValue(INITIAL_CONFIG_VALUES);
    } finally {
      setInitialLoading(false);
    }
  }, [form, getConfig]);

  useEffect(() => {
    loadConfig();
  }, [loadConfig]);

  const handleSubmit = async (values: Record<string, any>) => {
    setSaving(true);
    try {
      const merged = { ...snapshot, ...values };
      const payload = Object.fromEntries(
        Object.entries(merged).map(([k, v]) => [k, v == null ? '' : v]),
      );
      await setConfig(payload);
      setSnapshot(normalizeLoadedConfig(payload));
      setDirty(false);
      message.success('系统配置已保存');
    } catch {
      message.error('配置保存失败，请重试');
    } finally {
      setSaving(false);
    }
  };

  const handleResetChanges = () => {
    form.setFieldsValue(snapshot);
    setDirty(false);
    message.info('已还原为上次保存的配置');
  };

  // 夸克扫码轮询
  useEffect(() => {
    if (!loginSession?.session_id || loginSession.status !== 'waiting') {
      return undefined;
    }
    const timer = window.setInterval(async () => {
      try {
        const next = await getQuarkLoginStatus(
          { session_id: loginSession.session_id },
          { skipErrorHandler: true },
        );
        setLoginSession(next);
      } catch {
        // 静默保持当前二维码
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [loginSession?.session_id, loginSession?.status, getQuarkLoginStatus]);

  useEffect(() => {
    if (loginSession?.status !== 'success') return;
    message.success('夸克扫码登录成功，Cookie 已写入配置');
    getConfig({ skipErrorHandler: true })
      .then((data) => {
        if (data?.quark_cookie) {
          form.setFieldValue('quark_cookie', data.quark_cookie);
          setSnapshot((prev) => ({ ...prev, quark_cookie: data.quark_cookie }));
        }
      })
      .catch(() => {});
  }, [loginSession?.status, form, getConfig]);

  const handleStartQuarkLogin = async () => {
    setLoginLoading(true);
    try {
      const session = await startQuarkLogin();
      setLoginSession(session);
    } finally {
      setLoginLoading(false);
    }
  };

  const openQuarkLoginModal = () => {
    setLoginSession(undefined);
    setLoginOpen(true);
    handleStartQuarkLogin();
  };

  const closeQuarkLoginModal = () => {
    if (loginSession?.status === 'waiting') {
      stopQuarkLogin(
        { session_id: loginSession.session_id },
        { skipErrorHandler: true },
      ).catch(() => {});
    }
    setLoginSession(undefined);
    setLoginOpen(false);
  };

  // 斗鱼扫码轮询
  useEffect(() => {
    if (
      !douyuLoginSession?.session_id ||
      (douyuLoginSession.status !== 'waiting' &&
        douyuLoginSession.status !== 'scanned')
    ) {
      return undefined;
    }
    const timer = window.setInterval(async () => {
      try {
        const next = await getDouyuLoginStatus(
          { session_id: douyuLoginSession.session_id },
          { skipErrorHandler: true },
        );
        setDouyuLoginSession(next);
      } catch {
        // 静默保持当前二维码
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [
    douyuLoginSession?.session_id,
    douyuLoginSession?.status,
    getDouyuLoginStatus,
  ]);

  useEffect(() => {
    if (douyuLoginSession?.status !== 'success') return;
    const uidPart = douyuLoginSession.account_id
      ? `UID: ${douyuLoginSession.account_id}`
      : '';
    const ltpPart = douyuLoginSession.has_ltp0 ? '已自动保存续期凭据' : '';
    const detail = [uidPart, ltpPart].filter(Boolean).join('，');
    message.success(
      detail
        ? `斗鱼扫码登录成功（${detail}）`
        : '斗鱼扫码登录成功，Cookie 已写入配置',
    );
    getConfig({ skipErrorHandler: true })
      .then((data) => {
        if (!data) return;
        const patch = {
          douyu_cookie: data.douyu_cookie ?? '',
          douyu_ltp0: data.douyu_ltp0 ?? '',
          douyu_refresh_device_id: data.douyu_refresh_device_id ?? '',
        };
        form.setFieldsValue(patch);
        setSnapshot((prev) => ({ ...prev, ...patch }));
      })
      .catch(() => {});
  }, [douyuLoginSession?.status, form, getConfig]);

  const handleStartDouyuLogin = async () => {
    setDouyuLoginLoading(true);
    try {
      const session = await startDouyuLogin();
      setDouyuLoginSession(session);
    } finally {
      setDouyuLoginLoading(false);
    }
  };

  const openDouyuLoginModal = () => {
    setDouyuLoginSession(undefined);
    setDouyuLoginOpen(true);
    handleStartDouyuLogin();
  };

  const closeDouyuLoginModal = () => {
    if (
      douyuLoginSession?.session_id &&
      (douyuLoginSession.status === 'waiting' ||
        douyuLoginSession.status === 'scanned')
    ) {
      stopDouyuLogin(
        { session_id: douyuLoginSession.session_id },
        { skipErrorHandler: true },
      ).catch(() => {});
    }
    setDouyuLoginSession(undefined);
    setDouyuLoginOpen(false);
  };

  return (
    <div className="lb-page">
      <PageHeader
        title="系统设置"
        subtitle="按领域管理录制规则、舞蹈切片参数、推送通知及直播平台取流凭据"
        badge={
          dirty ? (
            <Tag color="warning">有未保存更改</Tag>
          ) : (
            <Tag icon={<CheckCircleOutlined />} color="success">
              已同步
            </Tag>
          )
        }
        extra={
          <Space size={8}>
            <Button
              icon={<ReloadOutlined />}
              disabled={saving}
              onClick={dirty ? handleResetChanges : loadConfig}
            >
              {dirty ? '放弃更改' : '重新加载'}
            </Button>
            <Button
              type="primary"
              icon={<SaveOutlined />}
              loading={saving}
              onClick={() => form.submit()}
            >
              保存配置
            </Button>
          </Space>
        }
      />

      <Spin spinning={initialLoading}>
        <Form
          form={form}
          layout="vertical"
          initialValues={INITIAL_CONFIG_VALUES}
          onValuesChange={() => setDirty(true)}
          onFinish={handleSubmit}
        >
          <div className={styles.workbench}>
            {/* 左侧分类导航 */}
            <nav className={styles.catNav} aria-label="设置分类">
              {SECTION_NAV.map((item) => {
                const active = activeSection === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    className={`${styles.catBtn} ${
                      active ? styles.catBtnActive : ''
                    }`}
                    onClick={() => setActiveSection(item.key)}
                  >
                    <span className={styles.catIcon}>{item.icon}</span>
                    <span className={styles.catMeta}>
                      <span className={styles.catLabel}>{item.label}</span>
                      <span className={styles.catDesc}>{item.desc}</span>
                    </span>
                  </button>
                );
              })}
            </nav>

            {/* 右侧配置主体（所有面板保活挂载，切换分类不丢表单字段） */}
            <div className={styles.contentCol}>
              {/* 1. 录制与存储 */}
              <div
                className={
                  activeSection === 'recording'
                    ? styles.sectionStack
                    : styles.hiddenPanel
                }
              >
                <section className={styles.card}>
                  <div className={styles.cardHead}>
                    <h2 className={styles.cardTitle}>录制基本规则</h2>
                    <span className={styles.cardDesc}>
                      全局默认文件名、下播容错与磁盘自动清理策略
                    </span>
                  </div>
                  <div className={styles.tip}>
                    <InfoCircleOutlined />
                    <span>
                      文件名变量：{'{room_name}'} 房间名、{'{title}'} 直播标题、
                      <code className="lb-mono">%Y_%m_%d_%H_%M_%S</code> 时间格式
                    </span>
                  </div>
                  <div className={styles.fieldGrid}>
                    <Form.Item
                      name="custom_filename"
                      label="录制文件名格式"
                      rules={[{ required: true, message: '请输入文件名格式' }]}
                      extra="单直播间未自定义时生效"
                    >
                      <Input placeholder="{room_name}.%Y_%m_%d_%H_%M_%S.{title}" />
                    </Form.Item>
                    <Form.Item
                      name="live_offline_judge_delay"
                      label="下播延迟监测（秒）"
                      extra="防止主播短暂断流导致的误判下播（60–1800）"
                    >
                      <InputNumber min={60} max={1800} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item
                      name="local_video_file_remain_days"
                      label="本地文件保留天数"
                      extra="超过该天数的本地录像将被自动清理（1–365）"
                    >
                      <InputNumber min={1} max={365} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item
                      name="record_file_stale_timeout_seconds"
                      label="录制状态超时（秒）"
                      extra="录制中文件超过该时长无写入活动时自动标记为已完成"
                    >
                      <InputNumber min={60} max={86400} style={{ width: '100%' }} />
                    </Form.Item>
                  </div>
                </section>

                <section className={styles.card}>
                  <div className={styles.cardHead}>
                    <h2 className={styles.cardTitle}>视频分段策略</h2>
                    <span className={styles.cardDesc}>
                      控制单个录像文件的时长上限与体积阈值
                    </span>
                  </div>
                  <div className={styles.fieldGrid}>
                    <Form.Item
                      name="segment_duration"
                      label="分段时长（HH:MM:SS）"
                      extra="按固定时长切分，优先级高于按大小分段；留空时才回退到按文件大小切分"
                    >
                      <Input placeholder="01:00:00" />
                    </Form.Item>
                    <Form.Item
                      name="segment_file_size"
                      label="分段文件大小（MB）"
                      extra="仅在分段时长留空时生效，单段达到该体积后触发切分（100–10240，留空表示不启用）"
                    >
                      <InputNumber
                        min={100}
                        max={10240}
                        placeholder="留空不按大小分段"
                        style={{ width: '100%' }}
                      />
                    </Form.Item>
                    <Form.Item
                      name="filtering_threshold_file_size"
                      label="忽略极小文件阈值（MB）"
                      extra="小于该大小的碎片文件不会入库或触发投稿"
                    >
                      <InputNumber min={1} max={1024} style={{ width: '100%' }} />
                    </Form.Item>
                  </div>
                </section>
              </div>

              {/* 2. 切片与日结 */}
              <div
                className={
                  activeSection === 'clip'
                    ? styles.sectionStack
                    : styles.hiddenPanel
                }
              >
                <section className={styles.card}>
                  <div className={styles.cardHead}>
                    <h2 className={styles.cardTitle}>三分屏舞蹈探测参数</h2>
                    <span className={styles.cardDesc}>
                      控制画面采样精度、区间合并与切割性能
                    </span>
                  </div>
                  <div className={styles.fieldGrid}>
                    <Form.Item
                      name="dance_clip_sample_interval"
                      label="采样间隔（秒）"
                      extra="每隔多少秒取一帧分析，越小越精确但越耗 CPU"
                    >
                      <InputNumber min={0.5} max={10} step={0.5} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_merge_gap_seconds"
                      label="区间合并间隔（秒）"
                      extra="相邻三分屏区间间隔小于此值时自动合并"
                    >
                      <InputNumber min={0} max={300} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_min_clip_seconds"
                      label="最短切片时长（秒）"
                      extra="合并后短于该时长的片段将被丢弃"
                    >
                      <InputNumber min={5} max={3600} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_pad_seconds"
                      label="头尾扩展（秒）"
                      extra="切片首尾各预留缓冲秒数，防止截断开头结尾"
                    >
                      <InputNumber min={0} max={30} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_boundary_gap_seconds"
                      label="跨分段拼接间隔（秒）"
                      extra="相邻两段录像间隔小于此值且首尾皆为舞蹈时自动拼接"
                    >
                      <InputNumber min={0} max={120} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_concurrency"
                      label="任务并发数"
                      extra="同时执行的切片任务数，重启后端后生效"
                    >
                      <InputNumber min={1} max={4} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_accurate_cut"
                      label="切割模式"
                      extra="快速模式不重编码；精确模式重编码并统一输出 mp4"
                    >
                      <Select
                        options={[
                          { label: '快速无损（对齐关键帧，推荐）', value: 'false' },
                          { label: '精确切割（重编码，帧级精确但较慢）', value: 'true' },
                        ]}
                      />
                    </Form.Item>
                  </div>
                </section>

                <section className={styles.card}>
                  <div className={styles.cardHead}>
                    <h2 className={styles.cardTitle}>切片日结与标题模板</h2>
                    <span className={styles.cardDesc}>
                      配置 B 站日结多 P 合集策略与多平台切片命名
                    </span>
                  </div>
                  <div className={styles.fieldGrid}>
                    <Form.Item
                      name="dance_clip_bili_daily_merge"
                      label="B 站日结多 P 模式"
                      extra="开启后同一主播同天切片汇总为一条多 P 稿件；抖音仍即时逐条发"
                    >
                      <Select
                        options={[
                          { label: '开启（同天合并为多 P 稿件）', value: 'true' },
                          { label: '关闭（切一条立即投一条）', value: 'false' },
                        ]}
                      />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_daily_title_template"
                      label="B 站日结总标题"
                      extra="支持 {room_name} {room_title} 与 strftime 日期变量"
                    >
                      <Input placeholder="【{room_name}】%Y年%m月%d日 舞蹈切片" />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_title_template"
                      label="B 站分 P / 单条标题模板"
                      extra="日结开启时作分 P 标题；关闭时作单条稿件标题，支持 {seq}"
                    >
                      <Input placeholder="【{room_name}】%Y年%m月%d日 %H时 舞蹈片段{seq}" />
                    </Form.Item>
                    <Form.Item
                      name="dance_clip_douyin_title_template"
                      label="抖音切片标题模板"
                      extra="抖音标题上限 30 字，超出自动截断"
                    >
                      <Input placeholder="【{room_name}】舞蹈片段{seq}" />
                    </Form.Item>
                  </div>
                </section>
              </div>

              {/* 3. 消息推送 */}
              <div
                className={
                  activeSection === 'notify'
                    ? styles.sectionStack
                    : styles.hiddenPanel
                }
              >
                <section className={styles.card}>
                  <div className={styles.cardHead}>
                    <h2 className={styles.cardTitle}>事件消息推送</h2>
                    <span className={styles.cardDesc}>
                      主播开播、下播、任务完成或异常时实时推送到手机
                    </span>
                  </div>
                  <div className={styles.fieldGrid}>
                    <Form.Item
                      name="notify_platform"
                      label="推送渠道"
                      extra="选择正在使用的推送服务"
                    >
                      <Select
                        options={[
                          { label: 'Bark (iOS)', value: 'bark' },
                          { label: 'PushPlus（微信）', value: 'pushplus' },
                          { label: 'Telegram Bot', value: 'tg' },
                        ]}
                      />
                    </Form.Item>
                    <Form.Item
                      name="notify_token"
                      label="推送 Token / Key"
                      extra="填写对应推送服务分配的令牌"
                    >
                      <Input.Password placeholder="输入推送服务的 Token" />
                    </Form.Item>
                  </div>
                </section>
              </div>

              {/* 4. 平台凭据与取流 */}
              <div
                className={
                  activeSection === 'platforms'
                    ? styles.sectionStack
                    : styles.hiddenPanel
                }
              >
                <section className={styles.card}>
                  <div className={styles.cardHead}>
                    <h2 className={styles.cardTitle}>直播取流与网盘凭据</h2>
                    <span className={styles.cardDesc}>
                      高画质原画取流与夸克网盘上传所需的登录态配置
                    </span>
                  </div>

                  <Tabs
                    destroyInactiveTabPane={false}
                    items={[
                      {
                        key: 'douyu',
                        label: '斗鱼',
                        forceRender: true,
                        children: (
                          <div className={styles.platformPane}>
                            <div className={styles.actionRow}>
                              <Button
                                type="primary"
                                icon={<QrcodeOutlined />}
                                onClick={openDouyuLoginModal}
                              >
                                斗鱼 App 扫码登录
                              </Button>
                              <Button
                                loading={douyuTesting}
                                onClick={async () => {
                                  const raw =
                                    form.getFieldValue('douyu_cookie') || '';
                                  if (!String(raw).trim()) {
                                    message.warning('请先填写或扫码获取斗鱼 Cookie');
                                    return;
                                  }
                                  setDouyuTesting(true);
                                  try {
                                    const res = await validateDouyuCookie({
                                      douyu_cookie: String(raw),
                                    });
                                    if (res?.valid) {
                                      message.success(
                                        `斗鱼 Cookie 有效（UID: ${res.account_id}）`,
                                      );
                                    } else {
                                      message.warning('斗鱼 Cookie 未登录或已失效');
                                    }
                                  } catch (e: any) {
                                    message.error(
                                      e?.message || '斗鱼 Cookie 校验失败',
                                    );
                                  } finally {
                                    setDouyuTesting(false);
                                  }
                                }}
                              >
                                校验 Cookie
                              </Button>
                              <Button
                                loading={douyuRefreshing}
                                onClick={async () => {
                                  setDouyuRefreshing(true);
                                  try {
                                    const res = await refreshDouyuCookie();
                                    if (res?.douyu_cookie) {
                                      form.setFieldsValue({
                                        douyu_cookie: res.douyu_cookie,
                                        douyu_ltp0: res.douyu_ltp0,
                                        douyu_refresh_device_id:
                                          res.douyu_refresh_device_id,
                                      });
                                    }
                                    message.success(
                                      `续期成功（UID: ${res?.account_id}，更新 ${res?.updated_fields} 项）`,
                                    );
                                  } catch (e: any) {
                                    message.error(
                                      e?.message ||
                                        '续期失败，请先扫码或保存有效 LTP0 / dy_did',
                                    );
                                  } finally {
                                    setDouyuRefreshing(false);
                                  }
                                }}
                              >
                                手动续期
                              </Button>
                            </div>
                            <div className={styles.fieldGrid}>
                              <Form.Item
                                name="douyu_cookie"
                                label="斗鱼 Cookie"
                                extra="扫码后自动写入；也可粘贴浏览器 Cookie 或 EditThisCookie JSON"
                              >
                                <Input placeholder="acf_uid=...; acf_auth=..." />
                              </Form.Item>
                              <Form.Item
                                name="douyu_auto_refresh"
                                label="自动续期 Cookie"
                              >
                                <Select
                                  options={[
                                    { label: '开启（每 3 天自动续期）', value: 'true' },
                                    { label: '关闭', value: 'false' },
                                  ]}
                                />
                              </Form.Item>
                              <Form.Item
                                name="douyu_ltp0"
                                label="长期续期凭据 LTP0"
                                extra="扫码会自动写入；手动导入完整 JSON 时可留空"
                              >
                                <Input placeholder="passport.douyu.com 下的 LTP0" />
                              </Form.Item>
                              <Form.Item
                                name="douyu_refresh_device_id"
                                label="续期设备标识 dy_did"
                              >
                                <Input placeholder="与 LTP0 配套的 dy_did" />
                              </Form.Item>
                              <Form.Item
                                name="douyu_api_mode"
                                label="取流接口策略"
                              >
                                <Select
                                  options={[
                                    { label: '自动（网页优先，失败回退 App）', value: 'auto' },
                                    { label: '仅 App 接口（免 Cookie，无 5 分钟断流）', value: 'app' },
                                    { label: '仅网页端接口', value: 'web' },
                                  ]}
                                />
                              </Form.Item>
                              <Form.Item name="douyu_rate" label="录制画质">
                                <Select
                                  options={[
                                    { label: '原画（最高画质）', value: '0' },
                                    { label: '蓝光 4M', value: '4' },
                                    { label: '超清', value: '3' },
                                    { label: '高清', value: '2' },
                                  ]}
                                />
                              </Form.Item>
                              <Form.Item name="douyu_codec" label="视频编码">
                                <Select
                                  options={[
                                    { label: 'AVC (H.264，兼容性最佳)', value: 'AVC' },
                                    { label: 'HEVC (H.265)', value: 'HEVC' },
                                  ]}
                                />
                              </Form.Item>
                              <Form.Item name="douyucdn" label="CDN 线路">
                                <Select
                                  options={[
                                    { label: '自动默认', value: '' },
                                    { label: '主线路 / 网宿 (ws-h5)', value: 'ws-h5' },
                                    { label: '腾讯云 (tct-h5)', value: 'tct-h5' },
                                    { label: '华为云 (hw-h5)', value: 'hw-h5' },
                                    { label: '阿里云 (ali-h5)', value: 'ali-h5' },
                                    { label: '火山引擎 (hs-h5)', value: 'hs-h5' },
                                  ]}
                                />
                              </Form.Item>
                              <Form.Item name="douyu_force_hs" label="强制火山直链">
                                <Select
                                  options={[
                                    { label: '关闭', value: 'false' },
                                    { label: '开启（仅 CDN 为 hs-h5 生效）', value: 'true' },
                                  ]}
                                />
                              </Form.Item>
                            </div>
                          </div>
                        ),
                      },
                      {
                        key: 'quark',
                        label: '夸克网盘',
                        forceRender: true,
                        children: (
                          <div className={styles.platformPane}>
                            <div className={styles.actionRow}>
                              <Button
                                type="primary"
                                icon={<QrcodeOutlined />}
                                onClick={openQuarkLoginModal}
                              >
                                夸克 App 扫码登录
                              </Button>
                            </div>
                            <div className={styles.fieldGrid}>
                              <Form.Item
                                name="quark_cookie"
                                label="夸克网盘 Cookie"
                                extra="Cookie 会自动续期，失效后重新扫码即可"
                              >
                                <Input placeholder="从 pan.quark.cn 复制完整 Cookie 或直接扫码" />
                              </Form.Item>
                              <Form.Item
                                name="quark_root_dir"
                                label="网盘根目录（可选）"
                                extra="留空上传至网盘根目录/video/平台/房间/日期/"
                              >
                                <Input placeholder="如 /LuboMan" />
                              </Form.Item>
                            </div>
                          </div>
                        ),
                      },
                      {
                        key: 'douyin',
                        label: '抖音（取流）',
                        forceRender: true,
                        children: (
                          <div className={styles.platformPane}>
                            <div className={styles.fieldGrid}>
                              <Form.Item
                                name="douyin_cookies"
                                label="抖音直播 Cookie"
                                extra="仅用于录制抖音高画质直播流（抖音投稿账号请在「发布配置 → 抖音账号」维护）"
                              >
                                <Input placeholder="从浏览器复制抖音直播页完整 Cookie 字符串" />
                              </Form.Item>
                            </div>
                          </div>
                        ),
                      },
                      {
                        key: 'afreecatv',
                        label: 'SOOP',
                        forceRender: true,
                        children: (
                          <div className={styles.platformPane}>
                            <div className={styles.fieldGrid}>
                              <Form.Item
                                name="afreecatv_username"
                                label="SOOP 用户名"
                                extra="原 AfreecaTV 平台账号"
                              >
                                <Input placeholder="输入 SOOP 用户名" />
                              </Form.Item>
                              <Form.Item
                                name="afreecatv_password"
                                label="SOOP 密码"
                              >
                                <Input.Password placeholder="输入 SOOP 登录密码" />
                              </Form.Item>
                            </div>
                          </div>
                        ),
                      },
                    ]}
                  />
                </section>
              </div>
            </div>
          </div>

          {/* 吸底变更保存栏：仅在有未保存改动时醒目浮现 */}
          {dirty ? (
            <div className={styles.stickySaveBar} role="status">
              <div className={styles.stickyLeft}>
                <span className={styles.dirtyDot} />
                <span>您有尚未保存的系统配置修改</span>
              </div>
              <Space size={8}>
                <Button onClick={handleResetChanges} disabled={saving}>
                  放弃更改
                </Button>
                <Button
                  type="primary"
                  icon={<SaveOutlined />}
                  loading={saving}
                  onClick={() => form.submit()}
                >
                  保存配置
                </Button>
              </Space>
            </div>
          ) : null}
        </Form>
      </Spin>

      {/* 夸克扫码弹窗（统一高对比度 QrLoginPanel，彻底消灭旧版暗底黑字缺陷） */}
      <Modal
        title="夸克网盘扫码登录"
        open={loginOpen}
        footer={null}
        onCancel={closeQuarkLoginModal}
        destroyOnClose
        width={380}
      >
        <QrLoginPanel
          qrValue={loginSession?.qrcode_url}
          status={loginSession?.status}
          loading={loginLoading}
          errorMessage={loginSession?.error_message}
          showControls={false}
          instruction="请使用夸克 App 扫一扫确认登录，成功后将自动写入 Cookie"
          onStart={handleStartQuarkLogin}
        />
      </Modal>

      {/* 斗鱼扫码弹窗 */}
      <Modal
        title="斗鱼扫码登录"
        open={douyuLoginOpen}
        footer={null}
        onCancel={closeDouyuLoginModal}
        destroyOnClose
        width={380}
      >
        <QrLoginPanel
          qrValue={douyuLoginSession?.qrcode_url}
          status={douyuLoginSession?.status}
          loading={douyuLoginLoading}
          errorMessage={douyuLoginSession?.error_message}
          showControls={false}
          instruction="请使用斗鱼 App 扫一扫登录（自动获取 Cookie 与长期续期凭据）"
          onStart={handleStartDouyuLogin}
        />
      </Modal>
    </div>
  );
};

export default ConfigPage;
