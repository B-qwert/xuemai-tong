# 08 前端产品与页面设计（Frontend Design）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19
> 上游：[07 API 契约](./07-api-contract.md)、[06 知识脉络设计 §9](./06-knowledge-graph-design.md)
> 下游：[09 工程结构](./09-project-structure.md)、[10 开发规范](./10-development-standards.md)
> **本阶段只做设计，不生成 React 代码。**

---

## 1. 设计原则

| 编号 | 原则 | 落地 |
| --- | --- | --- |
| FE-01 | **一个工作台，而非多个工具** | 统一左侧导航，页面间可快速跳转 |
| FE-02 | **证据优先** | 任何 AI 结论旁必须有可点击引用 |
| FE-03 | **过程可见** | 智能体执行轨迹实时展示，但只展示可公开信息 |
| FE-04 | **空状态有引导** | 每个空列表都给出"下一步该做什么" |
| FE-05 | **降级不崩** | 网络/LLM 异常时有明确提示与可继续操作 |
| FE-06 | **零基础队员可维护** | 组件职责单一，命名直白，避免过度抽象 |
| FE-07 | **演示友好** | 首屏有数据，核心路径 ≤ 3 次点击 |

---

## 2. 页面结构与路由表

### 2.1 路由表

| 路径 | 页面 | 布局 | 优先级 | 说明 |
| --- | --- | --- | --- | --- |
| `/` | 重定向到 `/dashboard` | — | P0 | — |
| `/dashboard` | 首页概览 | `MainLayout` | **P0** | 基础统计、最近文档、快捷入口、**隐私提示条** |
| `/library` | 资料管理 | `MainLayout` | **P0** | 学期/课程/文档三级管理 |
| `/library/documents/:documentId` | 文档详情 | `MainLayout` | **P0** | 版本列表（只读）、文本块、引用 |
| `/chat` | 智能问答（新会话） | `ChatLayout` | **P0** | **核心页面** |
| `/chat/:sessionId` | 智能问答（历史会话） | `ChatLayout` | **P0** | 恢复会话 |
| `/graph` | 知识脉络 | `MainLayout` | **P0** | Cytoscape 图谱 |
| `/versions` | 版本追踪（独立页） | `MainLayout` | **P1** | 降级：版本信息在文档详情页展示 |
| `/versions/:documentId` | 版本对比详情 | `MainLayout` | **P1** | 降级：diff 在文档详情页抽屉内 |
| `/settings` | 系统设置（独立页） | `MainLayout` | **P1** | 降级：**健康状态与隐私声明移入首页**（见 §2.3） |
| `/login` | 登录 | `AuthLayout` | **P1（预留）** | 见 §17 |
| `/register` | 注册 | `AuthLayout` | **P1（预留）** | 见 §17 |
| `*` | 404 | `MainLayout` | P0 | — |

**P0 实际开发 6 个页面**：`/dashboard`、`/library`、`/library/documents/:id`、`/chat`、`/chat/:sessionId`、`/graph`，加 404。

### 2.3 页面降级后的安全信息承载（★ 强制）

`/settings` 降为 P1 后，以下内容**必须**迁移到 P0 页面，不得随页面一起消失：

| 内容 | P0 承载位置 | 展示方式 |
| --- | --- | --- |
| 隐私声明（"不是完全本地化系统"） | ① `/dashboard` 底部常驻提示条<br>② `/chat` 首次提问前的一次性 Modal<br>③ 应用页脚 | 文本 + "不再提示"（可恢复） |
| API 密钥状态（脱敏） | `/dashboard` 的"系统状态"卡片 | `● 已配置 ****a1b2` / `○ 未配置` |
| 组件健康状态（db/chroma/embedding/llm） | `/dashboard` 的"系统状态"卡片 | 四色圆点 + hover 详情 |
| "检索片段会发送至 DeepSeek"告知 | `/chat` 首次提问 Modal | 明确文案 |
| 检索参数（只读，可选） | 无（P1 设置页） | P0 不展示，不影响功能 |

> **验收要求**：即使从未访问 `/settings`，用户在 P0 阶段也必须能看到隐私声明与密钥配置状态。

### 2.2 布局层级

```mermaid
graph TD
    A["App<br/>(ConfigProvider + Router)"] --> B["MainLayout"]
    A --> C["ChatLayout"]
    B --> B1["AppSidebar<br/>左侧导航"]
    B --> B2["Header<br/>面包屑 + 全局搜索 + 状态"]
    B --> B3["Content<br/>(Outlet)"]
    C --> C1["ChatSidebar<br/>导航 + 会话列表"]
    C --> C2["ChatMain<br/>问答区 + 轨迹"]
    C --> C3["KnowledgePanel<br/>右侧图谱/引用抽屉"]
```

---

## 3. 首页概览（`/dashboard`）

### 3.1 页面结构

```
┌─────────────────────────────────────────────────────────┐
│ Header: 学脉通 · 首页                      [搜索] [状态] │
├─────────────────────────────────────────────────────────┤
│  统计卡片区（4 个）                                      │
│  ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐            │
│  │ 学期 6 │ │ 课程 42│ │ 文档187│ │ 概念2143│            │
│  └────────┘ └────────┘ └────────┘ └────────┘            │
├─────────────────────────────────────────────────────────┤
│  快捷入口（3 个卡片）                                     │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐     │
│  │ 上传资料      │ │ 开始提问      │ │ 浏览知识脉络  │     │
│  └──────────────┘ └──────────────┘ └──────────────┘     │
├──────────────────────────┬──────────────────────────────┤
│ 最近上传的文档（列表）    │ 跨学期知识脉络（小图谱预览）  │
│ - 数据结构课件 v3        │  （Cytoscape 简化版）         │
│ - 机器学习课件 v2        │                              │
│ - ...                    │                              │
└──────────────────────────┴──────────────────────────────┘
```

### 3.2 功能说明

| 区域 | 功能 | 数据来源 |
| --- | --- | --- |
| 统计卡片 | 显示学期/课程/文档/概念数量 | `GET /system/stats` |
| 快捷入口 | 跳转到上传、问答、图谱 | 路由跳转 |
| 最近文档 | 最近 8 个文档，点击进详情 | `GET /documents?sort=created_at:desc&page_size=8` |
| 图谱预览 | 全局高频概念子图（depth=1，max_nodes=40） | `GET /graph?root_type=...`（或专用概览接口，P1） |

### 3.3 状态设计

| 状态 | 表现 |
| --- | --- |
| Loading | 卡片骨架屏（`Skeleton`） |
| Empty（无数据） | 显示"还没有资料，去上传第一份资料" + 按钮 |
| Error | 显示"加载失败" + 重试按钮 |
| Degraded | 顶部黄色提示条"AI 服务不可用，问答将降级为检索结果" |

---

## 4. 资料管理（`/library`）

### 4.1 页面结构（三栏）

```
┌──────────────────────────────────────────────────────────────┐
│ Header: 资料管理                                [+ 新建学期]  │
├──────────┬──────────────┬───────────────────────────────────┤
│ 学期列表  │ 课程列表      │ 文档列表                          │
│ (左栏)    │ (中栏)        │ (右栏)                            │
│          │              │                                   │
│ ● 2025-1 │ ● 数据结构    │ [上传] [筛选: 类型▾ 状态▾]        │
│ ○ 2024-2 │ ○ 操作系统    │ ┌───────────────────────────────┐ │
│ ○ 2024-1 │ ○ 计算机网络  │ │ 📄 数据结构课件  v3  ● ready   │ │
│          │              │ │    12 个概念 · 342 块          │ │
│          │              │ ├───────────────────────────────┤ │
│          │              │ │ 📄 习题集       v1  ● parsing  │ │
│          │              │ └───────────────────────────────┘ │
└──────────┴──────────────┴───────────────────────────────────┘
```

### 4.2 组件拆分

| 组件 | 职责 | Props |
| --- | --- | --- |
| `SemesterPanel` | 学期列表、创建/编辑/删除 | `semesters`, `selectedId`, `onSelect`, `onCreate`, `onEdit`, `onDelete` |
| `CoursePanel` | 课程列表（按选中学期过滤） | `courses`, `semesterId`, `selectedId`, `onSelect`, ... |
| `DocumentPanel` | 文档列表、上传入口、筛选 | `documents`, `courseId`, `onUpload`, `onSelect`, ... |
| `DocumentCard` | 单个文档卡片 | `document`, `onClick`, `onDelete` |
| `UploadModal` | 上传对话框（拖拽 + 表单） | `open`, `courseId`, `onSuccess`, `onCancel` |
| `UploadProgress` | 上传与入库进度 | `taskId`, `onComplete` |
| `StatusBadge` | 状态徽章（颜色 + 文案） | `status` |
| `SemesterFormModal` | 学期表单 | `open`, `initial`, `onSubmit` |
| `CourseFormModal` | 课程表单 | 同上 |

### 4.3 交互流程

1. 选中学期 → 中栏加载该学期课程（`GET /courses?semester_id=`）。
2. 选中课程 → 右栏加载该课程文档（`GET /documents?course_id=`）。
3. 点击"上传" → 打开 `UploadModal` → 选择文件（拖拽）→ 填标题/类型 → 提交。
4. 上传成功 → 返回 `task_id` → 轮询 `GET /tasks/{task_id}`（每 2 s）→ 更新状态徽章 → `ready` 后刷新文档列表。
5. 文档状态 `failed` → 卡片显示红色徽章 + "重试"按钮（`POST /documents/{id}/reindex`）。

### 4.4 状态设计

| 状态 | 表现 |
| --- | --- |
| Loading | 列表骨架屏 |
| Empty（无学期） | 整页空状态："创建你的第一个学期" |
| Empty（无课程） | 中栏空状态："该学期还没有课程" |
| Empty（无文档） | 右栏空状态："上传第一份资料" |
| Uploading | 进度条 + 百分比 |
| Processing | 状态徽章 `parsing`/`chunking`/`embedding` + 旋转图标 |
| Failed | 红色徽章 + 错误原因 tooltip + 重试按钮 |
| Error | 列表区域错误提示 + 重试 |

---

## 5. 智能问答工作台（`/chat`）★ 核心页面

### 5.1 三栏布局

```
┌────────────┬────────────────────────────────────┬──────────────┐
│ ChatSidebar│ ChatMain                            │ KnowledgePanel│
│            │                                     │              │
│ [新会话]    │ ┌─────────────────────────────────┐ │ ┌──────────┐ │
│            │ │ 消息区（可滚动）                 │ │ │ 知识脉络  │ │
│ 今天        │ │                                 │ │ │ (图谱)    │ │
│ ● 梯度下降  │ │ 用户: 我在大三学机器学习时用到... │ │ │          │ │
│ ● 版本对比  │ │                                 │ │ │  ○──○    │ │
│            │ │ 助手: 根据你的资料，梯度下降最早  │ │ │  │  │    │ │
│ 昨天        │ │ 出现在...[1]                     │ │ │  ○──○    │ │
│ ● 红黑树    │ │                                 │ │ └──────────┘ │
│            │ │ ┌─────────────────────────────┐ │ │              │
│            │ │ │ 执行轨迹 ▾                   │ │ │ ┌──────────┐ │
│            │ │ │ ✓ 分析意图     0.8s         │ │ │ │ 引用详情  │ │
│            │ │ │ ✓ 脉络追踪     0.6s 10 条   │ │ │ │ (抽屉)    │ │
│            │ │ │ ✓ 生成答案     7.0s         │ │ │ └──────────┘ │
│            │ │ └─────────────────────────────┘ │ │              │
│            │ └─────────────────────────────────┘ │              │
│            │ ┌─────────────────────────────────┐ │              │
│            │ │ [输入框]                    [发送]│ │              │
│            │ └─────────────────────────────────┘ │              │
└────────────┴────────────────────────────────────┴──────────────┘
```

### 5.2 组件拆分

| 组件 | 职责 | 关键 Props |
| --- | --- | --- |
| `ChatSidebar` | 导航 + 会话列表 + 新建 | `sessions`, `activeId`, `onSelect`, `onNew`, `onRename`, `onDelete` |
| `SessionItem` | 单个会话项 | `session`, `active`, `onClick`, `onRename`, `onDelete` |
| `ChatMain` | 消息区 + 输入区容器 | `sessionId` |
| `MessageList` | 消息列表（自动滚动） | `messages`, `streaming` |
| `UserMessage` | 用户消息气泡 | `message` |
| `AssistantMessage` | 助手消息（Markdown + 引用角标） | `message`, `citations`, `onCitationClick` |
| `CitationBadge` | 引用角标 `[1]` | `index`, `citation`, `onClick` |
| `AgentTracePanel` | 执行轨迹面板（可折叠） | `run`, `steps`, `live` |
| `AgentStepItem` | 单步轨迹卡片 | `step` |
| `ChatInput` | 输入框 + 发送/停止 | `onSend`, `onStop`, `disabled`, `loading` |
| `FilterBar` | 学期/课程/类型过滤 | `filters`, `onChange` |
| `KnowledgePanel` | 右侧容器（图谱 + 引用） | `highlightIds` |
| `GraphView` | Cytoscape 图谱 | `elements`, `onNodeClick`, `onEdgeClick` |
| `CitationDrawer` | 引用详情抽屉（含 PDF 预览） | `citation`, `open`, `onClose` |
| `PdfViewer` | PDF.js 渲染器 | `fileUrl`, `page`, `highlightText` |
| `DegradedBanner` | 降级提示条 | `reason` |

### 5.3 智能体执行轨迹展示设计

**展示原则**：
- 只展示**可公开**的信息：节点名、工具名、参数摘要、结果摘要、耗时、token。
- **不展示**：模型隐藏推理（CoT）、完整 prompt、完整上下文。
- 默认**折叠**，用户可展开；执行中自动展开，完成后可收起。

**轨迹卡片示例**：

```
┌────────────────────────────────────────────────┐
│ ⚙ 执行轨迹                            [收起 ▴] │
├────────────────────────────────────────────────┤
│ ✓ 分析问题意图                        0.8 s    │
│   意图：跨学期溯源 (置信度 0.88)                │
├────────────────────────────────────────────────┤
│ ✓ 跨学期脉络追踪                      0.6 s    │
│   查询：梯度下降                                │
│   找到 2 个学期、3 门课程的 10 次出现           │
├────────────────────────────────────────────────┤
│ ✓ 检查证据                            0.0 s    │
│   证据充分（最高分 0.041）                      │
├────────────────────────────────────────────────┤
│ ✓ 生成答案                            7.0 s    │
│   1,024 tokens                                 │
└────────────────────────────────────────────────┘
总耗时 8.4 s · 调用 2 次 AI · 3,120 tokens
```

**状态映射**：

| `step.status` | 图标 | 颜色 |
| --- | --- | --- |
| `running` | 旋转 `Loader2` | 蓝色 |
| `succeeded` | `CheckCircle2` | 绿色 |
| `failed` | `XCircle` | 红色 |
| `skipped` | `MinusCircle` | 灰色 |

**节点名中文化映射**：

| `node_name` | 中文 |
| --- | --- |
| `analyze_intent` | 分析问题意图 |
| `plan` | 制定检索计划 |
| `call_tool` | 调用工具 |
| `check_evidence` | 检查证据 |
| `refine_query` | 优化检索词 |
| `generate_answer` | 生成答案 |
| `finalize` | 完成 |
| `degrade` | 降级处理 |

**工具名中文化映射**：

| `tool_name` | 中文 | 图标（Lucide） |
| --- | --- | --- |
| `search_knowledge` | 历史知识检索 | `Search` |
| `trace_knowledge` | 跨学期脉络追踪 | `GitBranch` |
| `compare_versions` | 文档版本比较 | `GitCompare` |
| `locate_source` | 原文证据定位 | `MapPin` |
| `analyze_application` | 知识应用分析 | `Lightbulb` |

### 5.4 引用与 PDF 定位交互

```
用户点击答案中的 [1]
  → 右侧 CitationDrawer 滑出
    → 显示引用元信息（文档、学期、课程、页码、章节）
    → 加载 PDF（PdfViewer，fileUrl = citation.file_url）
    → 跳转到 page_no
    → 在页面文本中查找 quote 并高亮（黄色背景）
    → 提供 [打开原文件] [复制引用] 按钮
```

**PDF 高亮实现（设计）**：

```typescript
// PDF.js 文本层查找（设计示意）
async function highlightQuote(page: PDFPageProxy, quote: string) {
  const textContent = await page.getTextContent();
  const pageText = textContent.items.map((i: any) => i.str).join('');
  const normalized = quote.slice(0, 60).replace(/\s+/g, '');
  const idx = pageText.replace(/\s+/g, '').indexOf(normalized);
  if (idx < 0) return false;   // 未匹配，降级为仅跳转页码
  // 根据字符索引定位 item，计算包围盒，绘制高亮层
  return true;
}
```

**降级**：若文本匹配失败（PDF 文本层与 chunk 文本有差异），仍跳转到页码，并在抽屉中显示 `quote` 原文供人工核对。

### 5.4.1 分数展示规范（★ 强制，违反视为设计缺陷）

**唯一允许的引用相关度展示**：

```tsx
// 引用卡片相关度标签（定性三档）
const RELEVANCE_LABEL: Record<Relevance, { text: string; color: string }> = {
  high:   { text: '相关度高', color: 'green' },
  medium: { text: '相关度中', color: 'gold' },
  low:    { text: '相关度低', color: 'default' },
};

<Tag color={RELEVANCE_LABEL[citation.relevance ?? 'medium'].color}>
  {RELEVANCE_LABEL[citation.relevance ?? 'medium'].text}
</Tag>
```

**禁止清单**：

| 禁止 | 原因 |
| --- | --- |
| 显示"可信度 85%" | RRF 分数不是概率，任何百分比都是编造 |
| 显示"相关度 0.0328" | 用户无法理解 RRF 量级，且易误解为 3.28% |
| 用进度条表示 `rrf_score` | 同上 |
| 把 `cosine_similarity` 直接当百分比展示 | 语义相似度 ≠ 答案正确率 |
| 用颜色深浅表示分数高低而无文字说明 | 无障碍与可解释性差 |

**允许的调试展示**（仅 `VITE_SHOW_DEBUG_PANEL=true` 时，默认关闭）：

| 字段 | 展示名 | 说明 |
| --- | --- | --- |
| `cosine_similarity` | 语义相似度 | 保留 3 位小数，附 tooltip 解释范围 |
| `bm25_score` | 关键词分 | 保留 1 位小数 |
| `rrf_score` | 融合排名分 | 保留 4 位小数，**必须**附"排名融合分，非可信度"说明 |
| `vector_rank` / `bm25_rank` | 排名 | 整数 |
| `hit_sources` | 命中来源 | `向量` / `关键词` / `双路` |

**检索调试面板组件**（仅开发环境）：

```tsx
// components/dev/RetrievalDebugPanel.tsx
// 仅在 import.meta.env.DEV && VITE_SHOW_DEBUG_PANEL === 'true' 时渲染
<Descriptions size="small" column={1} title="检索分数（调试）">
  <Descriptions.Item label="语义相似度">
    {item.cosine_similarity?.toFixed(3) ?? '—'}
    <Tooltip title="余弦相似度，范围 [-1,1]，越高表示语义越接近" />
  </Descriptions.Item>
  <Descriptions.Item label="关键词分">
    {item.bm25_score?.toFixed(1) ?? '—'}
  </Descriptions.Item>
  <Descriptions.Item label="融合排名分">
    {item.rrf_score.toFixed(4)}
    <Tooltip title="RRF 排名融合分，仅反映排名共识，不是可信度" />
  </Descriptions.Item>
</Descriptions>
```

> **生产构建要求**：`VITE_SHOW_DEBUG_PANEL` 默认为 `false`；构建产物中调试面板代码应被 tree-shake 或条件渲染完全排除（验收时 `grep` 构建产物确认无 `rrf_score` 展示逻辑）。

### 5.5 SSE 前端状态机

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> connecting: 点击发送
    connecting --> streaming: 收到 agent_start
    connecting --> error: HTTP 错误
    streaming --> streaming: 收到 answer_delta / tool_* / citation
    streaming --> completed: 收到 done (status=succeeded)
    streaming --> degraded: 收到 done (status=degraded)
    streaming --> error: 收到 error (recoverable=false)
    streaming --> idle: 用户点击停止
    completed --> idle
    degraded --> idle
    error --> idle: 点击重试
```

### 5.6 状态设计

| 状态 | 表现 |
| --- | --- |
| 空会话 | 居中欢迎语 + 3 个示例问题（可点击填入） |
| 发送中 | 输入框禁用，显示"停止"按钮 |
| 流式接收 | 答案区显示打字光标，轨迹卡片实时更新 |
| 无引用回答 | 答案下方灰色提示"本次回答未使用资料引用" |
| 无相关资料 | 答案显示"未在资料库中找到相关内容"，建议放宽过滤条件 |
| 降级 | 顶部黄色条 + 答案区显示"检索结果直出"样式 |
| 错误 | 红色提示条 + 重试按钮 |
| 会话不存在 | 404 页面 + 返回按钮 |

### 5.7 示例问题（空会话引导）

1. "我这学期学的知识，和以前哪些课程有关？"
2. "梯度下降最早是在哪门课学的？"
3. "这门课最新版课件比上一版改了什么？"

---

## 6. 知识脉络（`/graph`）

### 6.1 页面结构

```
┌──────────────────────────────────────────────────────────────┐
│ Header: 知识脉络                                             │
├──────────┬───────────────────────────────────┬───────────────┤
│ 控制面板  │ 图谱画布（Cytoscape）              │ 详情面板       │
│          │                                   │               │
│ 根节点:   │        ○───○                      │ 节点: 梯度下降 │
│ ○ 学期    │       /     \                     │ 类别: 算法     │
│ ● 课程    │      ○       ○───○                │ 学期跨度: 2    │
│ ○ 概念    │       \     /                     │ 出现文档: 4    │
│          │        ○───○                      │ 相关概念: 5    │
│ [课程▾]   │                                   │ [查看时间线]   │
│          │                                   │               │
│ 深度: 2  │                                   │ 图例:          │
│ 置信度:  │                                   │ ─ 前置知识     │
│ [0.4 ──] │                                   │ ─ 语义相关     │
│          │                                   │ ┄ 语义相似     │
│ 关系类型: │                                   │ ─ 应用场景     │
│ ☑相关 ☑前置│                                  │               │
│ ☑应用 ☑演化│                                  │               │
└──────────┴───────────────────────────────────┴───────────────┘
```

### 6.2 组件拆分

| 组件 | 职责 |
| --- | --- |
| `GraphControls` | 根节点选择、深度、置信度滑块、关系类型过滤 |
| `GraphCanvas` | Cytoscape 实例封装（初始化、布局、事件） |
| `GraphLegend` | 图例（关系类型 → 线型/颜色） |
| `NodeDetailPanel` | 节点详情（概念/课程/学期/文档） |
| `EdgeDetailPanel` | 边详情（关系类型、置信度、证据原文） |
| `TimelineDrawer` | 概念时间线（按学期分组） |

### 6.3 Cytoscape 集成设计

```typescript
// 设计示意（非实现代码）
const cy = cytoscape({
  container: ref.current,
  elements: { nodes, edges },
  style: [
    { selector: 'node[type="concept"]', style: { shape: 'ellipse', 'background-color': 'data(color)', width: 'data(size)', height: 'data(size)', label: 'data(label)', 'font-size': 12 } },
    { selector: 'edge[line_style="dashed"]', style: { 'line-style': 'dashed' } },
    { selector: 'edge[type="prerequisite_of"]', style: { width: 3, 'line-color': '#fa8c16', 'target-arrow-shape': 'triangle' } },
    { selector: '.highlighted', style: { 'border-width': 4, 'border-color': '#ff4d4f' } },
  ],
  layout: { name: 'cose', idealEdgeLength: 100, animate: false },
});
```

**性能优化**：
- 节点 > 200 时关闭动画。
- `hideEdgesOnViewport: true`。
- 使用 `cy.batch()` 批量更新高亮。

### 6.4 状态设计

| 状态 | 表现 |
| --- | --- |
| Loading | 画布中央 Loading |
| Empty（无概念） | "还没有知识脉络，请先上传并解析资料" |
| Empty（该课程无概念） | "该课程暂无概念，可尝试重新抽取" |
| 节点过多 | 显示"已裁剪至 300 个节点"提示 |
| Error | 错误提示 + 重试 |

---

## 7. 版本追踪（`/versions`）

### 7.1 页面结构

```
┌──────────────────────────────────────────────────────────────┐
│ Header: 版本追踪                                             │
├──────────────────────────────────────────────────────────────┤
│ 文档列表（有 ≥2 版本的文档）                                  │
│ ┌──────────────────────────────────────────────────────────┐ │
│ │ 📄 数据结构课件    3 个版本    [对比]                     │ │
│ │ 📄 机器学习课件    2 个版本    [对比]                     │ │
│ └──────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────┘
```

### 7.2 版本对比详情（`/versions/:documentId`）

```
┌──────────────────────────────────────────────────────────────┐
│ 数据结构课件                                                  │
│ 版本: [v1 ▾]  →  [v3 ▾]              [生成对比]              │
├──────────────────────────────────────────────────────────────┤
│ 统计: 新增 12 · 删除 3 · 修改 5                               │
│ 摘要: 第 3 版新增了第 7 章图算法内容...                       │
├──────────────────────────────────────────────────────────────┤
│ 差异列表                                                      │
│ ┌──────────────────────────────────────────────────────────┐ │
│ │ + 新增  第7章 图  P88                                     │ │
│ │   7.4 最短路径：Dijkstra 算法的时间复杂度为 O(E log V)... │ │
│ ├──────────────────────────────────────────────────────────┤ │
│ │ ~ 修改  第3章 树  P25                                     │ │
│ │   - 二叉树的高度为节点数的对数。                           │ │
│ │   + 二叉树的高度在最坏情况下为 O(n)，平均为 O(log n)。     │ │
│ ├──────────────────────────────────────────────────────────┤ │
│ │ - 删除  第2章 线性表  P15                                 │ │
│ │   顺序表的插入操作平均需要移动 n/2 个元素。                │ │
│ └──────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────┘
```

### 7.3 组件拆分

| 组件 | 职责 |
| --- | --- |
| `VersionDocumentList` | 有多个版本的文档列表 |
| `VersionSelector` | 版本下拉选择 |
| `DiffStats` | 统计数字卡片 |
| `DiffSummary` | 变更摘要 |
| `DiffList` | 差异列表 |
| `DiffItem` | 单条差异（新增/删除/修改） |

### 7.4 状态设计

| 状态 | 表现 |
| --- | --- |
| Empty（无多版本文档） | "还没有多个版本的文档。上传同一资料的新版本后即可对比。" |
| 计算中 | "正在比较..." + Loading |
| 单版本 | 提示"该文档仅有一个版本" |
| LLM 不可用 | 摘要区显示统计式摘要 + "AI 摘要不可用" |

---

## 8. 系统设置（`/settings`）

### 8.1 页面结构

```
┌──────────────────────────────────────────────────────────────┐
│ Header: 系统设置                                             │
├──────────────────────────────────────────────────────────────┤
│ ┌─ 服务状态 ────────────────────────────────────────────────┐│
│ │ 数据库        ● 正常   2 ms                               ││
│ │ 向量库        ● 正常   8 ms   28,451 条                   ││
│ │ 向量模型      ● 正常   Qwen3-Embedding-0.6B (cuda)        ││
│ │ AI 服务       ● 正常   已配置  ****a1b2                   ││
│ └───────────────────────────────────────────────────────────┘│
│ ┌─ 检索配置（只读） ────────────────────────────────────────┐│
│ │ 向量召回 20 · BM25 召回 20 · 融合保留 8 · RRF k=60        ││
│ └───────────────────────────────────────────────────────────┘│
│ ┌─ 智能体配置（只读） ──────────────────────────────────────┐│
│ │ 最大工具调用 6 · 最大重试 2 · 工具调用模式 auto           ││
│ └───────────────────────────────────────────────────────────┘│
│ ┌─ 使用统计 ────────────────────────────────────────────────┐│
│ │ 今日调用 47 次 · 累计 tokens 128,400                      ││
│ └───────────────────────────────────────────────────────────┘│
│ ┌─ 安全说明 ────────────────────────────────────────────────┐│
│ │ ⓘ API 密钥仅存储于服务器端环境变量，前端无法访问。         ││
│ │ ⓘ 检索片段会发送至 DeepSeek API 用于生成答案。            ││
│ │ ⓘ 本系统不是完全本地化系统，不提供完全隐私保护。           ││
│ └───────────────────────────────────────────────────────────┘│
└──────────────────────────────────────────────────────────────┘
```

### 8.2 安全设计约束（关键）

| 约束 | 说明 |
| --- | --- |
| **无密钥输入框** | 前端不提供任何填写 API Key 的界面 |
| **仅展示状态** | `deepseek.configured`（bool）+ `key_masked`（末 4 位） |
| **不可修改** | 配置只能通过服务器 `.env` 修改，前端只读 |
| **明示风险** | 必须展示"检索片段会发送至 DeepSeek API"的说明；完整声明文本以 [02 §9.7](./02-system-architecture.md#97-隐私与合规声明必须原样保留) 为唯一权威来源，前端不得自行改写 |

> **措辞约束**：设置页 `SecurityNotice` 组件中的隐私说明，必须逐字采用 02 §9.7 的声明文本，不得简写或改写。上述 ASCII 草图为版面示意，最终文案以权威文本为准。

### 8.3 组件拆分

| 组件 | 职责 |
| --- | --- |
| `HealthPanel` | 组件状态列表 |
| `ConfigPanel` | 只读配置展示 |
| `UsagePanel` | 使用统计 |
| `SecurityNotice` | 安全说明卡片 |
| `StatusDot` | 状态圆点（绿/黄/红） |

---

## 9. Zustand 状态设计

### 9.1 Store 划分

| Store | 文件 | 职责 |
| --- | --- | --- |
| `useAppStore` | `stores/appStore.ts` | 全局状态（健康、统计、侧栏折叠、主题） |
| `useLibraryStore` | `stores/libraryStore.ts` | 学期/课程/文档 |
| `useChatStore` | `stores/chatStore.ts` | 会话、消息、流式状态、轨迹 |
| `useGraphStore` | `stores/graphStore.ts` | 图谱数据、选中节点、过滤条件 |
| `useCitationStore` | `stores/citationStore.ts` | 引用抽屉状态 |
| `useVersionStore` | `stores/versionStore.ts` | 版本列表、diff 结果 |

### 9.2 `useLibraryStore` 设计

```typescript
interface LibraryState {
  semesters: Semester[];
  courses: Course[];
  documents: DocumentListItem[];
  selectedSemesterId: string | null;
  selectedCourseId: string | null;
  selectedDocumentId: string | null;
  loading: { semesters: boolean; courses: boolean; documents: boolean };
  error: string | null;

  // actions
  fetchSemesters: () => Promise<void>;
  fetchCourses: (semesterId: string) => Promise<void>;
  fetchDocuments: (courseId: string, filters?: DocumentFilters) => Promise<void>;
  selectSemester: (id: string) => void;
  selectCourse: (id: string) => void;
  createSemester: (data: SemesterCreate) => Promise<Semester>;
  updateSemester: (id: string, data: Partial<SemesterCreate>) => Promise<void>;
  deleteSemester: (id: string) => Promise<void>;
  // ... courses / documents 类似
  uploadDocument: (file: File, meta: UploadMeta, onProgress: (p: number) => void) => Promise<UploadResult>;
  refreshDocumentStatus: (documentId: string) => Promise<void>;
}
```

### 9.3 `useChatStore` 设计（核心）

```typescript
type StreamStatus = 'idle' | 'connecting' | 'streaming' | 'completed' | 'degraded' | 'error';

interface ChatState {
  sessions: SessionSummary[];
  activeSessionId: string | null;
  messages: ChatMessage[];
  streamingContent: string;
  streamStatus: StreamStatus;
  currentRunId: string | null;
  agentSteps: AgentStep[];          // 实时轨迹
  citations: Citation[];            // 当前回答的引用
  graphHighlightIds: string[];
  degradedReason: string | null;
  error: string | null;
  abortController: AbortController | null;

  // actions
  fetchSessions: () => Promise<void>;
  createSession: (title?: string) => Promise<Session>;
  selectSession: (id: string) => Promise<void>;
  renameSession: (id: string, title: string) => Promise<void>;
  deleteSession: (id: string) => Promise<void>;
  sendMessage: (question: string, filters?: ChatFilters) => Promise<void>;
  stopStreaming: () => void;
  resetStream: () => void;
}
```

**SSE 事件处理**（在 `sendMessage` 内）：

```typescript
const handlers: SseHandlers = {
  agent_start: (d) => set({ currentRunId: d.run_id, streamStatus: 'streaming', degradedReason: null }),
  plan_ready: (d) => set((s) => ({ agentSteps: [...s.agentSteps, { type: 'plan', intent: d.intent, plan: d.plan }] })),
  tool_start: (d) => set((s) => ({ agentSteps: [...s.agentSteps, { ...d, status: 'running' }] })),
  tool_result: (d) => set((s) => ({ agentSteps: s.agentSteps.map(st => st.step === d.step ? { ...st, ...d } : st) })),
  retrieval_result: (d) => set({ retrievalInfo: d }),
  citation: (d) => set((s) => ({ citations: [...s.citations, d] })),
  graph_update: (d) => set({ graphHighlightIds: d.highlight_ids }),
  answer_delta: (d) => set((s) => ({ streamingContent: s.streamingContent + d.delta })),
  error: (d) => set({ error: d.message }),
  done: (d) => set({ streamStatus: d.degraded ? 'degraded' : 'completed', degradedReason: d.degraded_reason ?? null }),
};
```

### 9.4 `useGraphStore` 设计

```typescript
interface GraphState {
  elements: { nodes: GraphNode[]; edges: GraphEdge[] };
  meta: GraphMeta | null;
  rootType: 'semester' | 'course' | 'concept' | 'document';
  rootId: string | null;
  depth: number;
  minConfidence: number;
  relationTypes: RelationType[];
  selectedNodeId: string | null;
  selectedEdgeId: string | null;
  loading: boolean;
  error: string | null;

  fetchGraph: () => Promise<void>;
  selectNode: (id: string | null) => void;
  selectEdge: (id: string | null) => void;
  highlightNodes: (ids: string[]) => void;
  setFilters: (f: Partial<GraphFilters>) => void;
}
```

### 9.5 状态持久化

| Store | 持久化 | 内容 |
| --- | --- | --- |
| `useAppStore` | ✅ localStorage | 侧栏折叠、主题、最近访问页面 |
| `useGraphStore` | ✅ localStorage | 图谱过滤条件（不含数据） |
| `useChatStore` | ❌ | 会话从后端加载 |
| `useLibraryStore` | ❌ | 每次进入重新拉取 |
| `useCitationStore` | ❌ | 临时状态 |

> **禁止**：任何 Store 不得持久化 API Key、完整对话内容到 localStorage（隐私）。

---

## 10. API 调用关系

### 10.1 页面 → API 映射

| 页面 | API 调用 |
| --- | --- |
| `/dashboard` | `GET /system/stats`、`GET /documents?page_size=8&sort=created_at:desc`、`GET /graph`（概览） |
| `/library` | `GET /semesters`、`GET /courses?semester_id=`、`GET /documents?course_id=`、`POST /documents/upload`、`GET /tasks/{id}` |
| `/library/documents/:id` | `GET /documents/{id}`、`GET /documents/{id}/chunks`、`GET /documents/{id}/citations` |
| `/chat` | `GET /sessions`、`POST /sessions`、`POST /chat/stream`（SSE）、`GET /sessions/{id}`、`GET /citations/{id}`、`GET /graph`、`GET /agent/runs/{id}` |
| `/graph` | `GET /graph`、`GET /graph/concepts/{id}`、`GET /graph/concepts/{id}/timeline`、`GET /graph/relations/{id}` |
| `/versions` | `GET /documents`（筛选 version_count≥2） |
| `/versions/:id` | `GET /documents/{id}`、`GET /documents/{id}/diff` |
| `/settings` | `GET /health`、`GET /system/settings`、`GET /system/stats` |

### 10.2 轮询策略

| 场景 | 接口 | 间隔 | 停止条件 |
| --- | --- | --- | --- |
| 文档入库进度 | `GET /tasks/{id}` | 2 s | `succeeded`/`failed`/`canceled`，或超 5 分钟 |
| 文档列表状态刷新 | `GET /documents?course_id=` | 5 s（仅当有非 ready 文档） | 全部 ready |
| 健康检查 | `GET /health` | 30 s（设置页） | 离开页面 |

> **注意**：不使用 WebSocket；轮询足以满足演示需求，且实现简单。

---

## 11. TypeScript 类型约定

### 11.1 类型文件组织

```
frontend/src/types/
├── api.ts          # 通用信封、错误、分页
├── semester.ts
├── course.ts
├── document.ts
├── chat.ts
├── citation.ts
├── graph.ts
├── agent.ts
├── version.ts
├── system.ts
└── index.ts        # 统一导出
```

### 11.2 通用类型

```typescript
// api.ts
export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface ApiError {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown> | null;
    request_id?: string;
  };
}

export type ISODateTime = string;   // "2026-12-19T05:21:59Z"
export type ISODate = string;       // "2024-09-02"
```

### 11.3 核心类型

```typescript
// semester.ts
export interface Semester {
  id: string;
  name: string;
  academic_year: string;
  term_no: 1 | 2 | 3;
  start_date: ISODate | null;
  end_date: ISODate | null;
  note: string | null;
  course_count: number;
  document_count: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

// course.ts
export interface Course {
  id: string;
  semester_id: string;
  semester_name?: string;
  name: string;
  code: string | null;
  teacher: string | null;
  credit: number | null;
  sort_order: number;
  description: string | null;
  document_count: number;
  concept_count: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

// document.ts
export type DocumentStatus = 'pending' | 'parsing' | 'chunking' | 'embedding' | 'ready' | 'failed';
export type DocType = 'slide' | 'note' | 'paper' | 'exercise' | 'other';

export interface DocumentVersionSummary {
  id: string;
  version_no: number;
  file_name: string;
  file_ext: 'pdf' | 'docx' | 'md' | 'txt';
  file_size: number;
  status: DocumentStatus;
  page_count: number | null;
  chunk_count: number;
  parent_chunk_count?: number;
  char_count?: number | null;
  parser_version?: string | null;
  error_message: string | null;
  created_at: ISODateTime;
  ready_at?: ISODateTime | null;
}

export interface DocumentListItem {
  id: string;
  course_id: string;
  course_name: string;
  semester_id: string;
  semester_name: string;
  title: string;
  doc_type: DocType;
  version_count: number;
  current_version: DocumentVersionSummary | null;
  deleted_at: ISODateTime | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

// chat.ts
export type ChatRole = 'user' | 'assistant' | 'system';
export type MessageStatus = 'streaming' | 'completed' | 'failed' | 'degraded';
export type AgentIntent = 'search' | 'trace' | 'compare' | 'locate' | 'apply' | 'chat';

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  status: MessageStatus;
  agent_run_id: string | null;
  token_count?: number | null;
  latency_ms?: number | null;
  created_at: ISODateTime;
  citations?: CitationSummary[];
}

// citation.ts
/**
 * 相关度定性分档。**不是**百分比，**不是**可信度。
 * 由后端根据 cosine_similarity 分档得到（阈值见 04 §3.4.1，待校准）。
 */
export type Relevance = 'high' | 'medium' | 'low';

export interface CitationSummary {
  citation_index: number;
  citation_id: string;
  document_title: string;
  page_no: number | null;
  semester_name?: string | null;
  course_name?: string | null;
  quote?: string;
  relevance?: Relevance;
}

export interface Citation extends CitationSummary {
  message_id: string;
  chunk_id: string | null;
  document: { id: string; title: string; doc_type: DocType };
  version: { id: string; version_no: number; file_ext: string };
  semester: { id: string; name: string };
  course: { id: string; name: string };
  section_path: string | null;
  char_offset_start: number | null;
  char_offset_end: number | null;
  is_valid: boolean;
  file_available: boolean;
  file_url: string | null;
  created_at: ISODateTime;
}

// search.ts
/**
 * 检索结果项。
 *
 * ★ 分数语义（禁止混用，详见 04 §3.4.1）：
 * - cosine_similarity: [-1,1]，语义相似度，**不是**可信度
 * - cosine_distance:   [0,2]，= 1 - cosine_similarity
 * - bm25_score:        [0,+∞)，无上界，不可跨查询比较
 * - rrf_score:         (0, ~0.0328]，**排名融合分数**，禁止显示为百分比
 */
export interface SearchResultItem {
  chunk_id: string;
  parent_id: string | null;
  content: string;
  context: string | null;
  /** 余弦相似度 [-1,1]；仅向量路命中时有值 */
  cosine_similarity: number | null;
  /** 余弦距离 [0,2]；= 1 - cosine_similarity */
  cosine_distance: number | null;
  /** BM25 分数 [0,+∞)；仅 BM25 路命中时有值 */
  bm25_score: number | null;
  /** RRF 排名融合分数；理论上界约 0.0328 */
  rrf_score: number;
  vector_rank: number | null;
  bm25_rank: number | null;
  hit_sources: Array<'vector' | 'bm25'>;
  semester: { id: string; name: string };
  course: { id: string; name: string };
  document: { id: string; title: string };
  version: { id: string; version_no: number };
  page: number | null;
  section: string | null;
  doc_type: DocType;
}

// agent.ts
export type StepType = 'node' | 'tool' | 'llm' | 'retrieval';
export type StepStatus = 'running' | 'succeeded' | 'failed' | 'skipped';

export interface AgentStep {
  step_index: number;
  step_type: StepType;
  node_name: string | null;
  node_label?: string | null;
  tool_name: string | null;
  tool_label?: string | null;
  input_json: Record<string, unknown> | null;
  output_summary: string | null;
  status: StepStatus;
  latency_ms: number | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  summary: string | null;
}

export interface AgentRun {
  id: string;
  session_id: string;
  intent: AgentIntent | null;
  status: 'running' | 'succeeded' | 'failed' | 'degraded';
  tool_call_count: number;
  retry_count: number;
  llm_call_count: number;
  total_tokens: number;
  total_latency_ms: number | null;
  degraded_reason: string | null;
  created_at: ISODateTime;
  finished_at: ISODateTime | null;
  steps: AgentStep[];
}

// graph.ts
export type GraphNodeType = 'semester' | 'course' | 'document' | 'concept';
export type RelationType = 'belongs_to_semester' | 'belongs_to_course' | 'appears_in'
  | 'related_to' | 'prerequisite_of' | 'applied_in' | 'evolves_to' | 'part_of';

export interface GraphNodeData {
  id: string;
  label: string;
  type: GraphNodeType;
  category?: string;
  importance?: number;
  semester_span?: number;
  document_count?: number;
  color: string;
  size: number;
  [key: string]: unknown;
}

export interface GraphEdgeData {
  id: string;
  source: string;
  target: string;
  label: string;
  type: RelationType;
  confidence: number;
  judge_method: 'cooccurrence' | 'embedding' | 'llm' | 'rule' | 'manual';
  has_evidence: boolean;
  cross_semester: boolean;
  line_style: 'solid' | 'dashed' | 'dotted';
  line_width: number;
  color: string;
}
```

### 11.4 SSE 事件类型

```typescript
// chat.ts
export interface SseEventMap {
  agent_start: { run_id: string; session_id: string; user_message_id: string; degraded_mode: boolean };
  plan_ready: { intent: AgentIntent; confidence: number; plan: Array<{ step: number; tool: string; args_summary: string }> };
  tool_start: { step: number; tool: string; args_summary: string };
  tool_result: { step: number; tool: string; ok: boolean; summary: string; latency_ms: number; count?: number };
  retrieval_result: { total: number; top_k: number; filters: Record<string, unknown> };
  citation: CitationSummary;
  graph_update: { highlight_ids: string[]; mode: 'highlight' | 'replace' };
  answer_delta: { delta: string };
  error: { code: string; message: string; recoverable: boolean };
  done: {
    run_id: string; message_id: string;
    status: 'succeeded' | 'failed' | 'degraded';
    total_latency_ms: number; total_tokens: number;
    tool_call_count: number; degraded: boolean; degraded_reason?: string | null;
  };
}

export type SseHandlers = Partial<{ [K in keyof SseEventMap]: (data: SseEventMap[K]) => void }>;
```

### 11.5 类型与契约一致性

| 保障措施 | 说明 |
| --- | --- |
| 手工对齐 | 本阶段 TypeScript 类型与 07 API 契约手工对齐 |
| 阶段三自动生成 | 用 `openapi-typescript` 从 `openapi.yaml` 生成，替换手写类型 |
| CI 校验 | 生成后 `git diff` 应为空（防止契约与类型漂移） |

---

## 12. 基础交互流程

### 12.1 上传资料

```mermaid
sequenceDiagram
    participant U as 用户
    participant UI as UploadModal
    participant S as LibraryStore
    participant API as 后端

    U->>UI: 选择文件 + 填表单
    UI->>S: uploadDocument(file, meta)
    S->>API: POST /documents/upload (FormData)
    API-->>S: 201 {document, version, task, duplicate}
    alt duplicate
        S-->>UI: 提示"文件已存在"
    else 新文件
        S->>S: 文档加入列表 (status=pending)
        loop 每 2s
            S->>API: GET /tasks/{task_id}
            API-->>S: {status, stage, progress}
            S-->>UI: 更新进度
        end
        S->>API: GET /documents?course_id=
        API-->>S: 最新列表
        S-->>UI: 刷新
    end
```

### 12.2 提问与流式回答

```mermaid
sequenceDiagram
    participant U as 用户
    participant CI as ChatInput
    participant CS as ChatStore
    participant API as 后端
    participant TR as TracePanel
    participant GR as GraphView
    participant CD as CitationDrawer

    U->>CI: 输入问题 + 回车
    CI->>CS: sendMessage(question)
    CS->>CS: 追加用户消息, status=connecting
    CS->>API: POST /chat/stream (fetch + ReadableStream)
    API-->>CS: agent_start
    CS->>CS: 创建助手消息占位, status=streaming
    API-->>CS: plan_ready
    CS->>TR: 显示意图与计划
    API-->>CS: tool_start
    CS->>TR: 卡片 loading
    API-->>CS: tool_result
    CS->>TR: 卡片完成
    API-->>CS: retrieval_result
    CS->>TR: 显示召回数
    API-->>CS: graph_update
    CS->>GR: 高亮节点
    loop 流式
        API-->>CS: answer_delta
        CS->>CS: 追加 streamingContent
    end
    API-->>CS: citation
    CS->>CS: 加入 citations 数组
    API-->>CS: done
    CS->>CS: 固化消息, status=completed
    U->>CS: 点击引用角标
    CS->>CD: 打开抽屉
    CD->>API: GET /citations/{id}
    API-->>CD: 引用详情
    CD->>CD: 渲染 PDF 并跳转高亮
```

---

## 13. 视觉与交互规范（简）

| 项 | 规范 |
| --- | --- |
| 主色 | Ant Design 默认蓝 `#1677ff` |
| 语义色 | 成功 `#52c41a`、警告 `#faad14`、错误 `#ff4d4f`、信息 `#1677ff` |
| 图谱色 | 学期 `#722ed1`、课程 `#52c41a`、文档 `#13c2c2`、概念 `#1890ff` |
| 字体 | 系统默认（`-apple-system, "PingFang SC", "Microsoft YaHei"`） |
| 圆角 | 8px（卡片）、6px（按钮） |
| 间距 | 8 / 12 / 16 / 24 四档 |
| 图标 | Lucide React，统一 16px / 20px |
| 加载 | 骨架屏优先于 Spinner |
| 空状态 | 插画 + 文案 + 主按钮 |
| 错误 | 内联提示（不阻断）优先于弹窗 |

---

## 14. 无障碍与响应式（简）

| 项 | 要求 |
| --- | --- |
| 键盘可达 | 所有交互元素可 Tab 聚焦 |
| 对比度 | 正文 ≥ 4.5:1 |
| 响应式断点 | ≥1280 三栏；1024~1280 收起右侧；<1024 单栏（侧栏抽屉化） |
| 演示分辨率 | 1920×1080 为主，兼容 1366×768 |

---

## 15. 待确认事项

| 编号 | 事项 |
| --- | --- |
| Q-06 | 右侧知识面板在 `/chat` 是否默认展开（占用宽度） |
| Q-07 | 是否需要暗色主题（增加工作量，P2） |
| Q-08 | DOCX 引用定位只显示文本片段是否可接受 |
| Q-09 | 是否需要"资料搜索"独立页面（当前在资料管理内） |
| Q-36 | P0 是否接受"无独立设置页"（隐私与状态移入首页） |
| Q-37 | P1 登录页采用 `httpOnly` Cookie 还是 `localStorage` + Bearer |

---

## 16. 多用户与认证预留（★ P1 启用，P0 不实现）

### 16.1 P0 阶段的前端行为

| 项 | P0 行为 |
| --- | --- |
| 登录页 | **不实现**，`/login` 路由不存在 |
| 路由守卫 | **不实现**，所有页面直接可访问 |
| 用户信息展示 | 不显示用户名/头像（无用户概念） |
| API 请求 | 不带 `Authorization` 头 |
| 状态管理 | 无 `authStore` |

> **明确**：P0 阶段前端**不应**出现任何"登录""我的账号""退出登录"入口。半成品鉴权比没有鉴权更危险（会给用户虚假的安全感）。

### 16.2 P1 前端设计方案（预留，本期不实现）

#### 16.2.1 新增路由

| 路径 | 页面 | 布局 | 说明 |
| --- | --- | --- | --- |
| `/login` | 登录 | `AuthLayout` | 用户名 + 密码 |
| `/register` | 注册 | `AuthLayout` | 用户名 + 密码 + 确认密码 |

**明确不做**：短信验证、邮箱验证、第三方登录（微信/GitHub）、忘记密码、记住我（可用 24 h token 代替）。

#### 16.2.2 认证状态管理

```typescript
// stores/authStore.ts（P1）
interface AuthState {
  user: UserPublic | null;
  token: string | null;
  status: 'idle' | 'loading' | 'authenticated' | 'unauthenticated';
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  restore: () => Promise<void>;   // 启动时用已有 token 调 /auth/me
}

interface UserPublic {
  id: string;
  username: string;
  display_name: string | null;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}
```

**Token 存储方案对比**：

| 方案 | 优点 | 缺点 | 建议 |
| --- | --- | --- | --- |
| `httpOnly` Cookie | 防 XSS 读取 | 需处理 CSRF；跨端口开发时 CORS 复杂 | 生产优先 |
| `localStorage` + `Authorization: Bearer` | 实现简单；跨端口无碍 | XSS 可读取 | **开发/演示采用** |

> **本项目选择**：单机部署、无第三方脚本，XSS 风险低，采用 `localStorage` + Bearer 以降低实现复杂度。**待队长确认（Q-37）**。

#### 16.2.3 路由守卫

```tsx
// components/auth/RequireAuth.tsx（P1）
function RequireAuth({ children }: { children: React.ReactNode }) {
  const { status } = useAuthStore();
  const location = useLocation();
  if (status === 'loading' || status === 'idle') return <FullPageSpin />;
  if (status === 'unauthenticated') {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }
  return <>{children}</>;
}
```

**包裹范围**：所有业务路由（`/dashboard`、`/library`、`/chat`、`/graph`、`/versions`、`/settings`）；`/login`、`/register` 不包裹。

#### 16.2.4 API 层改造

```typescript
// api/client.ts（P1 改造点）
client.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token;
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

client.interceptors.response.use(
  (r) => r,
  (error) => {
    if (error.response?.status === 401) {
      useAuthStore.getState().logout();
      // 跳转登录页
    }
    return Promise.reject(error);
  },
);
```

**SSE 请求**（`fetch` + `ReadableStream`）需单独加 header：

```typescript
fetch('/api/v1/chat/stream', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  },
  body: JSON.stringify(payload),
});
```

#### 16.2.5 布局变化

| 组件 | P1 变更 |
| --- | --- |
| `MainLayout` 侧边栏底部 | 增加用户菜单（显示名 + 退出登录） |
| `AuthLayout` | 新增：居中卡片布局，无侧边栏 |

#### 16.2.6 P0 → P1 的前端改造工作量估算

| 任务 | 工时（估） |
| --- | --- |
| 登录页 + 注册页 | 4 h |
| `authStore` + token 管理 | 2 h |
| 路由守卫 | 1 h |
| API 拦截器改造（含 SSE） | 2 h |
| 用户菜单与布局调整 | 1 h |
| 测试 | 2 h |
| **合计** | **约 12 h** |

> 这就是"P1 视进度实现"的成本。若 P0 阶段把 `user_id` 与接口形状预留好，P1 只需这 12 h；否则需额外 8~12 h 做数据迁移。

---

## 17. 相关文档

- [07 API 契约](./07-api-contract.md)
- [06 知识脉络设计 §9](./06-knowledge-graph-design.md)（Cytoscape 格式）
- [09 工程结构](./09-project-structure.md)
- [10 开发规范](./10-development-standards.md)
- [Mock 数据](../contracts/mock/)

## 18. R7 前端增量（2026-12-31）

- 先修关系表单 `PrerequisiteForm` 不再提供/提交人工 `confidence`；新增必选的人工核对复选框（原文必须明确表达依赖），提交 `human_confirmed=true` 请求。提交后由服务端定位原句并执行确定性必要条件与结构化语义判定；前端只展示接口成功响应的 `assessment.sentence`、服务端 `final_confidence` 与失败消息，若判定器未授权/不可用则显示失败且不刷新关系。Mock/只读模式仍禁止写入。相关 Vitest 覆盖“未确认不可提交、请求字段为 human_confirmed、服务端 assessment 展示”。
- 类型 `PrerequisiteCreate`/`PrerequisiteMutationResponse`/`RelationDetail` 同步 OpenAPI：不含客户端 confidence，包含可选 assessment 与 `verification_status`；`ConceptOccurrence.quote_kind` 可选。
