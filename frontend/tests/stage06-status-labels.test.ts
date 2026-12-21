/**
 * 阶段六发布前 · 版本状态展示与"进行中"语义回归测试。
 *
 * ★ 对应总协调发布前修正 3.2：
 *   必须结合**当前版本对应的真实任务状态**判断，不能只看 `DocumentStatus`。
 *
 *   | 版本 status | 任务状态 | 展示 |
 *   | --- | --- | --- |
 *   | `ready` | 任意 | 可检索 |
 *   | `failed` | 任意 | 处理失败 |
 *   | 任意 | `canceled` | 处理已取消 |
 *   | 任意 | `queued` | 等待处理 |
 *   | `chunking` | `running` | 正在分块 |
 *   | `chunking` | `succeeded` | 分块完成，待建立索引 |
 *   | `chunking` | `null` | 待确认（不伪造成功） |
 *
 *   只使用当前版本自己的任务，不得用其他版本的历史成功任务误判。
 *   不得新增数据库状态枚举；不实现真实 embedding。
 */
import { describe, expect, it } from 'vitest';

import { docStatusDisplay, docStatusLabel, docStatusTone, isProcessingStatus } from '@/utils/labels';

describe('chunking + 任务状态：必须区分 running 与 succeeded', () => {
  it('chunking + running → 正在分块（进行中，转圈）', () => {
    const d = docStatusDisplay('chunking', 'running');
    expect(d.label).toBe('正在分块');
    expect(d.processing).toBe(true);
    expect(d.tone).toBe('processing');
  });

  it('chunking + succeeded → 分块完成，待建立索引（非进行中）', () => {
    const d = docStatusDisplay('chunking', 'succeeded');
    expect(d.label).toBe('分块完成，待建立索引');
    expect(d.processing).toBe(false);
    expect(d.tone).toBe('default');
  });

  it('两者的文案与进行中语义必须不同', () => {
    const running = docStatusDisplay('chunking', 'running');
    const succeeded = docStatusDisplay('chunking', 'succeeded');
    expect(running.label).not.toBe(succeeded.label);
    expect(running.processing).not.toBe(succeeded.processing);
    expect(isProcessingStatus('chunking', 'running')).toBe(true);
    expect(isProcessingStatus('chunking', 'succeeded')).toBe(false);
  });
});

describe('chunking + 其他任务状态', () => {
  it('chunking + queued → 等待处理（进行中）', () => {
    const d = docStatusDisplay('chunking', 'queued');
    expect(d.label).toBe('等待处理');
    expect(d.processing).toBe(true);
  });

  it('chunking + failed → 处理失败', () => {
    const d = docStatusDisplay('chunking', 'failed');
    expect(d.label).toBe('处理失败');
    expect(d.tone).toBe('error');
    expect(d.processing).toBe(false);
  });

  it('chunking + canceled → 处理已取消', () => {
    const d = docStatusDisplay('chunking', 'canceled');
    expect(d.label).toBe('处理已取消');
    expect(d.processing).toBe(false);
  });

  it('chunking + 无任务状态 → 中性待确认，不伪造成功', () => {
    const d = docStatusDisplay('chunking', null);
    expect(d.label).toBe('待确认处理进度');
    expect(d.label).not.toContain('完成');
    expect(d.processing).toBe(false);
    // 拿不到状态时保守视为仍需轮询（不宣称已完成）
    expect(isProcessingStatus('chunking', null)).toBe(true);
  });
});

describe('parsing 阶段按真实阶段显示', () => {
  it('parsing + running → 正在解析', () => {
    expect(docStatusDisplay('parsing', 'running').label).toBe('正在解析');
  });

  it('parsing + succeeded → 解析完成，待分块（不谎称可检索）', () => {
    const d = docStatusDisplay('parsing', 'succeeded');
    expect(d.label).toBe('解析完成，待分块');
    expect(d.processing).toBe(false);
  });
});

describe('ready / failed 优先级最高', () => {
  it('ready 无论任务状态如何都显示可检索', () => {
    for (const t of ['queued', 'running', 'succeeded', 'failed', 'canceled', null] as const) {
      expect(docStatusLabel('ready', t)).toBe('可检索');
      expect(docStatusTone('ready', t)).toBe('success');
      expect(isProcessingStatus('ready', t)).toBe(false);
    }
  });

  it('failed 版本状态优先于任务 succeeded', () => {
    expect(docStatusLabel('failed', 'succeeded')).toBe('处理失败');
    expect(docStatusTone('failed', 'succeeded')).toBe('error');
    expect(isProcessingStatus('failed', 'succeeded')).toBe(false);
  });

  it('chunking + succeeded 不得显示为可检索（阶段六不伪造就绪）', () => {
    const d = docStatusDisplay('chunking', 'succeeded');
    expect(d.label).not.toBe('可检索');
    expect(d.tone).not.toBe('success');
  });
});

describe('兜底文案不含误导性表述', () => {
  it('DOC_STATUS_LABEL.chunking 是中性兜底，不宣称已完成', () => {
    // 仅在拿不到任务状态时使用，必须中性
    expect(docStatusLabel('chunking', null)).toBe('待确认处理进度');
  });

  it('pending 显示待处理', () => {
    expect(docStatusDisplay('pending', null).label).toBe('待处理');
    expect(isProcessingStatus('pending', null)).toBe(true);
  });

  it('embedding 属阶段七，仍视为进行中', () => {
    expect(docStatusDisplay('embedding', 'running').processing).toBe(true);
    expect(isProcessingStatus('embedding', 'running')).toBe(true);
  });
});
