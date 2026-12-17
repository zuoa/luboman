import { request } from '@umijs/max';
import { REQUEST_HOST } from '@/constants';

/** 读取全部全局配置，返回 { key: value } 字典 */
export async function getConfig(options?: { [key: string]: any }) {
  return request<Record<string, any>>(REQUEST_HOST + '/v1/Config/get', {
    method: 'POST',
    data: {},
    ...(options || {}),
  });
}

/** 写入全局配置（增量更新，未传入的键不变） */
export async function setConfig(
  body: Record<string, any>,
  options?: { [key: string]: any },
) {
  return request<null>(REQUEST_HOST + '/v1/Config/set', {
    method: 'POST',
    data: body,
    ...(options || {}),
  });
}

/** 校验斗鱼 Cookie 登录态 */
export async function validateDouyuCookie(
  body: { douyu_cookie: string },
  options?: { [key: string]: any },
) {
  return request<{ valid: boolean; account_id?: string | null }>(
    REQUEST_HOST + '/v1/DouyuAccount/cookie/validate',
    {
      method: 'POST',
      data: body,
      ...(options || {}),
    },
  );
}

/** 手动续期已保存的斗鱼 Cookie（需要 LTP0 + dy_did） */
export async function refreshDouyuCookie(options?: { [key: string]: any }) {
  return request<{
    account_id: string;
    updated_fields: number;
    douyu_cookie: string;
    douyu_ltp0: string;
    douyu_refresh_device_id: string;
  }>(REQUEST_HOST + '/v1/DouyuAccount/cookie/refresh', {
    method: 'POST',
    data: {},
    ...(options || {}),
  });
}

/** 启动斗鱼扫码登录会话（服务端取二维码，成功后自动写回 Cookie、LTP0 与 dy_did） */
export async function startDouyuLogin(options?: { [key: string]: any }) {
  return request<API.DouyuLoginSession>(
    REQUEST_HOST + '/v1/DouyuAccount/login/start',
    {
      method: 'POST',
      data: {},
      timeout: 45000,
      ...(options || {}),
    },
  );
}

/** 获取斗鱼扫码登录会话状态 */
export async function getDouyuLoginStatus(
  body: { session_id: string; since?: number },
  options?: { [key: string]: any },
) {
  return request<API.DouyuLoginSession>(
    REQUEST_HOST + '/v1/DouyuAccount/login/status',
    {
      method: 'POST',
      data: body,
      ...(options || {}),
    },
  );
}

/** 停止斗鱼扫码登录会话 */
export async function stopDouyuLogin(
  body: { session_id: string },
  options?: { [key: string]: any },
) {
  return request<API.DouyuLoginSession>(
    REQUEST_HOST + '/v1/DouyuAccount/login/stop',
    {
      method: 'POST',
      data: body,
      ...(options || {}),
    },
  );
}
