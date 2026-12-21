/**
 * 阶段六收尾 · 版本状态文案与"进行中"语义回归测试。
 *
 * ★ 对应总协调技术决策 6.1：
 *   - 阶段六保留 `chunking` 状态，不做真实向量嵌入，版本不会 ready。
 *   - 任务 succeeded 且分块持久化完成时，前端必须明确显示
 *     "分块完成，待建立索引"，**不得**显示"切分中/处理中"或无限加载。
 *   - 不得把任务 succeeded 等同于资料 ready。
 */
import { describe, expect, it } from 'vitest';

import { DOC_STATUS_LABEL, docStatusTone, isProcessingStatus } from '@/utils/labels';

describe('阶段六版本状态文案（技术决策 6.1）', () => {
  it('chunking 显示「分块完成，待建立索引」而非「切分中」', () => {
    expect(DOC_STATUS_LABEL.chunking).toBe('分块完成，待建立索引');
    expect(DOC_STATUS_LABEL.chunking).not.toBe('切分中');
    expect(DOC_STATUS_LABEL.chunking).not.toContain('中，');
  });

  it('chunking 不得被当作"进行中"（避免无限加载）', () => {
    expect(isProcessingStatus('chunking')).toBe(false);
  });

  it('chunking 的色调不是 processing（不显示转圈）', () => {
    expect(docStatusTone('chunking')).not.toBe('processing');
  });

  it('chunking 不得显示为 ready/可检索（阶段六不伪造就绪）', () => {
    expect(DOC_STATUS_LABEL.chunking).not.toBe(DOC_STATUS_LABEL.ready);
    expect(DOC_STATUS_LABEL.chunking).not.toBe('可检索');
    expect(docStatusTone('chunking')).not.toBe('success');
  });

  it('仍处于真实进行中的状态保持 processing', () => {
    expect(isProcessingStatus('pending')).toBe(true);
    expect(isProcessingStatus('parsing')).toBe(true);
    expect(isProcessingStatus('embedding')).toBe(true);
    expect(docStatusTone('pending')).toBe('processing');
    expect(docStatusTone('parsing')).toBe('processing');
    expect(docStatusTone('embedding')).toBe('processing');
  });

  it('ready 与 failed 语义不变', () => {
    expect(DOC_STATUS_LABEL.ready).toBe('可检索');
    expect(DOC_STATUS_LABEL.failed).toBe('处理失败');
    expect(docStatusTone('ready')).toBe('success');
    expect(docStatusTone('failed')).toBe('error');
    expect(isProcessingStatus('ready')).toBe(false);
    expect(isProcessingStatus('failed')).toBe(false);
  });
});
