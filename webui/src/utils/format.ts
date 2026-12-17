/**
 * 录播Man 统一领域格式化与字典映射（单一事实源，消除各页面间标签/时间/大小口径不一致）。
 */

export function trim(str: string) {
  return str.trim();
}

/** 直播平台字典（统一处理 afreecatv → SOOP 等历史兼容映射） */
export const PLATFORM_META: Record<string, { label: string; color: string }> = {
  douyin: { label: '抖音', color: 'cyan' },
  douyu: { label: '斗鱼', color: 'orange' },
  huya: { label: '虎牙', color: 'volcano' },
  bilibili: { label: 'B站', color: 'blue' },
  bili: { label: 'B站', color: 'blue' },
  kuaishou: { label: '快手', color: 'gold' },
  cc: { label: '网易CC', color: 'geekblue' },
  afreecatv: { label: 'SOOP', color: 'purple' },
  soop: { label: 'SOOP', color: 'purple' },
  twitch: { label: 'Twitch', color: 'purple' },
  youtube: { label: 'YouTube', color: 'red' },
};

export const PLATFORM_OPTIONS = [
  { label: '抖音', value: 'douyin' },
  { label: '斗鱼', value: 'douyu' },
  { label: '虎牙', value: 'huya' },
  { label: 'B站', value: 'bilibili' },
  { label: '快手', value: 'kuaishou' },
  { label: '网易CC', value: 'cc' },
  { label: 'SOOP', value: 'afreecatv' },
  { label: 'Twitch', value: 'twitch' },
  { label: 'YouTube', value: 'youtube' },
];

export function getPlatformMeta(platform?: string | null): {
  label: string;
  color: string;
} {
  if (!platform) return { label: '未知', color: 'default' };
  const key = platform.toLowerCase();
  return PLATFORM_META[key] || { label: platform, color: 'default' };
}

/** 网盘存储平台字典 */
export const STORAGE_PLATFORM_OPTIONS = [
  { label: '夸克网盘', value: 'quark' },
  { label: '阿里云盘', value: 'alipan' },
  { label: '百度网盘', value: 'bdpan' },
];

export const STORAGE_LABELS: Record<string, string> = {
  quark: '夸克网盘',
  alipan: '阿里云盘',
  bdpan: '百度网盘',
};

/** 投稿上传器 / 目标平台可读名称与标签色 */
export const BILI_UPLOAD_PLATFORMS = new Set([
  'biliup-rs',
  'biliup',
  'biliup_cli',
  'biliweb',
  'bili_web',
  'bili-web',
]);

export function getUploaderMeta(
  uploader?: string | null,
  platform?: string | null,
): { label: string; color: string; channel: 'bili' | 'douyin' | 'storage' | 'other' } {
  const raw = (uploader || platform || '').toLowerCase();
  if (BILI_UPLOAD_PLATFORMS.has(raw) || raw.includes('bili')) {
    return { label: 'B站', color: 'blue', channel: 'bili' };
  }
  if (raw.includes('douyin')) {
    return { label: '抖音', color: 'magenta', channel: 'douyin' };
  }
  if (raw === 'quark') {
    return { label: '夸克网盘', color: 'geekblue', channel: 'storage' };
  }
  if (raw === 'alipan') {
    return { label: '阿里云盘', color: 'geekblue', channel: 'storage' };
  }
  if (raw === 'bdpan') {
    return { label: '百度网盘', color: 'geekblue', channel: 'storage' };
  }
  return { label: uploader || platform || '-', color: 'default', channel: 'other' };
}

/** wsrv.nl 图片代理：规避防盗链 + 转 webp */
export function proxyImg(url?: string | null, w = 320, h = 180): string {
  return url
    ? `https://wsrv.nl/?url=${encodeURIComponent(url)}&w=${w}&h=${h}&output=webp`
    : '';
}

/** 字节 → 人类可读 */
export function humanSize(bytes?: number | null): string {
  if (bytes == null || Number.isNaN(bytes)) return '-';
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = bytes / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v >= 10 ? 0 : 1)} ${units[i]}`;
}

/** 秒数 → 人类可读时长 */
export function humanDuration(totalSeconds?: number | null): string {
  if (totalSeconds == null || Number.isNaN(totalSeconds)) return '-';
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const hr = Math.floor(seconds / 3600);
  const min = Math.floor((seconds % 3600) / 60);
  const sec = seconds % 60;
  if (hr > 0) return `${hr}时${min.toString().padStart(2, '0')}分`;
  if (min > 0) return `${min}分${sec.toString().padStart(2, '0')}秒`;
  return `${sec}秒`;
}

/** 秒数 → mm:ss 或 hh:mm:ss 时间码（切片区间专用） */
export function formatTimecode(value?: number): string {
  if (value == null || Number.isNaN(value)) return '-';
  const seconds = Math.max(0, Math.floor(value));
  const hr = Math.floor(seconds / 3600);
  const min = Math.floor((seconds % 3600) / 60);
  const sec = seconds % 60;
  if (hr > 0) {
    return `${hr}:${min.toString().padStart(2, '0')}:${sec.toString().padStart(2, '0')}`;
  }
  return `${min.toString().padStart(2, '0')}:${sec.toString().padStart(2, '0')}`;
}

/** 毫秒时间戳 → 相对时间 */
export function formatRelativeMs(ms?: number | null): string {
  if (ms == null || Number.isNaN(ms)) return '-';
  const diff = Date.now() - ms;
  if (diff < 0) return formatDateTime(new Date(ms).toISOString());
  const min = Math.floor(diff / 60000);
  if (min < 1) return '刚刚';
  if (min < 60) return `${min} 分钟前`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr} 小时前`;
  const day = Math.floor(hr / 24);
  if (day < 30) return `${day} 天前`;
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** 时间字符串 → 相对时间 */
export function formatRelative(value?: string | null): string {
  if (!value) return '';
  const t = new Date(value.replace(' ', 'T')).getTime();
  const parsed = Number.isNaN(t) ? new Date(value).getTime() : t;
  if (Number.isNaN(parsed)) return value;
  return formatRelativeMs(parsed);
}

/** 紧凑可读日期时间（MM-DD HH:mm 或 YYYY-MM-DD HH:mm） */
export function formatDateTime(value?: string | null, compact = false): string {
  if (!value) return '-';
  const normalized = value.includes('T') ? value : value.replace(' ', 'T');
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return value;
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  if (compact) return `${mm}-${dd} ${hh}:${mi}`;
  return `${d.getFullYear()}-${mm}-${dd} ${hh}:${mi}`;
}

export function extractFileName(path?: string | null): string {
  if (!path) return '-';
  const parts = path.split('/');
  return parts[parts.length - 1] || path;
}

export function extractBvid(info?: any): string | undefined {
  if (!info) return undefined;
  const raw =
    info.bvid ||
    info.data?.bvid ||
    info.result?.bvid ||
    info.result?.raw_result?.bvid ||
    info.result?.raw_result?.data?.bvid ||
    info.avid_bvid;
  if (typeof raw === 'string' && /^BV[0-9A-Za-z]{10}$/.test(raw)) return raw;
  return undefined;
}

export function isBiliUploadInfo(info?: any): boolean {
  if (!info) return false;
  if (BILI_UPLOAD_PLATFORMS.has(info.platform)) return true;
  return !!extractBvid(info);
}

export function isBiliTask(row?: API.SubmissionTaskInfo): boolean {
  if (!row) return false;
  return (
    BILI_UPLOAD_PLATFORMS.has(row.platform) ||
    BILI_UPLOAD_PLATFORMS.has(row.uploader || '') ||
    !!row.bvid
  );
}

export function boolFromFormValue(value: any, defaultValue: boolean): boolean {
  if (value === undefined || value === null) return defaultValue;
  if (typeof value === 'string') {
    return !['false', '0', 'no', 'none', ''].includes(
      value.trim().toLowerCase(),
    );
  }
  return Boolean(value);
}
