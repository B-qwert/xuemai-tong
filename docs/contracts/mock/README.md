# Mock 数据说明

> 状态：设计稿（待人工审核）
> 最后更新：2026-12-25（阶段八第二轮新增 A 侧共享-only 示例，既有 17 个引用文件未改）

本目录提供前端独立开发所需的 Mock 数据，使前端队员**无需等待后端完成**即可开发与联调。

---

## 1. 重要声明

- **全部数据为虚构示例**，不含任何真实个人资料、真实课程资料或真实 API Key。
- 数据中的文档标题、课程名、教师名、引用文本均为编造，仅用于 UI 调试。
- `settings.json` 中的 `key_masked: "****a1b2"` 是**虚构掩码**，不对应任何真实密钥。
- 本目录的 Mock **不是运行结果**，不代表系统已实现相应功能。

---

## 2. 文件清单

| 文件 | 对应接口 | 说明 |
| --- | --- | --- |
| `health.json` | `GET /health` | 3 种状态：正常、无 Key 降级、模型加载中 |
| `stats.json` | `GET /system/stats` | 统计概览 |
| `settings.json` | `GET /system/settings` | 配置状态（脱敏，**无密钥**） |
| `semesters.json` | `GET /semesters` | 3 个学期分页列表 |
| `courses.json` | `GET /courses` | 6 门课程分页列表 |
| `documents.json` | `GET /documents` | 8 个文档，覆盖 `ready`/`parsing`/`embedding`/`failed` |
| `document-detail.json` | `GET /documents/{id}` | 文档详情（3 个版本） |
| `upload-response.json` | `POST /documents/upload` | 新文档（201）与重复文件（200）两种 |
| `tasks.json` | `GET /tasks/{id}` | 任务状态：queued/parsing/chunking/embedding/succeeded/failed |
| `search-response.json` | `POST /search` | 检索结果 + 空结果变体 |
| `chat-response.json` | `POST /chat` | 完整问答 + 降级变体 |
| `sse-events.json` | `POST /chat/stream` | 3 个 SSE 场景：溯源、降级、多工具 |
| `sessions.json` | `GET /sessions` | 4 个会话 |
| `session-detail.json` | `GET /sessions/{id}` | 会话详情（含消息与引用摘要） |
| `citations.json` | `GET /citations/{id}`、`GET /documents/{id}/citations` | 引用详情、失效引用、文档引用列表 |
| `graph.json` | `GET /graph` | Cytoscape 格式图谱（9 节点 8 边）+ 空图谱 |
| `graph-concepts.json` | `/graph/concepts*`、`/graph/relations/{id}` | 概念列表、详情、时间线、关系详情 |
| `diff.json` | `GET /documents/{id}/diff` | 版本对比 + 统计式摘要变体 |
| `agent-run.json` | `GET /agent/runs/{id}` | 轨迹：正常、含重试、降级 |
| `errors.json` | 所有错误响应 | 22 种错误码样例（21 个 HTTP 错误 + 1 个 SSE error 事件） |
| `stage08-round-02-final-fields.example.json` | A 侧权威共享示例（非真实运行） | 阶段八第二轮最终字段：requested/scope/retrieved、done.scope、is_current、reason_code；**不在 `check_mock_sync.py` 的 17 个前端引用文件列表内**，由 C 在统一集成时选用并复制到前端 fixtures |
| `index.ts` | — | 统一导出与 Mock 路由表（设计示例） |

---

## 3. 使用方式（设计约定）

### 3.1 环境变量

```dotenv
# frontend/.env.local（不提交）
VITE_USE_MOCK=true
VITE_MOCK_DELAY=300
VITE_API_BASE_URL=http://localhost:8000
```

### 3.2 接入点

前端 `src/api/client.ts` 根据 `VITE_USE_MOCK` 决定走真实请求还是 Mock：

```typescript
if (USE_MOCK) return mockRequest(config);
```

### 3.3 延迟模拟

默认延迟 200~600 ms 随机，用于验证 loading 态。可通过 `VITE_MOCK_DELAY` 固定。

### 3.4 SSE 回放

`sse-events.json` 中每个事件带 `delay_ms`，`src/api/mock/sse-player.ts` 按顺序 setTimeout 回放，供前端调试流式渲染、轨迹面板、引用渲染。

**回放约束**（与真实协议一致）：
- 第一个事件必为 `agent_start`
- 最后一个事件必为 `done`
- `citation` 的 `citation_index` 单调递增
- `answer_delta` 拼接后等于最终消息内容

---

## 4. 数据一致性约束

Mock 数据之间保持引用一致，修改时需同步：

| 关联 | 约束 |
| --- | --- |
| `documents.json` ↔ `document-detail.json` | 同一 `document_id` 的 `current_version` 必须一致 |
| `documents.json` ↔ `courses.json` | `course_id` 必须存在 |
| `courses.json` ↔ `semesters.json` | `semester_id` 必须存在 |
| `chat-response.json` ↔ `citations.json` | `citation_id` 必须对应 |
| `chat-response.json` ↔ `agent-run.json` | `run_id` 必须对应 |
| `graph.json` ↔ `graph-concepts.json` | 概念节点 ID 必须一致 |
| `sse-events.json` ↔ `chat-response.json` | 事件序列拼接结果应与非流式响应对应 |

---

## 5. 校验方式（阶段三实现）

| 检查 | 工具 |
| --- | --- |
| JSON 语法 | `JSON.parse` / `jq` |
| 符合 OpenAPI schema | `ajv` + `openapi.yaml` |
| 交叉引用一致性 | 自定义脚本 `scripts/check_mock_consistency.py` |
| 无敏感信息 | 扫描 `sk-`、真实姓名、学号模式 |

---

## 6. 相关文档

- [API 契约说明](../../architecture/07-api-contract.md)
- [OpenAPI 契约](../openapi.yaml)
- [前端设计](../../architecture/08-frontend-design.md)
