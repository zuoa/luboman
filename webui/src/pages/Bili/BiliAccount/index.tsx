import PageHeader from '@/components/PageHeader';
import QrLoginPanel from '@/components/QrLoginPanel';
import { REQUEST_HOST } from '@/constants';
import services from '@/services/luboman';
import {
  CheckCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  ModalForm,
  ProFormDependency,
  ProFormRadio,
  ProFormText,
  ProFormTextArea,
} from '@ant-design/pro-components';
import {
  Avatar,
  Badge,
  Button,
  Collapse,
  Empty,
  Form,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Upload,
  message,
} from 'antd';
import React, { useCallback, useEffect, useState } from 'react';

const {
  listBiliAccount,
  addBiliAccount,
  updateBiliAccount,
  delBiliAccount,
  checkBiliAccountLogin,
  startBiliupLogin,
  getBiliupLoginStatus,
  stopBiliupLogin,
  listBiliAccountUpowerLevels,
} = services.BiliAccount;
const { uploadIntro } = services.Upload;

const BiliAccountList: React.FC = () => {
  const [form] = Form.useForm();
  const [list, setList] = useState<API.BiliAccountInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [reloginAccount, setReloginAccount] = useState<API.BiliAccountInfo>();
  const [checkingKey, setCheckingKey] = useState<number | 'all'>();
  const [loginChecks, setLoginChecks] = useState<
    Record<number, API.BiliAccountLoginCheckItem>
  >({});
  const [loginSession, setLoginSession] = useState<API.BiliupLoginSession>();
  const [biliupLoading, setBiliupLoading] = useState(false);

  const [introAccount, setIntroAccount] = useState<API.BiliAccountInfo>();
  const [introUploading, setIntroUploading] = useState(false);
  const [upowerAccount, setUpowerAccount] = useState<API.BiliAccountInfo>();
  const [upowerLevels, setUpowerLevels] = useState<API.BiliUpowerLevel[]>([]);
  const [upowerSelectedId, setUpowerSelectedId] = useState<string | undefined>();
  const [upowerLoading, setUpowerLoading] = useState(false);
  const [upowerSaving, setUpowerSaving] = useState(false);
  const [upowerHint, setUpowerHint] = useState<string>();

  const fetchList = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listBiliAccount();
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
        const next = await getBiliupLoginStatus(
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

  const handleRemoveIntro = async () => {
    if (!introAccount?.id) return;
    await updateBiliAccount({ id: introAccount.id, intro_video_path: '' });
    message.success('片头已移除');
    setIntroAccount(undefined);
    fetchList();
  };

  const openUpowerModal = async (record: API.BiliAccountInfo) => {
    setUpowerAccount(record);
    setUpowerLevels([]);
    setUpowerSelectedId(record.upower_level_id || undefined);
    setUpowerHint(undefined);
    if (!record.id) return;
    setUpowerLoading(true);
    try {
      const result = await listBiliAccountUpowerLevels(
        { id: record.id },
        { skipErrorHandler: true },
      );
      setUpowerLevels(result.levels || []);
      setUpowerSelectedId(
        result.selected_id || record.upower_level_id || undefined,
      );
      if (!result.levels?.length) {
        setUpowerHint(
          result.message ||
            '未拉取到充电档位。请确认账号已开通充电计划，且存在非 6 元档。',
        );
      }
    } catch (e) {
      setUpowerHint((e as Error)?.message || '拉取充电档位失败');
    } finally {
      setUpowerLoading(false);
    }
  };

  const handleSaveUpower = async () => {
    if (!upowerAccount?.id) return;
    setUpowerSaving(true);
    try {
      await updateBiliAccount({
        id: upowerAccount.id,
        upower_level_id: upowerSelectedId || '',
      });
      message.success(upowerSelectedId ? '充电档位已保存' : '已清除充电档位');
      setUpowerAccount(undefined);
      fetchList();
    } finally {
      setUpowerSaving(false);
    }
  };

  const handleDelete = async (id: number) => {
    await delBiliAccount(id);
    message.success('账号已停用');
    fetchList();
  };

  const handleCheckLogin = async (id?: number) => {
    setCheckingKey(id || 'all');
    try {
      const result = await checkBiliAccountLogin(id ? { id } : {});
      setLoginChecks((prev) => {
        const next = { ...prev };
        (result.results || []).forEach((item) => {
          if (item.id != null) next[item.id] = item;
        });
        return next;
      });
      if (result.invalid_count > 0) {
        message.warning(`检测完成：${result.invalid_count} 个账号登录态已失效`);
      } else {
        message.success('检测完成：启用账号登录态均有效');
      }
    } finally {
      setCheckingKey(undefined);
    }
  };

  const renderLoginCheck = (record: API.BiliAccountInfo) => {
    if (record.state_active !== 1) {
      return <Badge status="default" text="已停用" />;
    }
    const checked = record.id == null ? undefined : loginChecks[record.id];
    if (!checked) {
      return <Badge status="default" text="未检测" />;
    }
    if (checked.login_valid === true) {
      return <Badge status="success" text="有效" />;
    }
    if (checked.status === 'missing_credentials') {
      return <Badge status="warning" text="缺少凭据" />;
    }
    return (
      <Tooltip title={checked.message || '请点击重新登录刷新凭据'}>
        <Badge status="error" text="已失效" />
      </Tooltip>
    );
  };

  const handleStartBiliupLogin = async () => {
    const values = form.getFieldsValue();
    setBiliupLoading(true);
    try {
      const session = await startBiliupLogin({
        bili_cookies_filepath: values.bili_cookies_filepath,
        account_name: reloginAccount?.account_name,
      });
      form.setFieldValue('bili_cookies_filepath', session.cookie_path);
      setLoginSession(session);
    } finally {
      setBiliupLoading(false);
    }
  };

  const handleStopBiliupLogin = async () => {
    if (!loginSession?.session_id) return;
    const session = await stopBiliupLogin({
      session_id: loginSession.session_id,
    });
    setLoginSession(session);
  };

  const resetCreateState = () => {
    form.resetFields();
    setReloginAccount(undefined);
    setLoginSession(undefined);
    setBiliupLoading(false);
  };

  const handleCreateOpenChange = (open: boolean) => {
    if (!open) {
      if (loginSession?.status === 'waiting') {
        stopBiliupLogin(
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
    form.setFieldsValue({ cookieType: 'biliup', state_active: 1 });
    setCreateOpen(true);
  };

  const openReloginModal = (record: API.BiliAccountInfo) => {
    resetCreateState();
    setReloginAccount(record);
    form.setFieldsValue({
      cookieType: 'biliup',
      state_active: record.state_active ?? 1,
      bili_cookies_filepath: undefined,
      bili_cookies: undefined,
    });
    setCreateOpen(true);
  };

  return (
    <div className="lb-page">
      <PageHeader
        title="B 站投稿账号"
        subtitle="管理 B 站登录凭据、自动拼接片头视频及充电专属档位"
        extra={
          <>
            <Button icon={<ReloadOutlined />} loading={loading} onClick={fetchList}>
              刷新
            </Button>
            <Button
              icon={<CheckCircleOutlined />}
              loading={checkingKey === 'all'}
              onClick={() => handleCheckLogin()}
            >
              检测全部登录态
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
        <Table<API.BiliAccountInfo>
          rowKey="id"
          loading={loading}
          dataSource={list}
          pagination={false}
          size="middle"
          scroll={{ x: 820 }}
          locale={{
            emptyText: (
              <Empty description="暂未绑定 B 站投稿账号">
                <Button
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={openCreateModal}
                >
                  扫码绑定 B 站账号
                </Button>
              </Empty>
            ),
          }}
          columns={[
            {
              title: '账号',
              dataIndex: 'account_name',
              width: 260,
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
                    <Tooltip title={r.bili_cookies_filepath || '使用内联 Cookie'}>
                      <div
                        className="lb-mono lb-muted"
                        style={{
                          fontSize: 11,
                          maxWidth: 200,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {r.bili_cookies_filepath || '内联 Cookie 凭据'}
                      </div>
                    </Tooltip>
                  </div>
                </Space>
              ),
            },
            {
              title: '登录态',
              width: 110,
              render: (_, r) => renderLoginCheck(r),
            },
            {
              title: '附加配置',
              width: 170,
              render: (_, r) => (
                <Space size={6} wrap>
                  <Tag color={r.intro_video_path ? 'blue' : undefined}>
                    {r.intro_video_path ? '已设片头' : '无片头'}
                  </Tag>
                  <Tag color={r.upower_level_id ? 'gold' : undefined}>
                    {r.upower_level_id ? '已设充电档' : '无充电档'}
                  </Tag>
                </Space>
              ),
            },
            {
              title: '状态',
              dataIndex: 'state_active',
              width: 90,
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
              width: 260,
              fixed: 'right',
              render: (_, record) => (
                <Space size={10}>
                  <a onClick={() => record.id && handleCheckLogin(record.id)}>
                    {checkingKey === record.id ? '检测中…' : '检测'}
                  </a>
                  <a onClick={() => openReloginModal(record)}>重新登录</a>
                  <a onClick={() => setIntroAccount(record)}>片头</a>
                  <a onClick={() => openUpowerModal(record)}>充电</a>
                  <Popconfirm
                    title={`停用账号「${record.account_name || `#${record.id}`}」？`}
                    description="停用后将不再用于自动投稿，可在重新登录后恢复启用。"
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
            ? `重新登录 · ${reloginAccount.account_name || `#${reloginAccount.id}`}`
            : '新建 B 站账号'
        }
        width={560}
        form={form}
        open={createOpen}
        onOpenChange={handleCreateOpenChange}
        modalProps={{ destroyOnClose: true }}
        initialValues={{ cookieType: 'biliup', state_active: 1 }}
        onFinish={async (values) => {
          const payload: Partial<API.BiliAccountInfo> = {
            state_active: values.state_active,
          };
          if (values.cookieType === 'filepath') {
            payload.bili_cookies_filepath = values.bili_cookies_filepath;
          } else if (values.cookieType === 'biliup') {
            if (loginSession?.status !== 'success') {
              message.error('请先完成扫码登录');
              return false;
            }
            payload.bili_cookies_filepath =
              values.bili_cookies_filepath || loginSession.cookie_path;
          } else {
            payload.bili_cookies = values.bili_cookies;
          }
          if (reloginAccount?.id) {
            await updateBiliAccount({ id: reloginAccount.id, ...payload });
            setLoginChecks((prev) => {
              const next = { ...prev };
              delete next[reloginAccount.id as number];
              return next;
            });
            message.success('账号登录凭据已更新');
          } else {
            await addBiliAccount(payload);
            message.success('B 站账号已绑定');
          }
          fetchList();
          return true;
        }}
      >
        <ProFormRadio.Group
          name="cookieType"
          label="登录方式"
          radioType="button"
          options={[
            { label: 'App 扫码登录（推荐）', value: 'biliup' },
            { label: '粘贴 Cookies', value: 'cookies' },
            { label: '本地文件路径', value: 'filepath' },
          ]}
        />
        <ProFormDependency name={['cookieType']}>
          {({ cookieType }) =>
            cookieType === 'filepath' ? (
              <ProFormText
                name="bili_cookies_filepath"
                label="Cookies 文件路径"
                placeholder="服务器上的 biliup cookies.json 绝对路径"
                rules={[{ required: true, message: '请输入文件路径' }]}
              />
            ) : cookieType === 'biliup' ? (
              <Space direction="vertical" size={12} style={{ width: '100%', marginBottom: 16 }}>
                <QrLoginPanel
                  qrValue={loginSession?.qrcode_url}
                  status={loginSession?.status}
                  loading={biliupLoading}
                  errorMessage={loginSession?.error_message}
                  startLabel="生成登录二维码"
                  emptyPrompt="点击「生成登录二维码」，使用哔哩哔哩 App 扫码授权"
                  instruction="请使用哔哩哔哩 App 扫一扫确认登录"
                  onStart={handleStartBiliupLogin}
                  onStop={handleStopBiliupLogin}
                />
                <Collapse
                  ghost
                  items={[
                    {
                      key: 'adv',
                      label: '高级选项：自定义凭据保存路径（可选）',
                      children: (
                        <ProFormText
                          name="bili_cookies_filepath"
                          label="Cookies 保存路径"
                          placeholder="留空则自动生成并托管在 /data 目录"
                        />
                      ),
                    },
                  ]}
                />
              </Space>
            ) : (
              <ProFormTextArea
                name="bili_cookies"
                label="Cookies 字符串"
                placeholder="SESSDATA=xxx; bili_jct=xxx; DedeUserID=xxx;"
                rules={[{ required: true, message: '请输入 Cookies 字符串' }]}
                fieldProps={{ autoSize: { minRows: 3, maxRows: 6 } }}
              />
            )
          }
        </ProFormDependency>
        <ProFormRadio.Group
          name="state_active"
          label="账号状态"
          options={[
            { label: '启用', value: 1 },
            { label: '停用', value: 0 },
          ]}
        />
      </ModalForm>

      {/* 片头视频弹窗 */}
      <Modal
        title={`片头视频${introAccount?.account_name ? ` · ${introAccount.account_name}` : ''}`}
        open={!!introAccount}
        onCancel={() => setIntroAccount(undefined)}
        footer={null}
        destroyOnClose
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <div style={{ color: 'var(--lb-text-secondary)', fontSize: 13 }}>
            设置片头后，该账号下所有 B 站投稿视频前都会自动拼接该片头；未设置则直接上传原视频。
          </div>
          <div>
            当前片头：
            {introAccount?.intro_video_path ? (
              <Tag color="blue" className="lb-mono">
                {introAccount.intro_video_path.split('/').pop()}
              </Tag>
            ) : (
              <Tag>未设置</Tag>
            )}
          </div>
          {introAccount?.intro_video_path ? (
            <video
              src={`${REQUEST_HOST}/public/intro/${introAccount.intro_video_path
                .split('/')
                .pop()}`}
              controls
              style={{
                width: '100%',
                maxHeight: 240,
                borderRadius: 8,
                background: '#000',
              }}
            />
          ) : null}
          <Space>
            <Upload
              accept=".mp4,.flv,.mkv,.ts,.mov"
              showUploadList={false}
              customRequest={async ({ file, onSuccess, onError }) => {
                if (!introAccount?.id) return;
                setIntroUploading(true);
                try {
                  const res = await uploadIntro(file as File);
                  await updateBiliAccount({
                    id: introAccount.id,
                    intro_video_path: res.path,
                  });
                  onSuccess?.(res);
                  message.success('片头已上传并生效');
                  setIntroAccount({
                    ...introAccount,
                    intro_video_path: res.path,
                  });
                  fetchList();
                } catch (e) {
                  onError?.(e as Error);
                } finally {
                  setIntroUploading(false);
                }
              }}
            >
              <Button
                type="primary"
                loading={introUploading}
                icon={<UploadOutlined />}
              >
                {introAccount?.intro_video_path ? '更换片头' : '上传片头'}
              </Button>
            </Upload>
            {introAccount?.intro_video_path ? (
              <Popconfirm
                title="确认移除该账号片头？"
                description="移除后后续投稿不再拼接片头"
                okText="移除"
                okButtonProps={{ danger: true }}
                cancelText="取消"
                onConfirm={handleRemoveIntro}
              >
                <Button danger>移除片头</Button>
              </Popconfirm>
            ) : null}
          </Space>
        </Space>
      </Modal>

      {/* 充电档位弹窗 */}
      <Modal
        title={`充电专属档位${upowerAccount?.account_name ? ` · ${upowerAccount.account_name}` : ''}`}
        open={!!upowerAccount}
        onCancel={() => setUpowerAccount(undefined)}
        onOk={handleSaveUpower}
        confirmLoading={upowerSaving}
        okText="保存档位"
        cancelText="取消"
        destroyOnClose
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <div style={{ color: 'var(--lb-text-secondary)', fontSize: 13 }}>
            选择该账号发布「充电专属视频」时绑定的档位。直播间或手动投稿开启「充电投稿」后生效；6 元基础档不可用于专属视频。
          </div>
          <Select
            allowClear
            showSearch
            loading={upowerLoading}
            placeholder={upowerLoading ? '正在从 B 站拉取档位…' : '选择充电档位'}
            value={upowerSelectedId}
            onChange={(value) => setUpowerSelectedId(value)}
            options={(() => {
              const options = (upowerLevels || []).map((level) => ({
                label: level.label || level.name || level.id,
                value: level.id,
                disabled: level.exclusive_ok === false,
              }));
              if (
                upowerSelectedId &&
                !options.some((item) => item.value === upowerSelectedId)
              ) {
                options.unshift({
                  label: `已保存档位 ${upowerSelectedId}`,
                  value: upowerSelectedId,
                  disabled: false,
                });
              }
              return options;
            })()}
            optionFilterProp="label"
            style={{ width: '100%' }}
          />
          {upowerHint ? (
            <div style={{ color: 'var(--lb-text-tertiary)', fontSize: 12 }}>
              {upowerHint}
              {upowerAccount?.upower_level_id
                ? `（当前已保存档位 ID：${upowerAccount.upower_level_id}）`
                : ''}
            </div>
          ) : null}
        </Space>
      </Modal>
    </div>
  );
};

export default BiliAccountList;
