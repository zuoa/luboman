import PageHeader from '@/components/PageHeader';
import services from '@/services/luboman';
import {
  formatRelative,
  getPlatformMeta,
  getUploaderMeta,
  isBiliTask,
  proxyImg,
} from '@/utils/format';
import {
  AlertOutlined,
  ArrowRightOutlined,
  CheckCircleOutlined,
  CloudUploadOutlined,
  EditOutlined,
  ExportOutlined,
  FolderOpenOutlined,
  PlusOutlined,
  ReloadOutlined,
  ScissorOutlined,
  VideoCameraOutlined,
} from '@ant-design/icons';
import { history } from '@umijs/max';
import {
  Avatar,
  Button,
  Empty,
  Segmented,
  Skeleton,
  Space,
  Tag,
  Tooltip,
} from 'antd';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import defaultRoomImg from '../../assets/default.jpg';
import styles from './index.less';

const { listLiveRoom } = services.LiveRoom;
const { getSubmissionTaskStats, listSubmissionTask } = services.SubmissionTask;
const { getClipTaskStats, listClipTask } = services.ClipTask;

type RoomTab = 'all' | 'live' | 'offline';

const POLL_INTERVAL = 15000;

const HomePage: React.FC = () => {
  const [rooms, setRooms] = useState<API.LiveRoomInfo[]>([]);
  const [subStats, setSubStats] = useState<API.SubmissionTaskStats>();
  const [clipStats, setClipStats] = useState<API.ClipTaskStats>();
  const [recentSubs, setRecentSubs] = useState<API.SubmissionTaskInfo[]>([]);
  const [failedSubs, setFailedSubs] = useState<API.SubmissionTaskInfo[]>([]);
  const [failedClips, setFailedClips] = useState<API.ClipTaskInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [roomTab, setRoomTab] = useState<RoomTab>('all');

  const fetchAll = useCallback(async (silent = false) => {
    if (silent) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    try {
      const [
        roomRes,
        subStatRes,
        clipStatRes,
        recentSubRes,
        failedSubRes,
        failedClipRes,
      ] = await Promise.allSettled([
        listLiveRoom({ skipErrorHandler: silent }),
        getSubmissionTaskStats({ skipErrorHandler: true }),
        getClipTaskStats({ skipErrorHandler: true }),
        listSubmissionTask({ page: 1, page_size: 5 }, { skipErrorHandler: true }),
        listSubmissionTask(
          { page: 1, page_size: 4, status: 'FAILED' },
          { skipErrorHandler: true },
        ),
        listClipTask(
          { page: 1, page_size: 4, status: 'FAILED' },
          { skipErrorHandler: true },
        ),
      ]);

      if (roomRes.status === 'fulfilled') {
        setRooms(Array.isArray(roomRes.value) ? roomRes.value : []);
      }
      if (subStatRes.status === 'fulfilled') setSubStats(subStatRes.value);
      if (clipStatRes.status === 'fulfilled') setClipStats(clipStatRes.value);
      if (recentSubRes.status === 'fulfilled') {
        setRecentSubs(recentSubRes.value?.list || []);
      }
      if (failedSubRes.status === 'fulfilled') {
        setFailedSubs(failedSubRes.value?.list || []);
      }
      if (failedClipRes.status === 'fulfilled') {
        setFailedClips(failedClipRes.value?.list || []);
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    fetchAll(false);
    const timer = window.setInterval(() => fetchAll(true), POLL_INTERVAL);
    return () => window.clearInterval(timer);
  }, [fetchAll]);

  const metrics = useMemo(() => {
    const live = rooms.filter((r) => r.live_state === 1).length;
    const recording = rooms.filter((r) => r.status === 'WORKING').length;
    const activeRooms = rooms.filter((r) => r.active_state === 1).length;
    const clipActive = clipStats?.active || 0;
    const clipFailed = clipStats?.by_status?.FAILED || 0;
    const subActive = subStats?.active || 0;
    const subReviewing = subStats?.reviewing || 0;
    const subFailed = subStats?.by_status?.FAILED || 0;
    const totalFailed = subFailed + clipFailed;
    return {
      live,
      recording,
      activeRooms,
      totalRooms: rooms.length,
      clipActive,
      clipFailed,
      subActive,
      subReviewing,
      subFailed,
      totalFailed,
    };
  }, [rooms, subStats, clipStats]);

  // 排序：录制中 > 直播中 > 已激活待机 > 未激活
  const sortedRooms = useMemo(() => {
    const rank = (r: API.LiveRoomInfo) => {
      if (r.status === 'WORKING') return 0;
      if (r.live_state === 1) return 1;
      if (r.active_state === 1) return 2;
      return 3;
    };
    const filtered = rooms.filter((r) => {
      if (roomTab === 'live') return r.live_state === 1;
      if (roomTab === 'offline') return r.live_state !== 1;
      return true;
    });
    return [...filtered].sort((a, b) => rank(a) - rank(b));
  }, [rooms, roomTab]);

  const liveBadge =
    metrics.recording > 0 ? (
      <span className={styles.tallyLive}>
        <span className={styles.tallyDot} />
        <span className="lb-num">{metrics.recording} 路录制中</span>
      </span>
    ) : (
      <span className={styles.tallyIdle}>
        <span className={styles.tallyDotIdle} />
        待命值守中
      </span>
    );

  return (
    <div className="lb-page">
      <PageHeader
        title="导播总览"
        subtitle="实时掌握直播录制、舞蹈切片与多平台分发管线状态"
        badge={liveBadge}
        extra={
          <>
            <Button
              icon={<ReloadOutlined spin={refreshing} />}
              onClick={() => fetchAll(true)}
            >
              刷新
            </Button>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => history.push('/liveRoom?create=1')}
            >
              添加直播间
            </Button>
          </>
        }
      />

      {/* 签名交互元素：广电管线状态带（每个节点均可一键直达过滤视图） */}
      <section className={styles.pipelineGrid} aria-label="管线核心指标">
        <button
          type="button"
          className={styles.pipelineNode}
          onClick={() => history.push('/liveRoom?filter=live')}
        >
          <div className={styles.nodeTop}>
            <span className={`${styles.nodeIcon} ${styles.iconLive}`}>
              <VideoCameraOutlined />
            </span>
            <span className={styles.nodeLabel}>直播 / 录制</span>
            <ArrowRightOutlined className={styles.nodeArrow} />
          </div>
          <div className={`${styles.nodeValueRow} lb-num`}>
            <span className={styles.nodePrimary}>{metrics.recording}</span>
            <span className={styles.nodeUnit}>录制中</span>
            <span className={styles.nodeSub}>
              {metrics.live} 直播中 · 共 {metrics.totalRooms} 间
            </span>
          </div>
        </button>

        <button
          type="button"
          className={styles.pipelineNode}
          onClick={() => history.push('/tasks/clips')}
        >
          <div className={styles.nodeTop}>
            <span className={`${styles.nodeIcon} ${styles.iconClip}`}>
              <ScissorOutlined />
            </span>
            <span className={styles.nodeLabel}>舞蹈切片</span>
            <ArrowRightOutlined className={styles.nodeArrow} />
          </div>
          <div className={`${styles.nodeValueRow} lb-num`}>
            <span className={styles.nodePrimary}>{metrics.clipActive}</span>
            <span className={styles.nodeUnit}>探测中</span>
            <span className={styles.nodeSub}>
              累计 {clipStats?.total || 0} 次 · 成功{' '}
              {clipStats?.by_status?.SUCCESS || 0}
            </span>
          </div>
        </button>

        <button
          type="button"
          className={styles.pipelineNode}
          onClick={() => history.push('/tasks/submissions')}
        >
          <div className={styles.nodeTop}>
            <span className={`${styles.nodeIcon} ${styles.iconUpload}`}>
              <CloudUploadOutlined />
            </span>
            <span className={styles.nodeLabel}>投稿与上传</span>
            <ArrowRightOutlined className={styles.nodeArrow} />
          </div>
          <div className={`${styles.nodeValueRow} lb-num`}>
            <span className={styles.nodePrimary}>{metrics.subActive}</span>
            <span className={styles.nodeUnit}>进行中</span>
            <span className={styles.nodeSub}>
              {metrics.subReviewing} 审核中 · {subStats?.published || 0} 已发布
            </span>
          </div>
        </button>

        <button
          type="button"
          className={`${styles.pipelineNode} ${
            metrics.totalFailed > 0 ? styles.nodeAlert : styles.nodeHealthy
          }`}
          onClick={() =>
            history.push(
              metrics.subFailed > 0
                ? '/tasks/submissions?status=FAILED'
                : metrics.clipFailed > 0
                  ? '/tasks/clips?status=FAILED'
                  : '/tasks/submissions',
            )
          }
        >
          <div className={styles.nodeTop}>
            <span
              className={`${styles.nodeIcon} ${
                metrics.totalFailed > 0 ? styles.iconError : styles.iconSuccess
              }`}
            >
              {metrics.totalFailed > 0 ? (
                <AlertOutlined />
              ) : (
                <CheckCircleOutlined />
              )}
            </span>
            <span className={styles.nodeLabel}>异常待处理</span>
            <ArrowRightOutlined className={styles.nodeArrow} />
          </div>
          <div className={`${styles.nodeValueRow} lb-num`}>
            <span
              className={styles.nodePrimary}
              style={{
                color:
                  metrics.totalFailed > 0
                    ? 'var(--lb-error)'
                    : 'var(--lb-success)',
              }}
            >
              {metrics.totalFailed}
            </span>
            <span className={styles.nodeUnit}>
              {metrics.totalFailed > 0 ? '项失败' : '全部正常'}
            </span>
            <span className={styles.nodeSub}>
              投稿 {metrics.subFailed} · 切片 {metrics.clipFailed}
            </span>
          </div>
        </button>
      </section>

      {/* 主体分栏：左侧监看墙 + 右侧异常/任务动态 */}
      <div className={styles.workspaceGrid}>
        <section className={styles.monitorSection}>
          <div className={styles.sectionHeader}>
            <div className={styles.sectionTitleGroup}>
              <h2 className={styles.sectionTitle}>监看画面墙</h2>
              <span className={`${styles.sectionCount} lb-num`}>
                已激活 {metrics.activeRooms}/{metrics.totalRooms}
              </span>
            </div>
            <Space size={8} wrap>
              <Segmented
                size="small"
                value={roomTab}
                onChange={(v) => setRoomTab(v as RoomTab)}
                options={[
                  { label: `全部 (${rooms.length})`, value: 'all' },
                  { label: `直播中 (${metrics.live})`, value: 'live' },
                  {
                    label: `未开播 (${rooms.length - metrics.live})`,
                    value: 'offline',
                  },
                ]}
              />
              <Button
                type="link"
                size="small"
                onClick={() => history.push('/liveRoom')}
              >
                全部管理
              </Button>
            </Space>
          </div>

          {loading ? (
            <div className={styles.roomGrid}>
              {[1, 2, 3, 4].map((n) => (
                <div key={n} className={styles.roomCard}>
                  <div className={styles.skeletonCover} />
                  <div className={styles.roomBody}>
                    <Skeleton active paragraph={{ rows: 2 }} title={false} />
                  </div>
                </div>
              ))}
            </div>
          ) : !sortedRooms.length ? (
            <div className={styles.emptyPanel}>
              <Empty
                description={
                  rooms.length
                    ? '当前筛选条件下无直播间'
                    : '还没有添加监控的直播间'
                }
              >
                {!rooms.length ? (
                  <Button
                    type="primary"
                    icon={<PlusOutlined />}
                    onClick={() => history.push('/liveRoom?create=1')}
                  >
                    添加第一个直播间
                  </Button>
                ) : null}
              </Empty>
            </div>
          ) : (
            <div className={styles.roomGrid}>
              {sortedRooms.map((room, index) => {
                const isLive = room.live_state === 1;
                const isRecording = room.status === 'WORKING';
                const isActive = room.active_state === 1;
                const platform = getPlatformMeta(room.room_platform);
                const coverUrl = proxyImg(room.room_cover_url, 480, 270);
                const avatarUrl = proxyImg(room.room_owner_avatar, 80, 80);

                return (
                  <article
                    key={room.id ?? `room-${index}`}
                    className={`${styles.roomCard} ${
                      isLive ? styles.roomCardLive : ''
                    } ${!isActive ? styles.roomCardMuted : ''}`}
                  >
                    <div className={styles.coverBox}>
                      <img
                        src={coverUrl || defaultRoomImg}
                        alt={room.room_name || '直播间封面'}
                        className={styles.coverImg}
                        style={{ opacity: isLive ? 1 : 0.42 }}
                        onError={(e) => {
                          e.currentTarget.onerror = null;
                          e.currentTarget.src = defaultRoomImg;
                        }}
                      />
                      <div className={styles.coverOverlayTop}>
                        <span
                          className={`${styles.statusPill} ${
                            isLive ? styles.pillLive : styles.pillOffline
                          }`}
                        >
                          {isLive ? 'LIVE' : '未开播'}
                        </span>
                        <span className={styles.platformPill}>
                          {platform.label}
                        </span>
                      </div>
                      <div className={styles.coverOverlayBottom}>
                        {isRecording ? (
                          <span className={styles.recPill}>
                            <span className={styles.recDot} />
                            REC 录制中
                          </span>
                        ) : !isActive ? (
                          <span className={styles.pausedPill}>已停用监控</span>
                        ) : (
                          <span />
                        )}
                        {room.auto_dance_clip === 1 ? (
                          <span className={styles.clipPill}>自动切片</span>
                        ) : null}
                      </div>
                    </div>

                    <div className={styles.roomBody}>
                      <div className={styles.streamerRow}>
                        <Avatar
                          src={avatarUrl || undefined}
                          size={34}
                          className={styles.avatar}
                        >
                          {(room.room_name || '?').slice(0, 1)}
                        </Avatar>
                        <div className={styles.streamerMeta}>
                          <div className={styles.nameRow}>
                            <span
                              className={styles.roomName}
                              title={room.room_name || room.room_url}
                            >
                              {room.room_name || room.room_url}
                            </span>
                            {room.bili_upower_enabled === 1 ? (
                              <Tag color="gold" className={styles.miniTag}>
                                充电
                              </Tag>
                            ) : null}
                          </div>
                          <div
                            className={styles.roomTitle}
                            title={room.room_title || ''}
                          >
                            {room.room_title || '暂无直播标题'}
                          </div>
                          <div className={`${styles.roomTime} lb-num`}>
                            {isLive
                              ? '当前正在直播'
                              : room.last_living_time
                                ? `上次开播 · ${formatRelative(room.last_living_time)}`
                                : '尚无开播记录'}
                          </div>
                        </div>
                      </div>

                      <div className={styles.cardFooter}>
                        <Button
                          size="small"
                          type="text"
                          icon={<FolderOpenOutlined />}
                          disabled={room.id == null}
                          onClick={() =>
                            room.id != null &&
                            history.push(`/recordFile?roomId=${room.id}`)
                          }
                        >
                          录像
                        </Button>
                        <Button
                          size="small"
                          type="text"
                          icon={<EditOutlined />}
                          disabled={room.id == null}
                          onClick={() =>
                            room.id != null &&
                            history.push(`/liveRoom?editId=${room.id}`)
                          }
                        >
                          配置
                        </Button>
                        <Tooltip title="打开原平台直播间">
                          <Button
                            size="small"
                            type="text"
                            icon={<ExportOutlined />}
                            href={room.room_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            aria-label={`打开 ${room.room_name || '直播间'} 原链接`}
                          />
                        </Tooltip>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        {/* 右侧运营侧栏：异常告警 + 最近分发动态 */}
        <aside className={styles.sideColumn}>
          <div className={styles.sidePanel}>
            <div className={styles.panelHeader}>
              <h2 className={styles.sectionTitle}>待处理异常</h2>
              {metrics.totalFailed > 0 ? (
                <Tag color="error" className="lb-num">
                  {metrics.totalFailed}
                </Tag>
              ) : (
                <Tag color="success">健康</Tag>
              )}
            </div>

            {failedSubs.length === 0 && failedClips.length === 0 ? (
              <div className={styles.calmState}>
                <CheckCircleOutlined className={styles.calmIcon} />
                <div>
                  <div className={styles.calmTitle}>管线运行平稳</div>
                  <div className={styles.calmDesc}>
                    当前没有失败的投稿或切片任务
                  </div>
                </div>
              </div>
            ) : (
              <div className={styles.alertList}>
                {failedSubs.map((task) => {
                  const up = getUploaderMeta(task.uploader, task.platform);
                  const isDouyinCookieErr =
                    up.channel === 'douyin' &&
                    (task.error_message || '').includes('Cookie');
                  return (
                    <div key={task.task_id} className={styles.alertItem}>
                      <div className={styles.alertHead}>
                        <Space size={6}>
                          <Tag color="error">投稿失败</Tag>
                          <Tag color={up.color}>{up.label}</Tag>
                        </Space>
                        <span className={`${styles.alertRoom}`}>
                          {task.room_name || '手动投稿'}
                        </span>
                      </div>
                      <div
                        className={styles.alertMsg}
                        title={task.error_message || ''}
                      >
                        {task.error_message || '上传异常，请查看任务详情'}
                      </div>
                      <div className={styles.alertActions}>
                        <Button
                          size="small"
                          type="link"
                          onClick={() =>
                            history.push('/tasks/submissions?status=FAILED')
                          }
                        >
                          排查任务
                        </Button>
                        {isDouyinCookieErr ? (
                          <Button
                            size="small"
                            type="link"
                            onClick={() =>
                              history.push('/publish/douyin-account')
                            }
                          >
                            重新扫码
                          </Button>
                        ) : null}
                      </div>
                    </div>
                  );
                })}
                {failedClips.map((task) => (
                  <div key={task.task_id} className={styles.alertItem}>
                    <div className={styles.alertHead}>
                      <Tag color="error">切片失败</Tag>
                      <span className={styles.alertRoom}>
                        {task.room_name || '手动探测'}
                      </span>
                    </div>
                    <div
                      className={styles.alertMsg}
                      title={task.error_message || ''}
                    >
                      {task.error_message || '切片执行异常'}
                    </div>
                    <div className={styles.alertActions}>
                      <Button
                        size="small"
                        type="link"
                        onClick={() =>
                          history.push('/tasks/clips?status=FAILED')
                        }
                      >
                        前往重试
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className={styles.sidePanel}>
            <div className={styles.panelHeader}>
              <h2 className={styles.sectionTitle}>最近投稿动态</h2>
              <Button
                type="link"
                size="small"
                onClick={() => history.push('/tasks/submissions')}
              >
                全部任务
              </Button>
            </div>
            {!recentSubs.length ? (
              <div className={styles.emptySmall}>暂无近期投稿记录</div>
            ) : (
              <div className={styles.feedList}>
                {recentSubs.map((task) => {
                  const up = getUploaderMeta(task.uploader, task.platform);
                  const statusLabel =
                    task.status === 'SUCCESS' && isBiliTask(task)
                      ? task.publish_status === 'PUBLISHED'
                        ? { text: '已发布', color: 'success' }
                        : { text: '审核中', color: 'warning' }
                      : task.status === 'RUNNING'
                        ? { text: '上传中', color: 'processing' }
                        : task.status === 'FAILED'
                          ? { text: '失败', color: 'error' }
                          : task.status === 'SUCCESS'
                            ? { text: '已完成', color: 'success' }
                            : { text: '排队中', color: 'default' };
                  return (
                    <div key={task.task_id} className={styles.feedItem}>
                      <div className={styles.feedTop}>
                        <span className={styles.feedTitle}>
                          {task.room_name || '手动投稿'}
                          {task.bili_upload_template_name
                            ? ` · ${task.bili_upload_template_name}`
                            : ''}
                        </span>
                        <Tag color={statusLabel.color}>{statusLabel.text}</Tag>
                      </div>
                      <div className={styles.feedMeta}>
                        <Space size={6}>
                          <Tag color={up.color} className={styles.miniTag}>
                            {up.label}
                          </Tag>
                          <span className="lb-num">
                            {task.file_count || 0} 个文件
                          </span>
                        </Space>
                        {task.bvid ? (
                          <a
                            href={`https://www.bilibili.com/video/${task.bvid}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="lb-mono"
                          >
                            {task.bvid}
                          </a>
                        ) : (
                          <span className="lb-muted">
                            {formatRelative(task.created_at)}
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
};

export default HomePage;
