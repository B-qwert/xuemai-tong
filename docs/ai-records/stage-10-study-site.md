# 阶段十 · 资料 → 自足式学习网页（文档链路）

## 2027-01-02 任务：在现有资料管理中接入学习网页生成、缓存、导出与导入

- 使用工具：DeepSeek Harness（deepseek-v4.1-flash）；Playwright 驱动本机 Microsoft Edge；Python 3.12 项目 `.venv`；Node.js 24.16；Ruff、pytest、ESLint、tsc、Vite、Vitest。
- 任务：为已解析就绪的 PDF/DOCX/MD/TXT 资料生成固定模板的自包含学习网页；按原章节顺序重新组织通俗讲解，保留题目相邻关系、原答案与 AI 预生成折叠解答；按源文件 SHA-256 + 流水线版本缓存；导出/安全导入学习包 ZIP。
- 输入上下文：`AGENTS.md`、`docs/planning/feature-ideas-2027-01.md`、本地参考实现 `gaoshu-demo` 的 `content.md`/`build.mjs` 及成品参考（只读，仓库外）、现有解析/LLM/预算/资料服务/前端资料库与详情页代码、`docs/architecture/03-database-design.md`、`07-api-contract.md`、`docs/contracts/openapi.yaml`。
- 输出（主要新增/修改）：
  - 契约与设计：`docs/contracts/openapi.yaml`、`docs/architecture/07-api-contract.md`、`docs/architecture/03-database-design.md`。
  - 后端：`app/models/study_site.py`、`app/schemas/study_site.py`、`app/services/study_site/{source,generator,template,package,service,errors}.py`、模板 `templates/site.css|site.js`、离线 KaTeX 资源 `vendor/katex/`、`app/api/v1/study_sites.py`；模型注册、路由、配置与资料摘要透出做最小接入。
  - 测试：`tests/unit/test_study_site.py`、`tests/unit/study_site_helpers.py`、`tests/api/test_study_sites_api.py`，以及契约/schema 相关既有断言的数量更新。
  - 前端：`src/types/library.ts`、`src/api/{client,studySites}.ts`、`src/components/library/{StudySiteActions,ImportStudyPackageModal}.tsx` 及 CSS、`src/pages/{LibraryPage,DocumentDetailPage}.tsx`、`LibraryPage.module.css`、`src/mock/mockDatabase.ts`。
- 实现要点：
  - 模型只输出结构化讲解块与题目解答；源题目、原答案、归属位置、图片归属与页面布局均由确定性代码处理并校验；不达标（漏覆盖、漏解答、伪造锚点等）不落库。
  - 复用 `chat_service.paid_client_if_authorized_else_none()` 门禁、`SqliteBatchBudget` 与每次 `TaskBudget`；真实请求只经 `DeepSeekClient`。
  - 页面模板转义模型内容、禁用 Markdown 链接/图片语法与原始 HTML；KaTeX CSS/JS/全部 woff2 字体内联，图片以 data URI 内联，不依赖外网。
  - ZIP 导入先完整校验路径/符号链接/加密/大小/manifest 哈希/schema/引用一致性，再用固定模板重建页面；导入包的 `index.html` 不作为可信页面使用。导入的“学习网页”占位资料无版本、无 chunks，不进入检索/问答/图谱。
- 人工修改 / 调试修正：
  - 修复真实调用发现的模板缺陷：`$$...$$` 公式 HTML 含 `\frac`、`\Delta` 等反斜杠，作为 `re.sub` 替换字符串时被当作转义序列导致 `re.error`；改为函数替换并加回归测试。
  - 修复 Markdown 解析器丢失图片地址/有序题号的问题：从原始 Markdown 块扫描图片与题号线索，并区分知识区与题区。
- 验证方式与结果：
  - 后端：`.\.venv\Scripts\ruff.exe check .` 通过；`ruff format --check .` 191 个文件已格式化；相关/新增/契约/schema 测试 **292 passed**。
  - 后端全量：`pytest -q -p no:cacheprovider` 收集 **1777** 项，**1758 passed、5 failed、14 skipped**。5 项失败均为既有“真实库必须为空/无测试痕迹”的历史污染检查，因本机原有本地库已有 8 份资料/75 个 chunks 等而失败，与本次功能无关；本次未改动真实库。
  - 前端：`npm run lint` 通过（exit 0）；`npm run typecheck` 通过（exit 0）；`npm run build` 通过（exit 0，Vite 构建成功）。`npm run test:run` 为 **175 passed / 66 failed / 241**（20 个测试文件失败）；失败为既有 UI 简化后未同步的旧断言（如仍期待“资料管理”“版本记录”“引用记录”“Mock 模拟模式”等旧文案），未修改这些无关测试。
  - 真实 Edge + 真实 FastAPI + 真实 DeepSeek 验收（独立临时库，未污染真实资料库）：
    - 真实调用 **2 次**：第 1 次模型返回成功但模板公式转义缺陷导致未落库；修复后第 2 次生成成功（页面 3 章、3 个知识块、2 道原题、1 张内联图片）。持久化预算台账记录 2 行：输入 1748 tokens/次，输出 1820、2274 tokens；之后页面打开、展开答案、导出、缓存命中、删除缓存后导入、重复导入、损坏 ZIP 拒绝均为 **0 次新增调用**。
    - 浏览器（Edge/Playwright）验证生成进度与禁用、打开、答案默认折叠/点击展开、原资料自带答案与 AI 解答并列、页面 AI 提示；真实导出 ZIP 587,796 字节；删除独立验收库的 `study_sites` 行后，通过资料库“导入学习包 ZIP”弹窗选择接收课程导入（201，`llm_calls=0`）；重复导入 200 `duplicate=true`；非 zip 前端拦截；伪 zip / 损坏 zip 均 422 `STUDY_PACKAGE_INVALID` 且无半成品记录。续验 34 条断言全部通过。
    - 手机宽度 390px：学习网页与导入页面 `scrollWidth=390`，卡片/图片/公式容器无整页横向溢出；独立导航切换为移动目录。
    - ZIP 校验：`manifest.json`/`site.json`/`index.html`/`assets/img-01.png` 齐全，manifest 列出的每个文件大小与 SHA-256 均核对一致；site.json 中两题分别在 `b-2-1`/`b-3-1` 知识块后，原答案保留，来源锚点保留，AI 元信息与提示存在。
    - 断网 Edge 以 `file://` 打开解压的 `index.html`：KaTeX 83 处渲染、0 失败；图片 1920×720 成功解码；答案默认折叠、点击可展开；只加载 HTML 自身；13 条断言全部通过。
    - 验收截图/日志/导出包保存在仓库外的验收目录 `study-site-verification/`（`screenshots/`、`downloads/study-package-export.zip`、`ui-verification*.log`、`package-verification.json`、`offline-verification.json`），不随仓库提交。当前模型不支持读图，截图未由模型目视复核，界面结论来自浏览器 DOM/计算样式/几何测量与 PNG 尺寸检查。
- 遗留 / 边界：
  - 视频链路未实现（仅预留 `source_type=video`；导入视频包返回不支持）；扫描件 OCR、复杂公式 OCR 不做（无文本资料返回中文 422）。
  - 版本或文件内容变化时整页重生成并更新缓存，未实现仅重生成单个知识块的细粒度接口；单页最多 8 批、每批 6000 字符（配置可调，超限拒绝并提示）。
  - Mock 模式不伪造学习网页，调用相关接口会提示切换真实 API。
  - 真实库下次启动时会由既有 `create_all` 自动补建 `study_sites` 表；本次未对真实库执行迁移写入。
  - 交接时未进行 Git add / commit / push / PR；后续由 `feature/leader-study-site` 分支提交并推送，未创建 PR。
