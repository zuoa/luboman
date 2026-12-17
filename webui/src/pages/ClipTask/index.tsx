import PageHeader from '@/components/PageHeader';
import services from '@/services/luboman';
import {
  extractFileName,
  formatDateTime,
  formatTimecode,
} from '@/utils/format';
import {
  FolderOpenOutlined,
  ReloadOutlined,
  ScissorOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { history, useSearchParams } from '@umijs/max';
import {
  Button,
  Descriptions,
  Drawer,
  Empty,
  Input,
  Popconfirm,
  Progress,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import styles from './index.less';

const { listClipTask, getClipTask, getClipTaskStats, retryClipTask } =
  services.ClipTask;

const STATUS_OPTIONS = [
  { label: '排队中', value: 'PENDING' },
  { label: '探测中', value: 'RUNNING' },
  { label: '成功', value: 'SUCCESS' },
  { label: '失败', value: 'FAILED' },
];

const STATUS_META: Record<string, { text: string; color: string }> = {
  PENDING: { text: '排队中', color: 'default' },
  RUNNING: { text: '探测中', color: 'processing' },
  SUCCESS: { text: '成功', color: 'success' },
  FAILED: { text: '失败', color: 'error' },
};

function formatJson(value: any): string {
  if (value == null) return '';
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function renderStatus(row: API.ClipTaskInfo) {
  const meta = STATUS_META[row.status || ''] || {
    text: row.status || '-',
    color: 'default',
  };
  return <Tag color={meta.color}>{meta.text}</Tag>;
}

const ClipTaskList: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();

  const [stats, setStats] = useState<API.ClipTaskStats>();
  const [dataSource, setDataSource] = useState<API.ClipTaskInfo[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);

  const [statusFilter, setStatusFilter] = useState<string | undefined>(
    () => searchParams.get('status') || undefined,
  );
  const [keyword, setKeyword] = useState('');
  const [appliedKeyword, setAppliedKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detail, setDetail] = useState<API.ClipTaskInfo>();

  const fetchStats = useCallback(async () => {
    try {
      setStats(await getClipTaskStats({ skipErrorHandler: true }));
    } catch {
      setStats(undefined);
    }
  }, []);

  const fetchList = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listClipTask({
        page,
        page_size: pageSize,
        status: statusFilter,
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
  }, [page, pageSize, statusFilter, appliedKeyword]);

  useEffect(() => {
    fetchStats();
  }, [fetchStats]);

  useEffect(() => {
    fetchList();
  }, [fetchList]);

  const hasActive = (stats?.active || 0) > 0;
  useEffect(() => {
    if (!hasActive) return undefined;
    const timer = window.setInterval(() => {
      fetchStats();
      fetchList();
    }, 4000);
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

  const retryTask = async (row: API.ClipTaskInfo) => {
    try {
      await retryClipTask({ task_id: row.task_id });
      message.success('已重新排队执行');
      reload();
    } catch {
      // 统一错误层已弹 toast
    }
  };

  const openDetail = async (row: API.ClipTaskInfo) => {
    setDetailOpen(true);
    setDetail(row);
    setDetailLoading(true);
    try {
      setDetail(await getClipTask({ task_id: row.task_id }));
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
        label: '探测中',
        value: stats?.active || 0,
        tone: 'info',
      },
      {
        key: 'SUCCESS',
        filter: 'SUCCESS',
        label: '成功',
        value: stats?.by_status?.SUCCESS || 0,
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

  const intervalColumns = [
    {
      title: '来源录像',
      dataIndex: 'video',
      render: (value: string, row: API.ClipTaskFileIntervals) => (
        <Tooltip title={value}>
          <span className={styles.filePath}>
            {value ? extractFileName(value) : `录像 #${row.record_file_id}`}
          </span>
        </Tooltip>
      ),
    },
    {
      title: '检出舞蹈区间',
      dataIndex: 'intervals',
      width: 280,
      render: (_: any, row: API.ClipTaskFileIntervals) => {
        if (row.error) {
          return <span className={styles.errorText}>{row.error}</span>;
        }
        if (!row.intervals?.length) {
          return <span className="lb-muted">未检出三分屏片段</span>;
        }
        return (
          <Space size={4} wrap>
            {row.intervals.map(([start, end], index) => (
              <Tag key={index} color="purple" className="lb-mono">
                {formatTimecode(start)} - {formatTimecode(end)}
              </Tag>
            ))}
          </Space>
        );
      },
    },
  ];

  return (
    <div className="lb-page">
      <PageHeader
        title="舞蹈切片任务"
        subtitle="自动与手动三分屏舞蹈画面识别、切片产出与失败重试队列"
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

      <div className={styles.filterBar}>
        <Input
          allowClear
          prefix={<SearchOutlined className="lb-muted" />}
          placeholder="搜索任务 ID / 直播间名称"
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
        {statusFilter || appliedKeyword ? (
          <Button
            type="link"
            size="small"
            onClick={() => {
              setStatusFilter(undefined);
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
        <Table<API.ClipTaskInfo>
          rowKey="task_id"
          loading={loading}
          dataSource={dataSource}
          size="middle"
          scroll={{ x: 960 }}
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
              width: 92,
              render: (_, row) => renderStatus(row),
            },
            {
              title: '直播间 / 任务 ID',
              width: 220,
              render: (_, row) => (
                <div className={styles.cellStack}>
                  <span className={styles.cellPrimary}>
                    {row.room_name || <span className="lb-muted">手动探测</span>}
                  </span>
                  <Typography.Text
                    copyable={{ text: row.task_id }}
                    className={`${styles.cellSub} lb-mono`}
                  >
                    {row.task_id}
                  </Typography.Text>
                </div>
              ),
            },
            {
              title: '触发',
              dataIndex: 'source',
              width: 76,
              render: (_, row) =>
                row.source === 'AUTO' ? (
                  <Tag color="purple">自动</Tag>
                ) : (
                  <Tag>手动</Tag>
                ),
            },
            {
              title: '探测进度',
              dataIndex: 'progress',
              width: 148,
              render: (_, row) => (
                <Progress
                  percent={row.progress || 0}
                  size="small"
                  status={
                    row.status === 'FAILED'
                      ? 'exception'
                      : row.status === 'SUCCESS'
                        ? 'success'
                        : 'active'
                  }
                />
              ),
            },
            {
              title: '来源 / 产出',
              width: 108,
              render: (_, row) => (
                <span className="lb-num">
                  {row.record_file_count || 0} 源 →{' '}
                  <strong>{row.clip_count || 0}</strong> 片
                </span>
              ),
            },
            {
              title: '创建时间',
              dataIndex: 'created_at',
              width: 132,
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
              width: 200,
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
              width: 144,
              fixed: 'right',
              render: (_, row) => (
                <Space size={10}>
                  <a onClick={() => openDetail(row)}>详情</a>
                  {row.status === 'SUCCESS' &&
                  (row.clip_count || 0) > 0 &&
                  row.live_room_id != null ? (
                    <a
                      onClick={() =>
                        history.push(`/recordFile?roomId=${row.live_room_id}`)
                      }
                    >
                      切片
                    </a>
                  ) : null}
                  {row.status === 'FAILED' ? (
                    <Popconfirm
                      title="重新排队执行该切片任务？"
                      okText="重试"
                      cancelText="取消"
                      onConfirm={() => retryTask(row)}
                    >
                      <a>重试</a>
                    </Popconfirm>
                  ) : null}
                </Space>
              ),
            },
          ]}
        />
      </div>

      <Drawer
        title="切片任务详情"
        width={700}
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
              <div className={styles.errorBlock}>{detail.error_message}</div>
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
                  key: 'room',
                  label: '直播间',
                  children: detail.room_name || '-',
                },
                {
                  key: 'record_file_count',
                  label: '来源文件数',
                  children: (
                    <span className="lb-num">{detail.record_file_count || 0}</span>
                  ),
                },
                {
                  key: 'clip_count',
                  label: '产出切片数',
                  children: (
                    <span className="lb-num">{detail.clip_count || 0}</span>
                  ),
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
              ]}
            />

            <div>
              <div className={styles.sectionTitle}>
                <ScissorOutlined /> 探测区间
              </div>
              <Table<API.ClipTaskFileIntervals>
                rowKey={(row, index) =>
                  `${row.record_file_id || 'file'}-${index}`
                }
                size="small"
                pagination={false}
                columns={intervalColumns}
                dataSource={detail.intervals || []}
                locale={{
                  emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />,
                }}
              />
            </div>

            {detail.params ? (
              <div>
                <div className={styles.sectionTitle}>探测参数</div>
                <pre className={`${styles.jsonBlock} lb-mono`}>
                  {formatJson(detail.params)}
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

export default ClipTaskList;
