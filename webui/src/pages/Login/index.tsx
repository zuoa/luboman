import logoUrl from '@/assets/logo.svg';
import services from '@/services/luboman';
import { LockOutlined } from '@ant-design/icons';
import { history, useModel } from '@umijs/max';
import { Button, Form, Input, message } from 'antd';
import { useEffect, useState } from 'react';
import styles from './index.less';

const { login, getStatus } = services.Auth;

const LoginPage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const { refresh } = useModel('@@initialState');

  useEffect(() => {
    getStatus({ skipErrorHandler: true })
      .then((status) => {
        if (!status?.enabled || status?.logged_in) {
          history.replace('/home');
        }
      })
      .catch(() => {
        // 状态查询失败时停留登录页
      });
  }, []);

  const onFinish = async ({ password }: { password: string }) => {
    setLoading(true);
    try {
      await login(password, { skipErrorHandler: true });
      message.success('验证通过，正在进入导播工作台');
      refresh();
      history.replace('/home');
    } catch (error: any) {
      message.error(error?.data?.message || error?.message || '登录失败');
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className={styles.container}>
      <div className={styles.card}>
        <div className={styles.brand}>
          <img src={logoUrl} alt="录播Man" className={styles.logo} />
          <div>
            <h1 className={styles.title}>录播Man</h1>
            <p className={styles.subtitle}>直播录制与多平台分发控制台</p>
          </div>
        </div>
        <Form layout="vertical" onFinish={onFinish} size="large">
          <Form.Item
            name="password"
            label="控制台访问密码"
            rules={[{ required: true, message: '请输入访问密码' }]}
          >
            <Input.Password
              prefix={<LockOutlined />}
              placeholder="输入访问密码"
              autoFocus
            />
          </Form.Item>
          <Form.Item style={{ marginBottom: 0 }}>
            <Button type="primary" htmlType="submit" block loading={loading}>
              进入工作台
            </Button>
          </Form.Item>
        </Form>
      </div>
    </main>
  );
};

export default LoginPage;
