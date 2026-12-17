import services from '@/services/luboman';
import {
  InfoCircleOutlined,
  QrcodeOutlined,
  ReloadOutlined,
  SaveOutlined,
} from '@ant-design/icons';
import {
  PageContainer,
  ProCard,
  ProForm,
  ProFormDigit,
  ProFormSelect,
  ProFormText,
} from '@ant-design/pro-components';
import { Button, Form, Modal, QRCode, Space, Tabs, Tag, message } from 'antd';
import { useEffect, useState } from 'react';
import styles from './index.less';

const loginStatusText: Record<string, string> = {
  created: '已创建',
  waiting: '等待扫码',
  scanned: '已扫码，请在手机确认',
  success: '已完成',
  failed: '失败',
  stopped: '已停止',
  expired: '已超时',
};

const loginStatusColor: Record<string, string> = {
  created: 'default',
  waiting: 'processing',
  scanned: 'cyan',
  success: 'success',
  failed: 'error',
  stopped: 'default',
  expired: 'warning',
};

const ConfigPage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [douyuTesting, setDouyuTesting] = useState(false);
  const [douyuRefreshing, setDouyuRefreshing] = useState(false);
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
  const [form] = Form.useForm();
  // 夸克扫码登录 Modal 状态机（status: created → waiting → success/failed/expired）
  const [loginOpen, setLoginOpen] = useState(false);
  const [loginLoading, setLoginLoading] = useState(false);
  const [loginSession, setLoginSession] = useState<API.QuarkLoginSession>();
  // 斗鱼扫码登录 Modal 状态机（status: created → waiting → scanned → success/failed/expired）
  const [douyuLoginOpen, setDouyuLoginOpen] = useState(false);
  const [douyuLoginLoading, setDouyuLoginLoading] = useState(false);
  const [douyuLoginSession, setDouyuLoginSession] =
    useState<API.DouyuLoginSession>();

  const initialConfigValues = {
    custom_filename: '{room_name}.%Y_%m_%d_%H_%M_%S.{title}',
    live_offline_judge_delay: 300,
    notify_platform: 'bark',
    notify_token: '',
    segment_duration: '01:00:00',
    segment_file_size: 1024,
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
    dance_clip_title_template:
      '【{room_name}】%Y年%m月%d日 %H时 舞蹈片段{seq}',
    dance_clip_daily_title_template:
      '【{room_name}】%Y年%m月%d日 舞蹈切片',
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

  // 后端 GlobalConfig.value 是 TextField，读回来全是字符串；
  // 数字类字段需转回 number，否则 ProFormDigit 显示异常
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

  const handleSubmit = async (values: any) => {
    setLoading(true);
    try {
      await setConfig(values);
      message.success('配置保存成功！');
    } catch (error) {
      message.error('配置保存失败，请重试');
    } finally {
      setLoading(false);
    }
  };

  // 等待扫码时轮询会话状态（与 B 站/抖音登录一致：1.2s 间隔，静默失败）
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
        // 轮询失败时保留当前二维码，统一错误提示会干扰扫码登录流程。
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [loginSession?.session_id, loginSession?.status]);

  // 扫码成功后服务端已写回 quark_cookie，重新拉取回填到表单
  useEffect(() => {
    if (loginSession?.status !== 'success') return;
    message.success('扫码登录成功，Cookie 已写入配置');
    getConfig()
      .then((data) => {
        if (data?.quark_cookie) {
          form.setFieldValue('quark_cookie', data.quark_cookie);
        }
      })
      .catch(() => {});
  }, [loginSession?.status]);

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

  // 斗鱼扫码登录轮询（waiting / scanned 均需持续轮询）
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
        // 轮询失败时保留当前二维码
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [douyuLoginSession?.session_id, douyuLoginSession?.status]);

  // 斗鱼扫码成功后服务端已写回 Cookie + LTP0 + dy_did，重新拉取回填表单
  useEffect(() => {
    if (douyuLoginSession?.status !== 'success') return;
    const uidPart = douyuLoginSession.account_id
      ? `UID: ${douyuLoginSession.account_id}`
      : '';
    const ltpPart = douyuLoginSession.has_ltp0 ? '已自动保存续期凭据' : '';
    const detail = [uidPart, ltpPart].filter(Boolean).join('，');
    message.success(
      detail ? `斗鱼扫码登录成功（${detail}）` : '斗鱼扫码登录成功，Cookie 已写入配置',
    );
    getConfig()
      .then((data) => {
        if (!data) return;
        form.setFieldsValue({
          douyu_cookie: data.douyu_cookie ?? '',
          douyu_ltp0: data.douyu_ltp0 ?? '',
          douyu_refresh_device_id: data.douyu_refresh_device_id ?? '',
        });
      })
      .catch(() => {});
  }, [douyuLoginSession?.status]);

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

  // 分区标题：主色左边框 + 名称 + 灰色描述，令牌驱动
  const sectionTitle = (name: string, desc?: string) => (
    <div className={styles.sectionTitle}>
      <span className={styles.sectionName}>{name}</span>
      {desc && <span className={styles.sectionDesc}>{desc}</span>}
    </div>
  );

  return (
    <PageContainer
      ghost
      header={{
        title: '系统配置',
        subTitle: '配置直播录制和系统参数',
      }}
    >
      <ProForm
        form={form}
        submitter={{
          render: (props) => (
            <div className={styles.formActions}>
              <Space>
                <Button
                  icon={<ReloadOutlined />}
                  onClick={() => props.form?.resetFields()}
                >
                  重置
                </Button>
                <Button
                  type="primary"
                  icon={<SaveOutlined />}
                  loading={loading}
                  onClick={() => props.form?.submit?.()}
                >
                  保存配置
                </Button>
              </Space>
            </div>
          ),
        }}
        request={async () => {
          // 注意：ProForm request 的返回值直接作为表单初始值，不能再包一层 { data }
          try {
            const data = await getConfig();
            const merged: Record<string, any> = {
              ...initialConfigValues,
              ...(data || {}),
            };
            NUMERIC_KEYS.forEach((k) => {
              if (merged[k] !== '' && merged[k] != null) {
                const n = Number(merged[k]);
                if (!Number.isNaN(n)) merged[k] = n;
              }
            });
            [
              'dance_clip_accurate_cut',
              'dance_clip_bili_daily_merge',
              'douyu_auto_refresh',
              'douyu_force_hs',
            ].forEach((k) => {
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
          } catch {
            return initialConfigValues;
          }
        }}
        onFinish={handleSubmit}
      >
        <ProCard
          title={sectionTitle('基本设置', '配置录制文件和基本参数')}
          bordered
          headerBordered
          style={{ marginBottom: 16 }}
        >
          <div className={styles.tip}>
            <InfoCircleOutlined />
            <span>
              文件名格式支持变量：{'{room_name}'} - 房间名，{'{title}'} -
              直播标题， %Y_%m_%d_%H_%M_%S - 时间格式
            </span>
          </div>
          <div className={styles.fieldGroup}>
            <ProFormText
              name="custom_filename"
              label="录制文件名格式"
              placeholder="{room_name}.%Y_%m_%d_%H_%M_%S.{title}"
              extra="支持时间变量和房间信息变量"
              rules={[{ required: true, message: '请输入文件名格式' }]}
            />
            <ProFormDigit
              name="live_offline_judge_delay"
              label="下播延迟监测（秒）"
              placeholder="300"
              min={60}
              max={1800}
              extra="防止网络波动导致的误判"
            />
            <ProFormDigit
              name="local_video_file_remain_days"
              label="本地文件保留天数"
              placeholder="3"
              min={1}
              max={365}
              extra="超过指定天数的文件将被自动清理"
            />
            <ProFormDigit
              name="record_file_stale_timeout_seconds"
              label="录制状态超时（秒）"
              placeholder="3600"
              min={60}
              max={86400}
              extra="录制中文件超过该时间无写入活动时自动标记为已完成"
            />
          </div>
        </ProCard>

        <ProCard
          title={sectionTitle('消息推送', '配置开播、下播等事件的推送通知')}
          bordered
          headerBordered
          style={{ marginBottom: 16 }}
        >
          <div className={styles.fieldGroup}>
            <ProFormSelect
              name="notify_platform"
              label="推送平台"
              valueEnum={{
                bark: 'Bark (iOS)',
                pushplus: 'PushPlus',
                tg: 'Telegram',
              }}
              placeholder="选择推送平台"
              extra="选择你使用的推送服务平台"
            />
            <ProFormText
              name="notify_token"
              label="推送Token"
              placeholder="请输入推送服务的Token"
              extra="从对应平台获取的推送凭证"
            />
          </div>
        </ProCard>

        <ProCard
          title={sectionTitle('视频分段', '配置录制文件的分段策略')}
          bordered
          headerBordered
          style={{ marginBottom: 16 }}
        >
          <div className={styles.fieldGroup}>
            <ProFormText
              name="segment_duration"
              label="分段时长"
              placeholder="01:00:00"
              extra="格式：HH:MM:SS，设置每段视频的时长"
            />
            <ProFormDigit
              name="segment_file_size"
              label="分段文件大小（MB）"
              placeholder="1024"
              min={100}
              max={10240}
              extra="按文件大小分段，优先级低于时长分段"
            />
            <ProFormDigit
              name="filtering_threshold_file_size"
              label="忽略文件大小（MB）"
              placeholder="10"
              min={1}
              max={1024}
              extra="小于此大小的文件将被忽略"
            />
          </div>
        </ProCard>

        <ProCard
          title={sectionTitle(
            '切片探测',
            '配置三分屏（舞蹈）画面探测与自动切片参数',
          )}
          bordered
          headerBordered
          style={{ marginBottom: 16 }}
        >
          <div className={styles.tip}>
            <InfoCircleOutlined />
            <span>
              在文件管理页勾选录像后点「探测」，系统会检测三分屏画面区间并自动切片，
              切片会出现在文件管理列表中
            </span>
          </div>
          <div className={styles.fieldGroup}>
            <ProFormDigit
              name="dance_clip_sample_interval"
              label="采样间隔（秒）"
              placeholder="2"
              min={0.5}
              max={10}
              extra="每隔多少秒取一帧判断是否为三分屏，越小越精确但越慢"
            />
            <ProFormDigit
              name="dance_clip_merge_gap_seconds"
              label="区间合并间隔（秒）"
              placeholder="30"
              min={0}
              max={300}
              extra="相邻三分屏区间间隔小于该值时合并为一段"
            />
            <ProFormDigit
              name="dance_clip_min_clip_seconds"
              label="最短切片时长（秒）"
              placeholder="60"
              min={5}
              max={3600}
              extra="合并后短于该时长的区间将被丢弃"
            />
            <ProFormDigit
              name="dance_clip_pad_seconds"
              label="头尾扩展（秒）"
              placeholder="2"
              min={0}
              max={30}
              extra="切片区间头尾各扩展的秒数，避免切掉开头结尾"
            />
            <ProFormDigit
              name="dance_clip_boundary_gap_seconds"
              label="跨分段拼接间隔（秒）"
              placeholder="10"
              min={0}
              max={120}
              extra="自动切片时，相邻两个录制分段的时间间隔小于该值且首尾都是舞蹈画面时，拼接为一个切片"
            />
            <ProFormSelect
              name="dance_clip_accurate_cut"
              label="切割模式"
              options={[
                { label: '快速无损（对齐关键帧，可能有数秒偏差）', value: 'false' },
                { label: '精确切割（重编码，慢但帧级精确）', value: 'true' },
              ]}
              extra="快速模式直接复制流不重编码；精确模式统一输出 mp4"
            />
            <ProFormDigit
              name="dance_clip_concurrency"
              label="任务并发数"
              placeholder="1"
              min={1}
              max={4}
              extra="同时执行的切片任务数，探测吃 CPU，不宜过大；重启后生效"
            />
            <ProFormSelect
              name="dance_clip_bili_daily_merge"
              label="B站日结多P"
              options={[
                { label: '开启（同一主播同一天合成一条动态）', value: 'true' },
                { label: '关闭（切一条投一条）', value: 'false' },
              ]}
              extra="开启后自动切片先入库，下播或跨天才打包成一条多 P 稿件。抖音不受影响，仍即时逐条发"
            />
            <ProFormText
              name="dance_clip_daily_title_template"
              label="B站日结稿标题"
              placeholder="【{room_name}】%Y年%m月%d日 舞蹈切片"
              extra="日结多P 的稿件标题。占位符同上，时间取切片所属自然日"
            />
            <ProFormText
              name="dance_clip_title_template"
              label="分P / 单条标题模板"
              placeholder="【{room_name}】%Y年%m月%d日 %H时 舞蹈片段{seq}"
              extra="日结开启时作为分 P 标题；关闭时作为单条 B 站稿标题。支持 {room_name}、{room_title}、{seq}，以及 %Y年%m月%d日 %H时 等时间格式（取切片开始时间）"
            />
            <ProFormText
              name="dance_clip_douyin_title_template"
              label="抖音投稿标题模板"
              placeholder="【{room_name}】舞蹈片段{seq}"
              extra="占位符同上；抖音标题上限 30 字，超出自动截断"
            />
          </div>
        </ProCard>

        <ProCard
          title={sectionTitle('平台账号管理', '配置各直播平台的登录凭证')}
          bordered
          headerBordered
          style={{ marginBottom: 16 }}
        >
          <div className={styles.tip}>
            <InfoCircleOutlined />
            <span>
              某些平台需要登录凭证才能获取高质量直播流，请根据需要填写相关信息
            </span>
          </div>
          <Tabs
            items={[
              {
                key: 'douyin',
                label: '抖音',
                children: (
                  <div className={styles.fieldGroup}>
                    <ProFormText
                      name="douyin_cookies"
                      label="抖音Cookie"
                      placeholder="从浏览器复制完整的Cookie字符串"
                      extra="用于获取抖音高质量直播流"
                    />
                  </div>
                ),
              },
              {
                key: 'douyu',
                label: '斗鱼',
                children: (
                  <div className={styles.fieldGroup}>
                    <ProFormText
                      name="douyu_cookie"
                      label="斗鱼Cookie"
                      placeholder="粘贴 www.douyu.com 的 Cookie 字符串或 EditThisCookie JSON 导出"
                      extra="配置有效登录 Cookie 可获取原画等高画质流；自动剔除无关字段防止 403"
                    />
                    <ProFormText
                      name="douyu_ltp0"
                      label="长期续期凭据 LTP0"
                      placeholder="可选：passport.douyu.com 下的 LTP0（完整 JSON 导出已包含时可留空）"
                      extra="配合同一次登录的 dy_did 可每 3 天自动续期斗鱼登录态"
                    />
                    <ProFormText
                      name="douyu_refresh_device_id"
                      label="续期设备标识 dy_did"
                      placeholder="可选：与 LTP0 配套的 dy_did（完整 JSON 导出已包含时可留空）"
                    />
                    <ProFormSelect
                      name="douyu_auto_refresh"
                      label="自动续期 Cookie"
                      options={[
                        { label: '开启（每 3 天自动续期）', value: 'true' },
                        { label: '关闭', value: 'false' },
                      ]}
                    />
                    <ProFormSelect
                      name="douyu_api_mode"
                      label="取流接口策略"
                      options={[
                        { label: '自动（网页端优先，失败回退 App 接口）', value: 'auto' },
                        { label: '仅 App 接口（无需 Cookie，无 5 分钟断流，画质可能受限）', value: 'app' },
                        { label: '仅网页端接口', value: 'web' },
                      ]}
                    />
                    <ProFormSelect
                      name="douyu_rate"
                      label="录制画质"
                      options={[
                        { label: '原画（最高画质）', value: '0' },
                        { label: '蓝光 4M', value: '4' },
                        { label: '超清', value: '3' },
                        { label: '高清', value: '2' },
                      ]}
                    />
                    <ProFormSelect
                      name="douyu_codec"
                      label="视频编码"
                      options={[
                        { label: 'AVC (H.264，推荐)', value: 'AVC' },
                        { label: 'HEVC (H.265)', value: 'HEVC' },
                      ]}
                    />
                    <ProFormSelect
                      name="douyucdn"
                      label="CDN 线路"
                      options={[
                        { label: '自动默认', value: '' },
                        { label: '主线路/网宿 (ws-h5)', value: 'ws-h5' },
                        { label: '腾讯云 (tct-h5)', value: 'tct-h5' },
                        { label: '华为云 (hw-h5)', value: 'hw-h5' },
                        { label: '阿里云 (ali-h5)', value: 'ali-h5' },
                        { label: '火山引擎 (hs-h5)', value: 'hs-h5' },
                      ]}
                    />
                    <ProFormSelect
                      name="douyu_force_hs"
                      label="强制火山直链"
                      options={[
                        { label: '关闭', value: 'false' },
                        { label: '开启（仅 CDN 为 hs-h5 时生效）', value: 'true' },
                      ]}
                    />
                    <Space>
                      <Button
                        type="primary"
                        icon={<QrcodeOutlined />}
                        onClick={openDouyuLoginModal}
                      >
                        扫码登录
                      </Button>
                      <Button
                        loading={douyuTesting}
                        onClick={async () => {
                          const raw = form.getFieldValue('douyu_cookie') || '';
                          if (!String(raw).trim()) {
                            message.warning('请先填写斗鱼 Cookie');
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
                            message.error(e?.message || '斗鱼 Cookie 校验失败');
                          } finally {
                            setDouyuTesting(false);
                          }
                        }}
                      >
                        测试 Cookie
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
                              `续期成功（UID: ${res?.account_id}，更新 ${res?.updated_fields} 个字段）`,
                            );
                          } catch (e: any) {
                            message.error(
                              e?.message || '续期失败，请先保存有效 Cookie 与 LTP0/dy_did',
                            );
                          } finally {
                            setDouyuRefreshing(false);
                          }
                        }}
                      >
                        手动续期
                      </Button>
                    </Space>
                  </div>
                ),
              },
              {
                key: 'afreecatv',
                label: 'SOOP',
                children: (
                  <div className={styles.fieldGroup}>
                    <ProFormText
                      name="afreecatv_username"
                      label="SOOP用户名"
                      placeholder="SOOP账号用户名"
                      extra="SOOP（原AfreecaTV）平台登录用户名"
                    />
                    <ProFormText.Password
                      name="afreecatv_password"
                      label="SOOP密码"
                      placeholder="SOOP账号密码"
                      extra="SOOP（原AfreecaTV）平台登录密码"
                    />
                  </div>
                ),
              },
              {
                key: 'quark',
                label: '夸克网盘',
                children: (
                  <div className={styles.fieldGroup}>
                    <ProFormText
                      name="quark_cookie"
                      label="夸克网盘Cookie"
                      placeholder="从浏览器 pan.quark.cn 复制完整 Cookie 字符串"
                      extra="用于录像上传夸克网盘；Cookie 会自动续期，失效后需重新填写或扫码登录"
                    />
                    <ProFormText
                      name="quark_root_dir"
                      label="夸克网盘根目录"
                      placeholder="留空则上传到网盘根目录下"
                      extra="可选：文件保存到 根目录/video/平台/房间/日期/ 下"
                    />
                    <Button
                      icon={<QrcodeOutlined />}
                      onClick={openQuarkLoginModal}
                    >
                      扫码登录
                    </Button>
                  </div>
                ),
              },
            ]}
          />
        </ProCard>
      </ProForm>
      <Modal
        title="夸克网盘扫码登录"
        open={loginOpen}
        footer={null}
        onCancel={closeQuarkLoginModal}
        destroyOnClose
        width={340}
      >
        <div style={{ textAlign: 'center', padding: '8px 0' }}>
          {loginSession?.qrcode_url ? (
            <QRCode
              value={loginSession.qrcode_url}
              size={200}
              status={
                loginSession.status === 'expired' ||
                loginSession.status === 'failed'
                  ? 'expired'
                  : 'active'
              }
              onRefresh={handleStartQuarkLogin}
            />
          ) : (
            <div
              style={{
                height: 200,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: 'rgba(0,0,0,0.45)',
                fontSize: 13,
              }}
            >
              {loginLoading
                ? '正在获取二维码…'
                : loginSession?.error_message || '正在获取二维码…'}
            </div>
          )}
          <div style={{ marginTop: 12, fontSize: 13, color: 'rgba(0,0,0,0.65)' }}>
            请使用夸克 App 扫码登录
          </div>
          {loginSession ? (
            <div style={{ marginTop: 8 }}>
              <Tag color={loginStatusColor[loginSession.status] || 'default'}>
                {loginStatusText[loginSession.status] || loginSession.status}
              </Tag>
              {loginSession.status === 'failed' &&
              loginSession.error_message ? (
                <div
                  style={{ marginTop: 8, fontSize: 12, color: 'rgba(0,0,0,0.45)' }}
                >
                  {loginSession.error_message}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      </Modal>
      <Modal
        title="斗鱼扫码登录"
        open={douyuLoginOpen}
        footer={null}
        onCancel={closeDouyuLoginModal}
        destroyOnClose
        width={340}
      >
        <div style={{ textAlign: 'center', padding: '8px 0' }}>
          {douyuLoginSession?.qrcode_url ? (
            <QRCode
              value={douyuLoginSession.qrcode_url}
              size={200}
              status={
                douyuLoginSession.status === 'expired' ||
                douyuLoginSession.status === 'failed'
                  ? 'expired'
                  : 'active'
              }
              onRefresh={handleStartDouyuLogin}
            />
          ) : (
            <div
              style={{
                height: 200,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: 'rgba(0,0,0,0.45)',
                fontSize: 13,
              }}
            >
              {douyuLoginLoading
                ? '正在获取二维码…'
                : douyuLoginSession?.error_message || '正在获取二维码…'}
            </div>
          )}
          <div style={{ marginTop: 12, fontSize: 13, color: 'rgba(0,0,0,0.65)' }}>
            请使用斗鱼 App 扫码登录（自动获取 Cookie 与续期凭据）
          </div>
          {douyuLoginSession ? (
            <div style={{ marginTop: 8 }}>
              <Tag
                color={loginStatusColor[douyuLoginSession.status] || 'default'}
              >
                {loginStatusText[douyuLoginSession.status] ||
                  douyuLoginSession.status}
              </Tag>
              {(douyuLoginSession.status === 'failed' ||
                douyuLoginSession.status === 'expired') &&
              douyuLoginSession.error_message ? (
                <div
                  style={{
                    marginTop: 8,
                    fontSize: 12,
                    color: 'rgba(0,0,0,0.45)',
                  }}
                >
                  {douyuLoginSession.error_message}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      </Modal>
    </PageContainer>
  );
};

export default ConfigPage;
