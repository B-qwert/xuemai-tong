/// <reference types="vitest" />
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import { fileURLToPath, URL } from 'node:url';

/**
 * Vite + Vitest 配置。
 *
 * 设计要点：
 * 1. 开发服务器只监听 127.0.0.1，不暴露到局域网。
 * 2. 通过代理把 /api 转发到本地 FastAPI，避免硬编码 localhost:8000。
 * 3. 生产构建不依赖代理，API 基址由 VITE_API_BASE_URL 控制。
 */
export default defineConfig({
  plugins: [react()],

  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },

  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: false,
    // 代理：前端请求 /api/v1/xxx → 后端 http://127.0.0.1:8000/api/v1/xxx
    proxy: {
      '/api': {
        target: process.env.VITE_PROXY_TARGET ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
        // 不重写路径：后端路由本身就带 /api/v1 前缀
      },
    },
  },

  preview: {
    host: '127.0.0.1',
    port: 4173,
  },

  build: {
    outDir: 'dist',
    sourcemap: false,
    // 分块：只对当前已引用的依赖分组。
    // cytoscape / pdfjs-dist 在占位页中尚未引用，此处不预分组，
    // 待队员 C 实现图谱与 PDF 预览时再补充，避免产生空 chunk。
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom', 'react-router-dom'],
          antd: ['antd'],
        },
      },
    },
    // Ant Design 单包体积较大（约 571 kB），属已知情况，非性能问题
    chunkSizeWarningLimit: 700,
  },

  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./tests/setup.ts'],
    css: false,
    include: ['tests/**/*.{test,spec}.{ts,tsx}'],
    // Ant Design 的 jsdom 交互测试在 10 个文件同时抢 CPU 时会显著变慢；
    // 限制并发只改变调度，不跳过/放宽任何测试或断言。
    maxWorkers: 2,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'html'],
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/**/*.d.ts', 'src/main.tsx'],
    },
  },
});
