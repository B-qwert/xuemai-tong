/**
 * Vitest 全局配置。
 */

import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, beforeEach, vi } from 'vitest';

import { resetMockDatabase } from '@/mock/mockDatabase';
import { useAppStore } from '@/stores/appStore';
import { useChatStore } from '@/stores/chatStore';
import { useGraphStore } from '@/stores/graphStore';
import { useLibraryStore } from '@/stores/libraryStore';

// Ant Design 在 jsdom 中交互较慢（尤其表单 + 多文件并发运行时），统一给单个测试更宽的耗时上限；
// 断言本身不因此放宽，任何失败仍会让测试失败。
vi.setConfig({ testTimeout: 30_000, hookTimeout: 30_000 });

function resetState(): void {
  resetMockDatabase();
  useLibraryStore.getState().reset();
  useChatStore.getState().reset();
  useGraphStore.getState().resetGraph();
  // 单元/集成测试默认视为已确认隐私提示；隐私提示专项测试会显式改回 false。
  useAppStore.setState({ sidebarCollapsed: false, privacyAcknowledged: true });
  localStorage.clear();
}

beforeEach(() => {
  resetState();
});

// 每个测试后清理 DOM、恢复内存 Mock 数据与 Zustand 状态，避免测试间串扰。
afterEach(() => {
  cleanup();
  resetState();
});

// Ant Design 在 jsdom 下需要 matchMedia
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
});

// Ant Design 的响应式组件依赖 ResizeObserver
class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;

// 屏蔽 jsdom 不支持的 getComputedStyle 警告
window.getComputedStyle = window.getComputedStyle.bind(window);
