import { defineConfig } from 'wxt';

export default defineConfig({
  modules: ['@wxt-dev/module-vue'],
  manifest: {
    name: '评论区挖金助手',
    permissions: ['sidePanel', 'activeTab', 'storage'],
    host_permissions: ['https://www.xiaohongshu.com/*'],
    action: {
      default_title: '打开评论区分析',
    },
  },
});
