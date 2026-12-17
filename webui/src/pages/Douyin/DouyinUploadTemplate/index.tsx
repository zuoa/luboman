import PageHeader from '@/components/PageHeader';
import services from '@/services/luboman';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import {
  DrawerForm,
  ProForm,
  ProFormDateTimePicker,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
} from '@ant-design/pro-components';
import {
  Alert,
  Badge,
  Button,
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
  listDouyinUploadTemplate,
  addDouyinUploadTemplate,
  updateDouyinUploadTemplate,
  delDouyinUploadTemplate,
} = services.DouyinUploadTemplate;
const { listDouyinAccount } = services.DouyinAccount;

function toEpochSeconds(val: any): number | undefined {
  if (val == null || val === '') return undefined;
  if (typeof val === 'number') return val;
  const d = dayjs(val);
  return d.isValid() ? Math.floor(d.valueOf() / 1000) : undefined;
}

const TemplateFormFields: React.FC<{
  accountOptions: { label: string; value: number }[];
}> = ({ accountOptions }) => (
  <Space direction="vertical" size={12} style={{ width: '100%' }}>
    <ProForm.Group>
      <ProFormText
        name="template_name"
        label="模板名称"
        width="sm"
        placeholder="如：竖屏热舞直出"
        rules={[{ required: true, message: '请输入模板名称' }]}
      />
      <ProFormSelect
        name="douyin_account_id"
        label="绑定抖音账号"
        width="sm"
        options={accountOptions}
        placeholder="选择抖音账号"
        rules={[{ required: true, message: '请选择抖音账号' }]}
      />
    </ProForm.Group>
    <ProFormText
      name="title"
      label="作品标题模板"
      placeholder="【{room_name}】舞蹈片段{seq}"
      extra="支持 {room_name} {room_title} 等变量与 strftime；抖音标题上限 30 字，超出自动截断"
    />
    <ProFormSelect
      name="tags"
      label="话题标签"
      mode="tags"
      placeholder="输入话题名后回车添加（无需输入 # 号）"
      fieldProps={{ tokenSeparators: [',', '，'] }}
    />
    <ProFormTextArea
      name="description"
      label="作品描述"
      fieldProps={{ autoSize: { minRows: 3, maxRows: 6 } }}
    />
    <ProForm.Group>
      <ProFormText
        name="cover_path"
        label="自定义封面路径（可选）"
        width="sm"
        placeholder="服务器图片路径"
      />
      <ProFormDateTimePicker
        name="dtime_picker"
        label="定时发布时间（可选）"
        width="sm"
        extra="需距提交 2 小时~7 天内，越界自动改为立即发布"
      />
    </ProForm.Group>
    <ProFormSwitch
      name="vertical_crop"
      label="舞蹈切片自动裁 9:16 竖屏（1080×1920）"
      extra="开启后自动裁剪三分屏中栏并转为竖屏，仅对切片生效"
    />
  </Space>
);

const DouyinUploadTemplateList: React.FC = () => {
  const [list, setList] = useState<API.DouyinUploadTemplateInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<API.DouyinUploadTemplateInfo>();
  const [accountOptions, setAccountOptions] = useState<
    { label: string; value: number }[]
  >([]);

  const fetchList = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listDouyinUploadTemplate();
      setList(Array.isArray(data) ? data : []);
    } catch {
      setList([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchList();
    listDouyinAccount({ skipErrorHandler: true })
      .then((res) => {
        setAccountOptions(
          (res || []).map((a) => ({
            label: a.account_name || `账号 #${a.id}`,
            value: a.id as number,
          })),
        );
      })
      .catch(() => setAccountOptions([]));
  }, [fetchList]);

  const handleDelete = async (id: number) => {
    await delDouyinUploadTemplate(id);
    message.success('抖音投稿模板已删除');
    fetchList();
  };

  return (
    <div className="lb-page">
      <PageHeader
        title="抖音投稿模板"
        subtitle="配置切片分发到抖音的标题、话题、定时发布与竖屏裁剪策略"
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

      <Alert
        type="warning"
        showIcon
        message="抖音平台风控与查重提醒"
        description="同一切片投稿到多个抖音账号极易被判搬运/限流，建议每个直播间只绑定一个抖音模板；如需多号分发请错开标题与定时发布时间。"
      />

      <div className="lb-panel">
        <Table<API.DouyinUploadTemplateInfo>
          rowKey="id"
          loading={loading}
          dataSource={list}
          pagination={false}
          size="middle"
          scroll={{ x: 760 }}
          locale={{
            emptyText: (
              <Empty description="暂无抖音投稿模板">
                <Button
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={() => setCreateOpen(true)}
                >
                  新建抖音模板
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
              dataIndex: 'douyin_account_id',
              width: 160,
              render: (_, r) => {
                if (r.douyin_account_id == null) {
                  return <span className="lb-muted">-</span>;
                }
                const opt = accountOptions.find(
                  (o) => o.value === r.douyin_account_id,
                );
                return (
                  <Tag color="magenta">
                    {opt ? opt.label : `账号 #${r.douyin_account_id}`}
                  </Tag>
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
              title: '9:16 竖屏裁剪',
              dataIndex: 'vertical_crop',
              width: 120,
              render: (_, r) => (
                <Badge
                  status={r.vertical_crop === 0 ? 'default' : 'success'}
                  text={r.vertical_crop === 0 ? '关闭' : '开启'}
                />
              ),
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
                    title={`删除抖音模板「${record.template_name}」？`}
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
        title="新建抖音投稿模板"
        width={600}
        open={createOpen}
        onOpenChange={setCreateOpen}
        drawerProps={{ destroyOnClose: true }}
        initialValues={{ vertical_crop: true }}
        onFinish={async (values) => {
          const { dtime_picker, ...rest } = values;
          await addDouyinUploadTemplate({
            ...rest,
            dtime: toEpochSeconds(dtime_picker),
            vertical_crop: rest.vertical_crop === false ? 0 : 1,
          } as API.DouyinUploadTemplateInfo);
          message.success('抖音投稿模板已创建');
          fetchList();
          return true;
        }}
      >
        <TemplateFormFields accountOptions={accountOptions} />
      </DrawerForm>

      <DrawerForm
        key={editing?.id ?? 'closed'}
        title={`编辑抖音模板 · ${editing?.template_name || ''}`}
        width={600}
        open={!!editing}
        onOpenChange={(open) => {
          if (!open) setEditing(undefined);
        }}
        drawerProps={{ destroyOnClose: true }}
        initialValues={
          editing
            ? {
                ...editing,
                vertical_crop: editing.vertical_crop !== 0,
                dtime_picker: editing.dtime
                  ? dayjs(editing.dtime * 1000)
                  : undefined,
              }
            : undefined
        }
        onFinish={async (values) => {
          if (!editing?.id) return false;
          const { dtime_picker, ...rest } = values;
          await updateDouyinUploadTemplate({
            id: editing.id,
            ...rest,
            dtime: toEpochSeconds(dtime_picker),
            vertical_crop: rest.vertical_crop === false ? 0 : 1,
          });
          message.success('抖音投稿模板已保存');
          fetchList();
          return true;
        }}
      >
        <TemplateFormFields accountOptions={accountOptions} />
      </DrawerForm>
    </div>
  );
};

export default DouyinUploadTemplateList;
