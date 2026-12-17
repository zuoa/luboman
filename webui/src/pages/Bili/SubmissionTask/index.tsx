import PageHeader from '@/components/PageHeader';
import services from '@/services/luboman';
import {
  extractFileName,
  formatDateTime,
  getUploaderMeta,
  isBiliTask,
} from '@/utils/format';
import {
  CloudUploadOutlined,
  FileSearchOutlined,
  FolderOpenOutlined,
  ReloadOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { history, useSearchParams } from '@umijs/max';
import {
  Button,
  Descriptions,
  Drawer,
  Empty,
  Input,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import styles from './index.less';

const { listSubmissionTask, getSubmissionTask, getSubmissionTaskStats } =
  services.SubmissionTask;

const STATUS_OPTIONS = [
  { label: '排队中', value: 'PENDING' },
  { label: '上传中', value: 'RUNNING' },
  { label: '待重试', value: 'RETRYING' },
  { label: '审核中', value: 'REVIEWING' },
  { label: '已发布', value: 'PUBLISHED' },
  { label: '成功', value: 'SUCCESS' },
  { label: '失败', value: 'FAILED' },
];

const SOURCE_OPTIONS = [
  { label: '自动投稿', value: 'AUTO' },
  { label: '文件管理手动', value: 'FILE_MANAGER' },
];

const SOURCE_LABELS: Record<string, string> = {
  AUTO: '自动投稿',
  FILE_MANAGER: '手动投稿',
};

const STATUS_META: Record<string, { text: string; color: string }> = {
  PENDING: { text: '排队中', color: 'default' },
  RUNNING: { text: '上传中', color: 'processing' },
  RETRYING: { text: '待重试', color: 'warning' },
  REVIEWING: { text: '审核中', color: 'warning' },
  PUBLISHED: { text: '已发布', color: 'success' },
  SUCCESS: { text: '成功', color: 'success' },
  FAILED: { text: '失败', color: 'error' },
};

function displayStatusMeta(row: API.SubmissionTaskInfo): {
  text: string;
  color: string;
} {
  if (row.status === 'SUCCESS' && isBiliTask(row)) {
    if (row.publish_status === 'PUBLISHED') {
      return STATUS_META.PUBLISHED;
    }
    return STATUS_META.REVIEWING;
  }
  return (
    STATUS_META[row.status || ''] || {
      text: row.status || '-',
      color: 'default',
    }
  );
}

function formatJson(value: any): string {
  if (value == null) return '';
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function renderStatus(row: API.SubmissionTaskInfo) {
  const meta = displayStatusMeta(row);
  return (
    <Space size={6}>
      <Tag color={meta.color}>{meta.text}</Tag>
      {row.status === 'RETRYING' ? (
        <span className="lb-muted lb-num">
          {row.retry_count || 0}/{row.max_retries || 0}
        </span>
      ) : null}
    </Space>
  );
}

function renderBvid(bvid?: string | null) {
  if (!bvid) return <span className="lb-muted">-</span>;
  return (
    <a
      href={`https://www.bilibili.com/video/${bvid}`}
      target="_blank"
      rel="noopener noreferrer"
      className="lb-mono"
    >
      {bvid}
    </a>
  );
}

const SubmissionTaskList: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();

  const [stats, setStats] = useState<API.SubmissionTaskStats>();
  const [dataSource, setDataSource] = useState<API.SubmissionTaskInfo[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);

  const [statusFilter, setStatusFilter] = useState<string | undefined>(
    () => searchParams.get('status') || undefined,
  );
  const [sourceFilter, setSourceFilter] = useState<string | undefined>();
  const [keyword, setKeyword] = useState('');
  const [appliedKeyword, setAppliedKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detail, setDetail] = useState<API.SubmissionTaskInfo>();

  const fetchStats = useCallback(async () => {
    try {
      setStats(await getSubmissionTaskStats({ skipErrorHandler: true }));
    } catch {
      setStats(undefined);
    }
  }, []);

  const fetchList = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listSubmissionTask({
        page,
        page_size: pageSize,
        status: statusFilter,
        source: sourceFilter,
        keyword: appliedKeyword || undefined,
      });
      setDataSource(res?.list || []);
      setTotal(res?.total || 0);
    } catch {
      setDataSource([]);
      setTotal(0);
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, statusFilter, sourceFilter, appliedKeyword]);

  useEffect(() => {
    fetchStats();
  }, [fetchStats]);

  useEffect(() => {
    fetchList();
  }, [fetchList]);

  // 有进行中的投稿任务时自动每 5s 静默轮询刷新
  const hasActive = (stats?.active || 0) > 0;
  useEffect(() => {
    if (!hasActive) return undefined;
    const timer = window.setInterval(() => {
      fetchStats();
      fetchList();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [hasActive, fetchStats, fetchList]);

  const applyStatusFilter = (nextStatus?: string) => {
    const resolved = statusFilter === nextStatus ? undefined : nextStatus;
    setStatusFilter(resolved);
    setPage(1);
    const next = new URLSearchParams(searchParams);
    if (resolved) {
      next.set('status', resolved);
    } else {
      next.delete('status');
    }
    setSearchParams(next, { replace: true });
  };

  const reload = () => {
    fetchStats();
    fetchList();
  };

  const openDetail = async (row: API.SubmissionTaskInfo) => {
    setDetailOpen(true);
    setDetail(row);
    setDetailLoading(true);
    try {
      setDetail(await getSubmissionTask({ task_id: row.task_id }));
    } finally {
      setDetailLoading(false);
    }
  };

  const statCards = useMemo(
    () => [
      {
        key: 'ALL',
        filter: undefined as string | undefined,
        label: '全部任务',
        value: stats?.total || 0,
        tone: 'default',
      },
      {
        key: 'RUNNING',
        filter: 'RUNNING',
        label: '进行中',
        value: stats?.active || 0,
        tone: 'info',
      },
      {
        key: 'REVIEWING',
        filter: 'REVIEWING',
        label: 'B站审核中',
        value: stats?.reviewing || 0,
        tone: 'warning',
      },
      {
        key: 'PUBLISHED',
        filter: 'PUBLISHED',
        label: '已发布',
        value: stats?.published || 0,
        tone: 'success',
      },
      {
        key: 'FAILED',
        filter: 'FAILED',
        label: '失败',
        value: stats?.by_status?.FAILED || 0,
        tone: 'error',
      },
    ],
    [stats],
  );

  const fileColumns = [
    {
      title: '文件',
      dataIndex: 'video',
      render: (value: string) => (
        <Tooltip title={value}>
          <span className={styles.filePath}>{extractFileName(value)}</span>
        </Tooltip>
      ),
    },
    {
      title: '录像 ID',
      dataIndex: 'id',
      width: 96,
      render: (_: any, row: API.SubmissionTaskFile) => (
        <span className="lb-mono">{row.id || row.record_file_id || '-'}</span>
      ),
    },
  ];

  return (
    <div className="lb-page">
      <PageHeader
        title="投稿与上传任务"
        subtitle="统一追踪 B 站投稿、抖音发布与网盘备份任务的异步进度与审核结果"
        badge={
          hasActive ? (
            <Tag color="processing">自动轮询中 · {stats?.active} 进行中</Tag>
          ) : undefined
        }
        extra={
          <Button icon={<ReloadOutlined />} loading={loading} onClick={reload}>
            刷新
          </Button>
        }
      />

      {/* 5 列自适应可点击统计筛选条（消除旧版 4 列孤行折行 Bug） */}
      <div className={styles.statsBar}>
        {statCards.map((item) => {
          const isSelected =
            item.filter === undefined
              ? !statusFilter
              : statusFilter === item.filter;
          return (
            <button
              key={item.key}
              type="button"
              className={`${styles.statCard} ${
                isSelected ? styles.statCardActive : ''
              } ${styles[`tone_${item.tone}`] || ''}`}
              onClick={() =>
                item.filter === undefined
                  ? applyStatusFilter(undefined)
                  : applyStatusFilter(item.filter)
              }
            >
              <span className={styles.statLabel}>{item.label}</span>
              <span className={`${styles.statValue} lb-num`}>{item.value}</span>
            </button>
          );
        })}
      </div>

      {/* 紧凑单行筛选条 */}
      <div className={styles.filterBar}>
        <Input
          allowClear
          prefix={<SearchOutlined className="lb-muted" />}
          placeholder="搜索任务 ID / 房间 / 模板 / 上传器"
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
          className={styles.searchInput}
        />
        <Select
          allowClear
          placeholder="任务状态"
          value={statusFilter}
          onChange={(v) => {
            setStatusFilter(v);
            setPage(1);
          }}
          options={STATUS_OPTIONS}
          className={styles.filterSelect}
        />
        <Select
          allowClear
          placeholder="触发来源"
          value={sourceFilter}
          onChange={(v) => {
            setSourceFilter(v);
            setPage(1);
          }}
          options={SOURCE_OPTIONS}
          className={styles.filterSelect}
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
        {statusFilter || sourceFilter || appliedKeyword ? (
          <Button
            type="link"
            size="small"
            onClick={() => {
              setStatusFilter(undefined);
              setSourceFilter(undefined);
              setKeyword('');
              setAppliedKeyword('');
              setPage(1);
              setSearchParams({}, { replace: true });
            }}
          >
            重置
          </Button>
        ) : null}
      </div>

      <div className="lb-panel">
        <Table<API.SubmissionTaskInfo>
          rowKey="task_id"
          loading={loading}
          dataSource={dataSource}
          size="middle"
          scroll={{ x: 1020 }}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: true,
            pageSizeOptions: ['20', '50', '100', '200'],
            showTotal: (t) => `共 ${t} 条任务`,
            onChange: (p, ps) => {
              setPage(p);
              setPageSize(ps);
            },
          }}
          columns={[
            {
              title: '状态',
              dataIndex: 'status',
              width: 112,
              render: (_, row) => renderStatus(row),
            },
            {
              title: '房间 / 模板',
              width: 220,
              render: (_, row) => (
                <div className={styles.cellStack}>
                  <span className={styles.cellPrimary}>
                    {row.room_name || <span className="lb-muted">手动投稿</span>}
                  </span>
                  <span className={styles.cellSub}>
                    {row.bili_upload_template_name ||
                      SOURCE_LABELS[row.source] ||
                      row.source}
                  </span>
                </div>
              ),
            },
            {
              title: '目标平台',
              dataIndex: 'platform',
              width: 104,
              render: (_, row) => {
                const up = getUploaderMeta(row.uploader, row.platform);
                return <Tag color={up.color}>{up.label}</Tag>;
              },
            },
            {
              title: '来源',
              dataIndex: 'source',
              width: 96,
              render: (_, row) => (
                <span className="lb-muted">
                  {SOURCE_LABELS[row.source] || row.source || '-'}
                </span>
              ),
            },
            {
              title: 'BV 号',
              dataIndex: 'bvid',
              width: 132,
              render: (_, row) => renderBvid(row.bvid),
            },
            {
              title: '文件数',
              dataIndex: 'file_count',
              width: 78,
              align: 'right',
              render: (_, row) => (
                <span className="lb-num">
                  {row.file_count || row.file_list?.length || 0}
                </span>
              ),
            },
            {
              title: '创建时间',
              dataIndex: 'created_at',
              width: 138,
              render: (_, row) => (
                <Tooltip title={row.created_at || '-'}>
                  <span className="lb-mono lb-muted">
                    {formatDateTime(row.created_at, true)}
                  </span>
                </Tooltip>
              ),
            },
            {
              title: '错误信息',
              dataIndex: 'error_message',
              width: 220,
              ellipsis: true,
              render: (_, row) =>
                row.error_message ? (
                  <Tooltip title={row.error_message}>
                    <span className={styles.errorText}>
                      {row.error_message}
                    </span>
                  </Tooltip>
                ) : (
                  <span className="lb-muted">-</span>
                ),
            },
            {
              title: '操作',
              key: 'option',
              width: 82,
              fixed: 'right',
              render: (_, row) => (
                <a onClick={() => openDetail(row)}>详情</a>
              ),
            },
          ]}
        />
      </div>

      <Drawer
        title="投稿任务详情"
        width={680}
        open={detailOpen}
        destroyOnClose
        onClose={() => setDetailOpen(false)}
        extra={
          detail?.live_room_id != null ? (
            <Button
              size="small"
              icon={<FolderOpenOutlined />}
              onClick={() => {
                setDetailOpen(false);
                history.push(`/recordFile?roomId=${detail.live_room_id}`);
              }}
            >
              查看该房间录像
            </Button>
          ) : null
        }
      >
        {detail ? (
          <Space direction="vertical" size={16} className={styles.detailBody}>
            {detail.error_message ? (
              <div className={styles.errorBlock}>
                <div className={styles.errorBlockTitle}>失败原因</div>
                <div>{detail.error_message}</div>
              </div>
            ) : null}

            <Descriptions
              column={{ xs: 1, sm: 2 }}
              size="small"
              bordered
              items={[
                {
                  key: 'task_id',
                  label: '任务 ID',
                  span: 2,
                  children: (
                    <Typography.Text copyable className="lb-mono">
                      {detail.task_id}
                    </Typography.Text>
                  ),
                },
                {
                  key: 'status',
                  label: '状态',
                  children: renderStatus(detail),
                },
                {
                  key: 'bvid',
                  label: 'BV 号',
                  children: renderBvid(detail.bvid),
                },
                {
                  key: 'uploader',
                  label: '目标平台',
                  children: (() => {
                    const up = getUploaderMeta(detail.uploader, detail.platform);
                    return (
                      <Space size={6}>
                        <Tag color={up.color}>{up.label}</Tag>
                        <span className="lb-muted lb-mono">
                          {detail.uploader || detail.platform}
                        </span>
                      </Space>
                    );
                  })(),
                },
                {
                  key: 'source',
                  label: '触发来源',
                  children: SOURCE_LABELS[detail.source] || detail.source,
                },
                {
                  key: 'room',
                  label: '直播间',
                  children: detail.room_name || '-',
                },
                {
                  key: 'template',
                  label: '投稿模板',
                  children: detail.bili_upload_template_name || '-',
                },
                {
                  key: 'created_at',
                  label: '创建时间',
                  children: (
                    <span className="lb-mono">
                      {formatDateTime(detail.created_at)}
                    </span>
                  ),
                },
                {
                  key: 'finished_at',
                  label: '结束时间',
                  children: (
                    <span className="lb-mono">
                      {formatDateTime(detail.finished_at)}
                    </span>
                  ),
                },
                {
                  key: 'publish_checked_at',
                  label: '过审探测',
                  children: (
                    <span className="lb-mono">
                      {formatDateTime(detail.publish_checked_at)}
                    </span>
                  ),
                },
                {
                  key: 'retry',
                  label: '重试次数',
                  children: (
                    <span className="lb-num">
                      {detail.retry_count || 0} / {detail.max_retries || 0}
                    </span>
                  ),
                },
              ]}
            />

            <div>
              <div className={styles.sectionTitle}>包含文件（{detail.file_list?.length || 0}）</div>
              <Table<API.SubmissionTaskFile>
                rowKey={(row, index) => `${row.video || 'file'}-${index}`}
                size="small"
                pagination={false}
                columns={fileColumns}
                dataSource={detail.file_list || []}
                locale={{
                  emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />,
                }}
              />
            </div>

            {detail.result ? (
              <div>
                <div className={styles.sectionTitle}>
                  <CloudUploadOutlined /> 上传结果 JSON
                </div>
                <pre className={`${styles.jsonBlock} lb-mono`}>
                  {formatJson(detail.result)}
                </pre>
              </div>
            ) : null}

            {detail.metadata ? (
              <div>
                <div className={styles.sectionTitle}>
                  <FileSearchOutlined /> 任务元数据
                </div>
                <pre className={`${styles.jsonBlock} lb-mono`}>
                  {formatJson(detail.metadata)}
                </pre>
              </div>
            ) : null}
          </Space>
        ) : detailLoading ? null : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
        )}
      </Drawer>
    </div>
  );
};

export default SubmissionTaskList;
