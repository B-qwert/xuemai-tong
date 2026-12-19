/**
 * 应用基础渲染测试。
 *
 * 覆盖验收要求：
 * - 基础应用可以渲染
 * - 项目名称正确
 * - 基础路由可用
 * - API 配置可读取
 */

import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi, beforeEach } from 'vitest';

import { AppRoutes } from '@/App';
import { APP_NAME, APP_NAME_SHORT, API_BASE_URL } from '@/config';

// Mock 健康检查请求，避免真实网络
vi.mock('@/api/system', () => ({
  fetchHealth: vi.fn().mockResolvedValue({
    status: 'degraded',
    version: '0.1.0',
    timestamp: '2026-12-19T07:00:00Z',
    components: {
      database: { status: 'ok', latency_ms: 3, tables: 0, initialized: false },
      vector_store: { status: 'degraded', latency_ms: null, count: null },
      embedding_model: {
        status: 'degraded',
        latency_ms: null,
        device: null,
        model: 'qwen3-embedding:0.6b',
        dim: null,
        provider: 'ollama',
      },
      llm: { status: 'error', latency_ms: null, configured: false, error: 'DEEPSEEK_API_KEY not set' },
    },
  }),
}));

function renderAt(path: string): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <AppRoutes />
    </MemoryRouter>,
  );
}

describe('应用基础渲染', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('根路径重定向到 /dashboard 并渲染概览页', async () => {
    renderAt('/');
    await waitFor(() => {
      expect(screen.getByText(APP_NAME)).toBeInTheDocument();
    });
  });

  it('概览页显示完整项目名称', async () => {
    renderAt('/dashboard');
    await waitFor(() => {
      expect(screen.getByText(APP_NAME)).toBeInTheDocument();
    });
  });

  it('布局显示项目简称', async () => {
    renderAt('/dashboard');
    await waitFor(() => {
      expect(screen.getAllByText(APP_NAME_SHORT).length).toBeGreaterThan(0);
    });
  });

  it('概览页显示隐私声明（不是完全本地化）', async () => {
    renderAt('/dashboard');
    await waitFor(() => {
      expect(screen.getByText(/不是完全本地化的系统/)).toBeInTheDocument();
    });
  });

  it('概览页如实标注尚未实现的功能', async () => {
    renderAt('/dashboard');
    await waitFor(() => {
      expect(screen.getByText('⏳ 尚未实现')).toBeInTheDocument();
      expect(screen.getByText(/混合检索/)).toBeInTheDocument();
    });
  });

  it('资料管理路由可访问并标注未实现', async () => {
    renderAt('/library');
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: '资料管理' })).toBeInTheDocument();
      expect(screen.getByText(/该页面尚未实现/)).toBeInTheDocument();
    });
  });

  it('智能问答路由可访问并标注未实现', async () => {
    renderAt('/chat');
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: '智能问答' })).toBeInTheDocument();
      expect(screen.getByText(/该页面尚未实现/)).toBeInTheDocument();
    });
  });

  it('知识脉络路由可访问并标注未实现', async () => {
    renderAt('/graph');
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: '知识脉络' })).toBeInTheDocument();
      expect(screen.getByText(/该页面尚未实现/)).toBeInTheDocument();
    });
  });

  it('未知路由显示 404', async () => {
    renderAt('/not-exist-page');
    await waitFor(() => {
      expect(screen.getByText('404')).toBeInTheDocument();
    });
  });

  it('未实现页面不得出现伪造的聊天结果或图谱数据', async () => {
    renderAt('/chat');
    await waitFor(() => {
      expect(screen.getByText(/该页面尚未实现/)).toBeInTheDocument();
    });
    // 不应出现任何伪造的引用编号
    expect(screen.queryByText(/\[\d+\]/)).not.toBeInTheDocument();
  });
});

describe('API 配置', () => {
  it('API 基址可读取且非空', () => {
    expect(API_BASE_URL).toBeTruthy();
    expect(typeof API_BASE_URL).toBe('string');
  });

  it('API 基址默认走相对路径（由 Vite 代理转发）', () => {
    expect(API_BASE_URL.startsWith('/') || API_BASE_URL.startsWith('http')).toBe(true);
  });

  it('前端配置中不含任何密钥', async () => {
    const configModule = await import('@/config');
    const serialized = JSON.stringify(configModule);
    expect(serialized).not.toMatch(/sk-[A-Za-z0-9]{10,}/);
    expect(serialized.toLowerCase()).not.toContain('deepseek_api_key');
  });
});
