import type { ThemeConfig } from 'antd';

/**
 * 录播Man 设计令牌 —— Broadcast Studio Dark 单一事实源。
 *
 * 视觉隐喻：广电导播台（Broadcast Control Room）
 * - 表面层级 L0–L3 采用冷灰石墨色阶，避免纯黑死灰与过重阴影，通过 1px 精密描边建立清晰秩序。
 * - 信号色系统：主操作钴蓝 (#3B82F6)、直播红灯 (#EF4444)、录制青 (#06B6D4)、
 *   切片紫 (#8B5CF6)、健康绿 (#10B981)、预警琥珀 (#F59E0B)，确保状态信号与交互按钮语义不混淆。
 * - 注意：src/global.less 的 :root 变量须与本 palette 保持一致。
 */
export const palette = {
  // 品牌与交互主色（Electric Cobalt）
  primary: '#3B82F6',
  primaryHover: '#60A5FA',
  primaryActive: '#2563EB',
  primarySoft: 'rgba(59, 130, 246, 0.14)',

  // 表面层级 L0 - L3
  bgBase: '#0B0D11', // L0 页面底板
  bgSider: '#0E1117', // 侧边栏微深层
  bgContainer: '#12151C', // L1 卡片 / 表格 / 抽屉主面板
  bgElevated: '#181C25', // L2 表头 / 工具栏 / 输入框 / Hover
  bgSpotlight: '#212734', // L3 浮层 / 选中态 / 批量操作条

  // 边框体系
  border: '#252C3B',
  borderSecondary: '#1B202C',

  // 文字层级（WCAG AA+ 针对 #12151C 校验）
  text: '#F1F5F9', // ~16.1:1
  textSecondary: '#94A3B8', // ~6.6:1
  textTertiary: '#7E8DA3', // ~5.1:1（辅助元信息也维持可读）

  // 广电信号语义色
  live: '#EF4444', // 直播中 Tally 红灯
  recording: '#06B6D4', // 录制中波形青（与主操作蓝分离）
  clip: '#8B5CF6', // 舞蹈切片紫
  success: '#10B981', // 已发布 / 完成 / 健康
  warning: '#F59E0B', // 审核中 / 待重试 / 磁盘预警
  error: '#EF4444', // 失败 / 危险操作
} as const;

export const themeTokens: ThemeConfig = {
  token: {
    colorPrimary: palette.primary,
    colorInfo: palette.primary,
    colorSuccess: palette.success,
    colorWarning: palette.warning,
    colorError: palette.error,
    colorBgLayout: palette.bgBase,
    colorBgContainer: palette.bgContainer,
    colorBgElevated: palette.bgElevated,
    colorBgSpotlight: palette.bgSpotlight,
    colorBorder: palette.border,
    colorBorderSecondary: palette.borderSecondary,
    colorText: palette.text,
    colorTextSecondary: palette.textSecondary,
    colorTextTertiary: palette.textTertiary,
    colorTextPlaceholder: '#64748B',
    borderRadius: 8,
    borderRadiusLG: 12,
    borderRadiusSM: 6,
    fontSize: 14,
    fontFamily:
      "'Inter', -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
    fontFamilyCode:
      "'JetBrains Mono', 'SFMono-Regular', ui-monospace, Menlo, Consolas, monospace",
    controlHeight: 34,
    motionDurationMid: '0.18s',
    motionDurationSlow: '0.24s',
    wireframe: false,
  },
  components: {
    Card: {
      headerBg: 'transparent',
      headerFontSize: 15,
      paddingLG: 20,
      colorBorderSecondary: palette.borderSecondary,
    },
    Table: {
      headerBg: palette.bgElevated,
      headerColor: palette.textSecondary,
      headerSplitColor: 'transparent',
      rowHoverBg: '#191E2A',
      borderColor: palette.borderSecondary,
      cellPaddingBlockMD: 12,
      cellPaddingInlineMD: 14,
    },
    Menu: {
      darkItemBg: 'transparent',
      itemBg: 'transparent',
      subMenuItemBg: 'transparent',
      itemSelectedBg: 'rgba(59, 130, 246, 0.14)',
      itemSelectedColor: '#93C5FD',
      itemHoverBg: 'rgba(255, 255, 255, 0.04)',
      itemColor: palette.textSecondary,
      itemHeight: 40,
      itemBorderRadius: 8,
    },
    Modal: {
      contentBg: palette.bgContainer,
      headerBg: palette.bgContainer,
      titleColor: palette.text,
    },
    Drawer: {
      colorBgElevated: palette.bgContainer,
    },
    Layout: {
      colorBgHeader: palette.bgSider,
      colorBgBody: palette.bgBase,
    },
    Segmented: {
      itemSelectedBg: palette.bgSpotlight,
      trackBg: palette.bgBase,
    },
    Tag: {
      borderRadiusSM: 6,
    },
    Tooltip: {
      colorBgSpotlight: palette.bgSpotlight,
      colorTextLightSolid: palette.text,
    },
  },
};
