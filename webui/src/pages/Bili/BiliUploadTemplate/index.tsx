import PageHeader from '@/components/PageHeader';
import services from '@/services/luboman';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import {
  DrawerForm,
  ProForm,
  ProFormDateTimePicker,
  ProFormDigit,
  ProFormList,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
} from '@ant-design/pro-components';
import {
  Alert,
  Badge,
  Button,
  Collapse,
  Empty,
  Popconfirm,
  Space,
  Table,
  Tag,
  message,
} from 'antd';
import dayjs from 'dayjs';
import React, { useCallback, useEffect, useState } from 'react';

const {
  listBiliUploadTemplate,
  addBiliUploadTemplate,
  updateBiliUploadTemplate,
  delBiliUploadTemplate,
} = services.BiliUploadTemplate;
const { listBiliAccount } = services.BiliAccount;
const { getBiliArchivePre } = services.System;

const DEFAULT_TID_OPTIONS = [{ label: '电子竞技', value: 171 }];

const LINES_OPTIONS = ['AUTO', 'bda2', 'kodo', 'ws', 'qn', 'cos'].map((v) => ({
  label: v === 'AUTO' ? '自动优选 (AUTO)' : v,
  value: v,
}));

const SWITCH_FIELDS = [
  'dolby',
  'hires',
  'open_elec',
  'no_reprint',
  'up_selection_reply',
  'up_close_reply',
  'up_close_danmu',
] as const;

function toEpochSeconds(val: any): number | undefined {
  if (val == null || val === '') return undefined;
  if (typeof val === 'number') return val;
  const d = dayjs(val);
  return d.isValid() ? Math.floor(d.valueOf() / 1000) : undefined;
}

function normalizeSubmitValues(values: any) {
  const out: Record<string, any> = { ...values };
  SWITCH_FIELDS.forEach((k) => {
    if (out[k] !== undefined) out[k] = out[k] ? 1 : 0;
  });
  out.dtime = toEpochSeconds(values.dtime_picker);
  delete out.dtime_picker;
  return out;
}

const TemplateFormFields: React.FC<{
  accountOptions: { label: string; value: number }[];
  tidOptions: { label: string; value: number }[];
}> = ({ accountOptions, tidOptions }) => (
  <Space direction="vertical" size={14} style={{ width: '100%' }}>
    <ProForm.Group>
      <ProFormText
        name="template_name"
        label="模板名称"
        width="sm"
        placeholder="如：舞蹈切片日结模板"
        rules={[{ required: true, message: '请输入模板名称' }]}
      />
      <ProFormSelect
        name="bili_account_id"
        label="绑定投稿账号"
        width="sm"
        options={accountOptions}
        placeholder="选择 B 站账号"
        rules={[{ required: true, message: '请选择投稿账号' }]}
      />
    </ProForm.Group>
    <ProForm.Group>
      <ProFormSelect
        name="tid"
        label="投稿分区"
        width="sm"
        options={tidOptions}
        placeholder="默认电子竞技"
        fieldProps={{ showSearch: true, optionFilterProp: 'label' }}
      />
      <ProFormSelect
        name="copyright"
        label="版权类型"
        width="sm"
        options={[
          { label: '自制', value: 1 },
          { label: '转载', value: 2 },
        ]}
      />
    </ProForm.Group>
    <ProFormText
      name="title"
      label="稿件标题模板"
      placeholder="{title} 第一视角 %Y-%m-%d {streamer}"
      extra="支持 {title} {streamer} {url} 与 strftime 时间变量"
    />
    <ProFormSelect
      name="tags"
      label="稿件标签"
      mode="tags"
      placeholder="输入标签后回车添加（系统会自动补充「录播Man」）"
      fieldProps={{ tokenSeparators: [',', '，'] }}
    />
    <ProFormTextArea
      name="description"
      label="视频简介"
      fieldProps={{ autoSize: { minRows: 3, maxRows: 6 } }}
    />
    <ProForm.Group>
      <ProFormText name="dynamic" label="粉丝动态文案" width="sm" />
      <ProFormDateTimePicker
        name="dtime_picker"
        label="定时发布时间（可选）"
        width="sm"
        extra="留空即立即发布；定时需距提交大于 2 小时"
      />
    </ProForm.Group>

    <Collapse
      ghost
      style={{
        background: 'var(--lb-bg-elevated)',
        border: '1px solid var(--lb-border-secondary)',
        borderRadius: 8,
      }}
      items={[
        {
          key: 'options',
          label: '互动、画质与传输设置',
          children: (
            <>
              <ProForm.Group>
                <ProFormSwitch name="no_reprint" label="禁止转载声明" />
                <ProFormSwitch name="open_elec" label="开启充电面板" />
                <ProFormSwitch name="dolby" label="杜比音效" />
                <ProFormSwitch name="hires" label="Hi-Res 无损" />
                <ProFormSwitch name="up_selection_reply" label="精选评论" />
                <ProFormSwitch name="up_close_reply" label="关闭评论" />
                <ProFormSwitch name="up_close_danmu" label="关闭弹幕" />
              </ProForm.Group>
              <ProForm.Group>
                <ProFormText
                  name="cover_path"
                  label="默认封面路径（可选）"
                  width="sm"
                  placeholder="服务器图片路径"
                />
                <ProFormDigit
                  name="threads"
                  label="单文件并发数"
                  width="xs"
                  min={1}
                  max={10}
                />
                <ProFormSelect
                  name="lines"
                  label="上传线路"
                  width="sm"
                  options={LINES_OPTIONS}
                />
              </ProForm.Group>
              <ProFormList
                name="credits"
                label="简介 @ 协作用户"
                creatorButtonProps={{ creatorButtonText: '添加 @ 用户' }}
                min={0}
              >
                <ProForm.Group key="credits-group">
                  <ProFormText name="username" label="用户名" width="sm" />
                  <ProFormDigit name="uid" label="UID" width="sm" />
                </ProForm.Group>
              </ProFormList>
            </>
          ),
        },
      ]}
    />
  </Space>
);

const BiliUploadTemplateList: React.FC = () => {
  const [list, setList] = useState<API.BiliUploadTemplateInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<API.BiliUploadTemplateInfo>();

  const [accountOptions, setAccountOptions] = useState<
    { label: string; value: number }[]
  >([]);
  const [tidOptions, setTidOptions] = useState<
    { label: string; value: number }[]
  >(DEFAULT_TID_OPTIONS);
  const [tidFallback, setTidFallback] = useState(false);

  const fetchList = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listBiliUploadTemplate();
      setList(Array.isArray(data) ? data : []);
    } catch {
      setList([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchList();
    listBiliAccount({ skipErrorHandler: true })
      .then((res) => {
        setAccountOptions(
          (res || []).map((a) => ({
            label: a.account_name || `账号 #${a.id}`,
            value: a.id as number,
          })),
        );
      })
      .catch(() => setAccountOptions([]));

    getBiliArchivePre({ skipErrorHandler: true })
      .then((pre) => {
        const typeList = pre?.data?.type_list;
        if (typeList && typeList.length) {
          setTidOptions(
            typeList.map((t) => ({ label: t.typename, value: t.tid })),
          );
          setTidFallback(false);
        } else {
          setTidOptions(DEFAULT_TID_OPTIONS);
          setTidFallback(true);
        }
      })
      .catch(() => {
        setTidOptions(DEFAULT_TID_OPTIONS);
        setTidFallback(true);
      });
  }, [fetchList]);

  const handleDelete = async (id: number) => {
    await delBiliUploadTemplate(id);
    message.success('投稿模板已删除');
    fetchList();
  };

  return (
    <div className="lb-page">
      <PageHeader
        title="B 站投稿模板"
        subtitle="预设分区、标题占位符、标签与上传线路，供直播间自动投稿与手动补投复用"
        extra={
          <>
            <Button icon={<ReloadOutlined />} loading={loading} onClick={fetchList}>
              刷新
            </Button>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => setCreateOpen(true)}
            >
              新建模板
            </Button>
          </>
        }
      />

      {tidFallback ? (
        <Alert
          type="info"
          showIcon
          message="当前使用默认投稿分区列表"
          description="需至少有一个已启用且登录态有效的 B 站账号才能从 B 站拉取全部分区；目前提供默认「电子竞技」分区。"
        />
      ) : null}

      <div className="lb-panel">
        <Table<API.BiliUploadTemplateInfo>
          rowKey="id"
          loading={loading}
          dataSource={list}
          pagination={false}
          size="middle"
          scroll={{ x: 820 }}
          locale={{
            emptyText: (
              <Empty description="暂无 B 站投稿模板">
                <Button
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={() => setCreateOpen(true)}
                >
                  新建投稿模板
                </Button>
              </Empty>
            ),
          }}
          columns={[
            {
              title: '模板名称',
              dataIndex: 'template_name',
              width: 200,
              render: (_, r) => (
                <span style={{ fontWeight: 600, color: 'var(--lb-text)' }}>
                  {r.template_name}
                </span>
              ),
            },
            {
              title: '绑定账号',
              dataIndex: 'bili_account_id',
              width: 140,
              render: (_, r) => {
                if (r.bili_account_id == null) return <span className="lb-muted">-</span>;
                const opt = accountOptions.find(
                  (o) => o.value === r.bili_account_id,
                );
                return <Tag color="blue">{opt ? opt.label : `账号 #${r.bili_account_id}`}</Tag>;
              },
            },
            {
              title: '分区 / 版权',
              width: 150,
              render: (_, r) => {
                const tidOpt = tidOptions.find((o) => o.value === r.tid);
                return (
                  <Space size={6}>
                    <span>{tidOpt ? tidOpt.label : r.tid ?? '-'}</span>
                    <Badge
                      status={r.copyright === 2 ? 'default' : 'success'}
                      text={r.copyright === 2 ? '转载' : '自制'}
                    />
                  </Space>
                );
              },
            },
            {
              title: '标题模板',
              dataIndex: 'title',
              ellipsis: true,
              render: (v) =>
                v ? (
                  <span className="lb-mono" style={{ fontSize: 12 }}>
                    {v}
                  </span>
                ) : (
                  <span className="lb-muted">-</span>
                ),
            },
            {
              title: '线路',
              dataIndex: 'lines',
              width: 90,
              render: (v) => <Tag className="lb-mono">{v || 'AUTO'}</Tag>,
            },
            {
              title: '操作',
              key: 'option',
              width: 118,
              fixed: 'right',
              render: (_, record) => (
                <Space size={10}>
                  <a onClick={() => setEditing(record)}>编辑</a>
                  <Popconfirm
                    title={`删除模板「${record.template_name}」？`}
                    description="删除后已绑定该模板的直播间将不再触发此投稿。"
                    okText="删除"
                    okButtonProps={{ danger: true }}
                    cancelText="取消"
                    onConfirm={() => record.id && handleDelete(record.id)}
                  >
                    <a className="lb-danger-link">删除</a>
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
        />
      </div>

      <DrawerForm
        title="新建 B 站投稿模板"
        width={620}
        open={createOpen}
        onOpenChange={setCreateOpen}
        drawerProps={{ destroyOnClose: true }}
        initialValues={{ copyright: 1, tid: 171, threads: 3, lines: 'AUTO' }}
        onFinish={async (values) => {
          const payload = normalizeSubmitValues(values);
          await addBiliUploadTemplate({
            ...payload,
            copyright: payload.copyright ?? 1,
            tid: payload.tid ?? 171,
          } as API.BiliUploadTemplateInfo);
          message.success('B 站投稿模板已创建');
          fetchList();
          return true;
        }}
      >
        <TemplateFormFields
          accountOptions={accountOptions}
          tidOptions={tidOptions}
        />
      </DrawerForm>

      <DrawerForm
        key={editing?.id ?? 'closed'}
        title={`编辑模板 · ${editing?.template_name || ''}`}
        width={620}
        open={!!editing}
        onOpenChange={(open) => {
          if (!open) setEditing(undefined);
        }}
        drawerProps={{ destroyOnClose: true }}
        initialValues={
          editing
            ? {
                ...editing,
                dolby: editing.dolby === 1,
                hires: editing.hires === 1,
                open_elec: editing.open_elec === 1,
                no_reprint: editing.no_reprint === 1,
                up_selection_reply: editing.up_selection_reply === 1,
                up_close_reply: editing.up_close_reply === 1,
                up_close_danmu: editing.up_close_danmu === 1,
                dtime_picker: editing.dtime
                  ? dayjs(editing.dtime * 1000)
                  : undefined,
              }
            : undefined
        }
        onFinish={async (values) => {
          if (!editing?.id) return false;
          const payload = normalizeSubmitValues(values);
          await updateBiliUploadTemplate({ id: editing.id, ...payload });
          message.success('投稿模板已保存');
          fetchList();
          return true;
        }}
      >
        <TemplateFormFields
          accountOptions={accountOptions}
          tidOptions={tidOptions}
        />
      </DrawerForm>
    </div>
  );
};

export default BiliUploadTemplateList;
