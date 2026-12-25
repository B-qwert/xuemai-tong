/**
 * 阶段八第二轮 · 真实后端历史范围 E2E：本轮未执行。
 *
 * 最终共享契约已提供 scope/requested_scope/requested_filters/retrieved_version_ids/
 * version.is_current 与真实错误码；但本工作区后端仍是旧字段集，当前环境也未取得 A 的
 * 第二轮最新源码。因此不得把 Mock 验证当成真实联调，待统一集成后解除跳过并实现真实断言。
 */

import { test } from '@playwright/test';

test.skip(
  true,
  '第二轮待统一集成：当前本地后端未包含最终 scope 契约字段；真实 E2E 未执行，Mock 结果不代表真实联调',
);

test('真实 ChatRequest、scope/命中版本与 is_current 历史引用联调（待统一集成后实现）', async () => {
  throw new Error('真实后端历史接口尚未集成，禁止用 Mock 或虚构回答替代真实联调。');
});
