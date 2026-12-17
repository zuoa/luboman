import { defineConfig } from '@umijs/max';
import { themeTokens } from './src/theme/tokens';

export default defineConfig({
  // dark:true 让 umi antd 插件自动注入 darkAlgorithm；令牌单一源见 src/theme/tokens.ts。
  antd: {
    dark: true,
    theme: themeTokens,
  },
  access: {},
  model: {},
  initialState: {},
  request: {},
  layout: {
    title: '录播Man',
  },
  proxy: {
    '/api': {
      target: process.env.LUBOMAN_BACKEND || 'http://127.0.0.1:5005',
      changeOrigin: true,
      pathRewrite: { '^/api': '' },
    },
  },
  routes: [
    {
      // 登录页：无侧边栏布局，不进菜单
      path: '/login',
      component: './Login',
      layout: false,
    },
    {
      path: '/',
      redirect: '/home',
    },
    {
      name: '导播总览',
      path: '/home',
      icon: 'DashboardOutlined',
      component: './Home',
    },
    {
      name: '直播间监控',
      path: '/liveRoom',
      icon: 'VideoCameraOutlined',
      component: './LiveRoom',
    },
    {
      name: '录像与切片',
      path: '/recordFile',
      icon: 'FolderOpenOutlined',
      component: './RecordFile',
    },
    {
      name: '任务中心',
      path: '/tasks',
      icon: 'ScheduleOutlined',
      routes: [
        {
          path: '/tasks',
          redirect: '/tasks/submissions',
        },
        {
          name: '投稿与上传',
          path: '/tasks/submissions',
          component: './Bili/SubmissionTask',
        },
        {
          name: '舞蹈切片',
          path: '/tasks/clips',
          component: './ClipTask',
        },
      ],
    },
    {
      name: '发布配置',
      path: '/publish',
      icon: 'CloudUploadOutlined',
      routes: [
        {
          path: '/publish',
          redirect: '/publish/bili-account',
        },
        {
          name: 'B 站账号',
          path: '/publish/bili-account',
          component: './Bili/BiliAccount',
        },
        {
          name: 'B 站模板',
          path: '/publish/bili-template',
          component: './Bili/BiliUploadTemplate',
        },
        {
          name: '抖音账号',
          path: '/publish/douyin-account',
          component: './Douyin/DouyinAccount',
        },
        {
          name: '抖音模板',
          path: '/publish/douyin-template',
          component: './Douyin/DouyinUploadTemplate',
        },
      ],
    },
    {
      name: '系统设置',
      path: '/config',
      icon: 'SettingOutlined',
      component: './Config',
    },
    // ===== 向后兼容旧路由（不进菜单，避免书签/深链失效）=====
    { path: '/clipTask', redirect: '/tasks/clips', hideInMenu: true },
    { path: '/bili/tasks', redirect: '/tasks/submissions', hideInMenu: true },
    { path: '/bili/account', redirect: '/publish/bili-account', hideInMenu: true },
    { path: '/bili/template', redirect: '/publish/bili-template', hideInMenu: true },
    { path: '/douyin/account', redirect: '/publish/douyin-account', hideInMenu: true },
    { path: '/douyin/template', redirect: '/publish/douyin-template', hideInMenu: true },
  ],
  npmClient: 'npm',
});
