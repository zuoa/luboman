import { QrcodeOutlined, ReloadOutlined, StopOutlined } from '@ant-design/icons';
import { Button, QRCode, Space, Spin, Tag } from 'antd';
import React from 'react';
import styles from './index.less';

export const QR_LOGIN_STATUS_TEXT: Record<string, string> = {
  created: '准备中',
  waiting: '等待扫码',
  scanned: '已扫码，请在手机确认',
  success: '登录成功',
  failed: '登录失败',
  stopped: '已停止',
  expired: '二维码已超时',
};

export const QR_LOGIN_STATUS_COLOR: Record<string, string> = {
  created: 'default',
  waiting: 'processing',
  scanned: 'cyan',
  success: 'success',
  failed: 'error',
  stopped: 'default',
  expired: 'warning',
};

interface QrLoginPanelProps {
  /** QR 字符串内容（与 imageSrc 二选一） */
  qrValue?: string | null;
  /** 服务端直接生成的二维码 data URL（如抖音登录） */
  imageSrc?: string | null;
  status?: string;
  loading?: boolean;
  errorMessage?: string | null;
  instruction: string;
  emptyPrompt?: string;
  startLabel?: string;
  showControls?: boolean;
  onStart?: () => void;
  onStop?: () => void;
}

/**
 * 统一扫码登录面板：
 * - 为深色模式下的二维码提供纯白静区（Quiet Zone），保证手机扫码识别率；
 * - 全部文字严格引用 --lb-text-* 令牌，彻底杜绝深色底黑字对比度故障。
 */
const QrLoginPanel: React.FC<QrLoginPanelProps> = ({
  qrValue,
  imageSrc,
  status,
  loading = false,
  errorMessage,
  instruction,
  emptyPrompt = '点击「获取二维码」开始扫码登录',
  startLabel = '获取二维码',
  showControls = true,
  onStart,
  onStop,
}) => {
  const isWaiting = status === 'waiting' || status === 'scanned';
  const isExpired = status === 'expired' || status === 'failed';
  const hasCode = !!(qrValue || imageSrc);

  return (
    <div className={styles.panel}>
      {showControls ? (
        <div className={styles.controls}>
          <Space size={8} wrap>
            {onStart ? (
              <Button
                type={hasCode && !isExpired ? 'default' : 'primary'}
                icon={hasCode ? <ReloadOutlined /> : <QrcodeOutlined />}
                loading={loading}
                disabled={isWaiting}
                onClick={onStart}
              >
                {hasCode ? '刷新二维码' : startLabel}
              </Button>
            ) : null}
            {onStop && isWaiting ? (
              <Button icon={<StopOutlined />} onClick={onStop}>
                停止等待
              </Button>
            ) : null}
          </Space>
          {status ? (
            <Tag color={QR_LOGIN_STATUS_COLOR[status] || 'default'}>
              {QR_LOGIN_STATUS_TEXT[status] || status}
            </Tag>
          ) : null}
        </div>
      ) : null}

      <div className={styles.stage}>
        {qrValue ? (
          <div className={styles.qrFrame}>
            <QRCode
              value={qrValue}
              size={188}
              bordered={false}
              color="#0B0D11"
              bgColor="#FFFFFF"
              status={isExpired ? 'expired' : 'active'}
              onRefresh={onStart}
            />
          </div>
        ) : imageSrc ? (
          <div className={styles.qrFrame}>
            <img
              src={imageSrc}
              alt="扫码登录二维码"
              className={styles.qrImg}
            />
          </div>
        ) : (
          <div className={styles.placeholder}>
            {loading ? (
              <Space direction="vertical" size={8} align="center">
                <Spin />
                <span>正在生成二维码…</span>
              </Space>
            ) : (
              <span>{errorMessage || emptyPrompt}</span>
            )}
          </div>
        )}

        <div className={styles.instruction}>{instruction}</div>

        {!showControls && status ? (
          <div className={styles.statusRow}>
            <Tag color={QR_LOGIN_STATUS_COLOR[status] || 'default'}>
              {QR_LOGIN_STATUS_TEXT[status] || status}
            </Tag>
          </div>
        ) : null}

        {errorMessage && (status === 'failed' || status === 'expired') ? (
          <div className={styles.errorBox}>{errorMessage}</div>
        ) : null}
      </div>
    </div>
  );
};

export default QrLoginPanel;
