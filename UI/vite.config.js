import { defineConfig } from 'vite'

// 仅本地预览用：把 /api 代理到本地 Agent 后端（生产由 nginx 反代，见 UI/nginx.conf）
export default defineConfig({
  server: {
    proxy: {
      '/api': {
        target: process.env.AGENT_URL || 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
