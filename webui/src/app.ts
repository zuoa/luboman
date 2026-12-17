// 运行时配置
import { createElement, type ReactNode } from 'react';
import { RequestConfig } from '@umijs/max';
import { ConfigProvider, message as antdMessage, theme as antdTheme } from 'antd';
import { themeTokens } from '@/theme/tokens';
import SystemStatus from '@/components/SystemStatus';
import LogoutButton from '@/components/LogoutButton';
import { getStatus } from '@/services/luboman/Auth';
import logoUrl from '@/assets/logo.svg';

// 全局初始化数据配置，用于 Layout 用户信息和权限初始化
export async function getInitialState(): Promise<{
  name: string;
  authEnabled?: boolean;
  loggedIn?: boolean;
}> {
  let authEnabled = false;
  let loggedIn = false;
  try {
    const status = await getStatus({ skipErrorHandler: true });
    authEnabled = !!status?.enabled;
    loggedIn = !!status?.logged_in;
  } catch (error) {
    // 忽略：未登录/网络异常时不阻塞页面初始化
  }
  return { name: '录播Man', authEnabled, loggedIn };
}

export const layout = () => {
  return {
    logo: logoUrl,
    siderWidth: 232,
    layout: 'side',
    fixSiderbar: true,
    menu: {
      locale: false,
      defaultOpenAll: true,
    },
    // 顶栏右侧：退出登录（仅启用访问密码时渲染）
    actionsRender: () => [createElement(LogoutButton)],
    // 侧边菜单底部硬件遥测坞
    menuFooterRender: (props: any) =>
      createElement(SystemStatus, { collapsed: props?.collapsed }),
  };
};

/**
 * 主题保险层：显式 darkAlgorithm + cssVar/hashed，与 .umirc.ts 共用单一 themeTokens。
 */
export function rootContainer(container: ReactNode) {
  return createElement(
    ConfigProvider,
    {
      theme: {
        ...themeTokens,
        algorithm: [antdTheme.darkAlgorithm],
        cssVar: true,
        hashed: false,
      },
    },
    container,
  );
}

/**
 * 统一请求层
 */
export const request: RequestConfig = {
  timeout: 15000,
  responseInterceptors: [
    (response) => {
      const body = response.data as any;
      if (body && typeof body === 'object' && 'success' in body) {
        if (body.success) {
          response.data = body.data;
        } else {
          const err = new Error(body.message || '请求失败');
          (err as any).code = body.code;
          (err as any).data = body;
          throw err;
        }
      }
      return response;
    },
  ],
  errorConfig: {
    errorHandler(error: any, opts: any) {
      if (opts?.skipErrorHandler) {
        throw error;
      }
      if (error?.response?.status === 401) {
        if (!window.location.pathname.startsWith('/login')) {
          window.location.href = '/login';
        }
        throw error;
      }
      const msg =
        error?.data?.message ||
        error?.message ||
        (error?.response?.status
          ? `请求错误 (${error.response.status})`
          : '网络异常，请重试');
      antdMessage.error(msg);
      throw error;
    },
  },
};
