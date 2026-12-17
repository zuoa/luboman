import PageHeader from '@/components/PageHeader';
import QrLoginPanel from '@/components/QrLoginPanel';
import services from '@/services/luboman';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import {
  ModalForm,
  ProFormRadio,
  ProFormText,
} from '@ant-design/pro-components';
import {
  Avatar,
  Badge,
  Button,
  Collapse,
  Empty,
  Form,
  Popconfirm,
  Space,
  Table,
  Tooltip,
  message,
} from 'antd';
import React, { useCallback, useEffect, useState } from 'react';

const {
  listDouyinAccount,
  addDouyinAccount,
  updateDouyinAccount,
  delDouyinAccount,
  startDouyinLogin,
  getDouyinLoginStatus,
  stopDouyinLogin,
} = services.DouyinAccount;

const DouyinAccountList: React.FC = () => {
  const [form] = Form.useForm();
  const [list, setList] = useState<API.DouyinAccountInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [reloginAccount, setReloginAccount] = useState<API.DouyinAccountInfo>();
  const [loginSession, setLoginSession] = useState<API.DouyinLoginSession>();
  const [loginLoading, setLoginLoading] = useState(false);

  const fetchList = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listDouyinAccount();
      setList(Array.isArray(data) ? data : []);
    } catch {
      setList([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchList();
  }, [fetchList]);

  useEffect(() => {
    if (!loginSession?.session_id || loginSession.status !== 'waiting') {
      return undefined;
    }

    const timer = window.setInterval(async () => {
      try {
        const next = await getDouyinLoginStatus(
          { session_id: loginSession.session_id },
          { skipErrorHandler: true },
        );
        setLoginSession(next);
      } catch {
        // 轮询失败时保留当前二维码
      }
    }, 1200);

    return () => window.clearInterval(timer);
  }, [loginSession?.session_id, loginSession?.status]);

  const handleDelete = async (id: number) => {
    await delDouyinAccount(id);
    message.success('抖音账号已停用');
    fetchList();
  };

  const handleStartLogin = async () => {
    const values = form.getFieldsValue();
    setLoginLoading(true);
    try {
      const session = await startDouyinLogin({
        douyin_cookies_filepath: values.douyin_cookies_filepath,
        account_name: reloginAccount?.account_name || values.account_name,
      });
      form.setFieldValue('douyin_cookies_filepath', session.cookie_path);
      setLoginSession(session);
    } finally {
      setLoginLoading(false);
    }
  };

  const handleStopLogin = async () => {
    if (!loginSession?.session_id) return;
    const session = await stopDouyinLogin({
      session_id: loginSession.session_id,
    });
    setLoginSession(session);
  };

  const resetCreateState = () => {
    form.resetFields();
    setReloginAccount(undefined);
    setLoginSession(undefined);
    setLoginLoading(false);
  };

  const handleCreateOpenChange = (open: boolean) => {
    if (!open) {
      if (loginSession?.status === 'waiting') {
        stopDouyinLogin(
          { session_id: loginSession.session_id },
          { skipErrorHandler: true },
        ).catch(() => {});
      }
      resetCreateState();
    }
    setCreateOpen(open);
  };

  const openCreateModal = () => {
    resetCreateState();
    form.setFieldsValue({ state_active: 1 });
    setCreateOpen(true);
  };

  // 修复旧缺陷：重新登录时自动回填原账号名称，避免用户被迫重输必填项
  const openReloginModal = (record: API.DouyinAccountInfo) => {
    resetCreateState();
    setReloginAccount(record);
    form.setFieldsValue({
      account_name: record.account_name || '',
      state_active: record.state_active ?? 1,
      douyin_cookies_filepath: undefined,
    });
    setCreateOpen(true);
  };

  return (
    <div className="lb-page">
      <PageHeader
        title="抖音投稿账号"
        subtitle="通过创作者服务平台扫码授权，用于舞蹈切片自动裁竖屏发布；若批量任务失败请在此重新扫码"
        extra={
          <>
            <Button icon={<ReloadOutlined />} loading={loading} onClick={fetchList}>
              刷新
            </Button>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={openCreateModal}
            >
              新建账号
            </Button>
          </>
        }
      />

      <div className="lb-panel">
        <Table<API.DouyinAccountInfo>
          rowKey="id"
          loading={loading}
          dataSource={list}
          pagination={false}
          size="middle"
          scroll={{ x: 700 }}
          locale={{
            emptyText: (
              <Empty description="暂未绑定抖音投稿账号">
                <Button
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={openCreateModal}
                >
                  扫码绑定抖音账号
                </Button>
              </Empty>
            ),
          }}
          columns={[
            {
              title: '账号',
              dataIndex: 'account_name',
              width: 280,
              render: (_, r) => (
                <Space size={10}>
                  <Avatar
                    src={r.account_avatar || undefined}
                    size={34}
                    style={{ background: 'var(--lb-bg-spotlight)' }}
                  >
                    {(r.account_name || '?').slice(0, 1)}
                  </Avatar>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600, color: 'var(--lb-text)' }}>
                      {r.account_name || `账号 #${r.id}`}
                    </div>
                    <Tooltip title={r.douyin_cookies_filepath || ''}>
                      <div
                        className="lb-mono lb-muted"
                        style={{
                          fontSize: 11,
                          maxWidth: 220,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {r.douyin_cookies_filepath || '-'}
                      </div>
                    </Tooltip>
                  </div>
                </Space>
              ),
            },
            {
              title: '状态',
              dataIndex: 'state_active',
              width: 100,
              render: (_, r) => (
                <Badge
                  status={r.state_active === 1 ? 'success' : 'default'}
                  text={r.state_active === 1 ? '启用' : '停用'}
                />
              ),
            },
            {
              title: '操作',
              key: 'option',
              width: 160,
              fixed: 'right',
              render: (_, record) => (
                <Space size={12}>
                  <a onClick={() => openReloginModal(record)}>重新扫码</a>
                  <Popconfirm
                    title={`停用抖音账号「${record.account_name || `#${record.id}`}」？`}
                    description="停用后该账号将不再自动发布切片，可在重新扫码后恢复。"
                    okText="停用"
                    okButtonProps={{ danger: true }}
                    cancelText="取消"
                    onConfirm={() => record.id && handleDelete(record.id)}
                  >
                    <a className="lb-danger-link">停用</a>
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
        />
      </div>

      <ModalForm
        title={
          reloginAccount
            ? `重新扫码登录 · ${reloginAccount.account_name || `#${reloginAccount.id}`}`
            : '新建抖音账号'
        }
        width={540}
        form={form}
        open={createOpen}
        onOpenChange={handleCreateOpenChange}
        modalProps={{ destroyOnClose: true }}
        initialValues={{ state_active: 1 }}
        onFinish={async (values) => {
          if (
            loginSession?.status !== 'success' &&
            !values.douyin_cookies_filepath
          ) {
            message.error('请先完成扫码登录');
            return false;
          }
          const payload: Partial<API.DouyinAccountInfo> = {
            account_name: values.account_name,
            state_active: values.state_active,
            douyin_cookies_filepath:
              values.douyin_cookies_filepath || loginSession?.cookie_path,
          };
          if (reloginAccount?.id) {
            await updateDouyinAccount({ id: reloginAccount.id, ...payload });
            message.success('抖音账号登录态已更新');
          } else {
            await addDouyinAccount(payload);
            message.success('抖音账号已绑定');
          }
          fetchList();
          return true;
        }}
      >
        <ProFormText
          name="account_name"
          label="账号名称"
          placeholder="便于区分的备注名，如「小鹿竖屏切片号」"
          rules={[{ required: true, message: '请输入账号名称' }]}
        />
        <Space direction="vertical" size={12} style={{ width: '100%', marginBottom: 16 }}>
          <QrLoginPanel
            imageSrc={loginSession?.qrcode_img}
            status={loginSession?.status}
            loading={loginLoading}
            errorMessage={loginSession?.error_message}
            startLabel="启动扫码登录"
            emptyPrompt="点击「启动扫码登录」，使用抖音 App 扫码授权创作者平台"
            instruction="请使用抖音 App 扫码登录（二维码过期会自动刷新）"
            onStart={handleStartLogin}
            onStop={handleStopLogin}
          />
          <Collapse
            ghost
            items={[
              {
                key: 'adv',
                label: '高级选项：指定凭据保存路径（可选）',
                children: (
                  <ProFormText
                    name="douyin_cookies_filepath"
                    label="Storage State 文件路径"
                    placeholder="留空则扫码成功后自动生成"
                  />
                ),
              },
            ]}
          />
        </Space>
        <ProFormRadio.Group
          name="state_active"
          label="账号状态"
          options={[
            { label: '启用', value: 1 },
            { label: '停用', value: 0 },
          ]}
        />
      </ModalForm>
    </div>
  );
};

export default DouyinAccountList;
