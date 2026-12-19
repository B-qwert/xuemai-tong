# Docker 部署设计（草案）

> ⚠️ **本文档是设计草案，不是可运行配置。**
>
> | 项 | 状态 |
> | --- | --- |
> | 设计文档 | ✅ 本文档 |
> | `docker-compose.yml` | ❌ **未创建** |
> | `backend/Dockerfile` | ❌ **未创建** |
> | `frontend/Dockerfile` | ❌ **未创建** |
> | 实际构建验证 | ❌ **未执行**（Docker daemon 未运行） |
>
> **禁止**把本文档当作"已实现 Docker 部署"的证据。

---

## 1. 为什么是草案

| 原因 | 说明 |
| --- | --- |
| 优先级 | Docker 属 **P1**，P0 以本地运行为主 |
| 环境限制 | 阶段四检测到 Docker daemon **未运行** |
| 工时限制 | 已裁剪（见排期 §4.2），Docker 不在 P0 范围 |
| 风险控制 | 创建未验证的 compose 文件会给团队错误信心 |

**阶段四只做**：检查环境、记录方案、确保初始化时**不阻碍**将来容器化。

---

## 2. 环境检查结果（2026-12-19 实测）

| 项 | 结果 | 说明 |
| --- | --- | --- |
| Docker CLI | ✅ 29.7.2（build a7dcaa6） | 已安装 |
| Docker daemon | ❌ **未运行** | `npipe:////./pipe/dockerDesktopLinuxEngine` 连接失败 |
| Docker Desktop | 已安装但未启动 | — |
| WSL 2 | 未检查 | — |
| GPU 支持（nvidia-container-toolkit） | 未检查 | Windows 下需 WSL2 + toolkit |
| 磁盘可用 | 329.2 GB | 足够拉取镜像 |

> **未做的检查**：WSL 状态、`docker run hello-world`、GPU 直通。原因：daemon 未运行，无法执行。

---

## 3. 目标架构（设计）

```mermaid
graph TB
    subgraph host["宿主机（Windows）"]
        subgraph compose["Docker Compose 网络"]
            FE["frontend 容器<br/>Nginx + 静态产物<br/>127.0.0.1:8080 → 80"]
            BE["backend 容器<br/>uvicorn<br/>127.0.0.1:8000 → 8000"]
        end
        OL["Ollama 服务<br/>宿主机原生进程<br/>127.0.0.1:11434"]
        VOL1[("卷: sqlite-data")]
        VOL2[("卷: chroma-data")]
        VOL3[("卷: uploads")]
        VOL4[("卷: logs")]

        FE -->|"/api 反向代理"| BE
        BE -->|"host.docker.internal:11434"| OL
        BE --> VOL1
        BE --> VOL2
        BE --> VOL3
        BE --> VOL4
    end
    USER["用户浏览器"] -->|"127.0.0.1:8080"| FE
    BE -->|"HTTPS"| DS["DeepSeek API"]
```

**关键设计点**：

| # | 设计 | 理由 |
| --- | --- | --- |
| 1 | **Ollama 不容器化** | 模型权重已在宿主机；容器内需重新下载或挂载，复杂且易错 |
| 2 | **端口只绑 127.0.0.1** | 防止暴露到局域网（见 §7） |
| 3 | **数据全部用命名卷** | 避免容器重建丢数据 |
| 4 | **前端用 Nginx 反代 `/api`** | 避免 CORS 与硬编码后端地址 |
| 5 | **后端不打包模型** | 镜像体积控制，模型通过 Ollama 提供 |

---

## 4. 服务设计

### 4.1 backend

| 项 | 设计 |
| --- | --- |
| 基础镜像 | `python:3.12-slim` |
| 包管理 | uv（从 `uv.lock` 安装，`--frozen`） |
| 系统依赖 | `fonts-noto-cjk`（pypdf 纯 Python，无需 libgl/libglib） |
| 工作目录 | `/app` |
| 启动命令 | `uvicorn app.main:app --host 0.0.0.0 --port 8000`（容器内） |
| 健康检查 | `GET /api/v1/health` |
| 非 root 用户 | ✅ 建议创建 `appuser` |
| 端口映射 | `127.0.0.1:8000:8000` |

**Dockerfile 草案**（**未创建，仅示意**）：

```dockerfile
FROM python:3.12-slim

WORKDIR /app

# 系统依赖：pypdf 为纯 Python，无需 libgl/libglib
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-noto-cjk \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 安装 uv
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv

# 先复制依赖声明，利用层缓存
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 再复制代码
COPY app ./app

RUN uv sync --frozen --no-dev

# 非 root 用户
RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://127.0.0.1:8000/api/v1/health || exit 1

CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

> ⚠️ **该 Dockerfile 未创建、未构建、未验证**。上述内容仅为设计意图。

### 4.2 frontend

| 项 | 设计 |
| --- | --- |
| 构建阶段 | `node:22-alpine`，`npm ci` + `npm run build` |
| 运行阶段 | `nginx:alpine` |
| 产物 | `dist/` 复制到 `/usr/share/nginx/html` |
| 反代 | `/api` → `http://backend:8000` |
| 端口映射 | `127.0.0.1:8080:80` |
| SPA 路由 | `try_files $uri $uri/ /index.html` |

**nginx.conf 草案**（**未创建**）：

```nginx
server {
    listen 80;
    server_name _;
    root /usr/share/nginx/html;
    index index.html;

    # SPA 路由回退
    location / {
        try_files $uri $uri/ /index.html;
    }

    # API 反向代理
    location /api/ {
        proxy_pass http://backend:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # SSE 支持（阶段五问答需要）
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 300s;
    }

    # 安全头
    add_header X-Content-Type-Options nosniff;
    add_header X-Frame-Options DENY;
    add_header Referrer-Policy no-referrer;
}
```

### 4.3 compose 草案（**未创建**）

```yaml
# ⚠️ 草案，未创建、未验证
services:
  backend:
    build: ./backend
    ports:
      - "127.0.0.1:8000:8000"     # ★ 必须绑 127.0.0.1
    environment:
      - HOST=0.0.0.0              # 容器内可绑 0.0.0.0，因外部映射已限制
      - PORT=8000
      - EMBEDDING_PROVIDER=ollama
      - OLLAMA_BASE_URL=http://host.docker.internal:11434   # ★ 待实测
      - EMBEDDING_MODEL=qwen3-embedding:0.6b
      - SQLITE_PATH=/data/xuemai.db
      - CHROMA_PERSIST_DIR=/data/chroma
      - DOCUMENT_STORAGE_DIR=/data/documents
      - LOG_DIR=/logs
      - DEEPSEEK_API_KEY=${DEEPSEEK_API_KEY}   # 从 .env 注入，不写死
    volumes:
      - sqlite-data:/data
      - uploads:/data/documents
      - logs:/logs
    extra_hosts:
      - "host.docker.internal:host-gateway"
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "curl", "-f", "http://127.0.0.1:8000/api/v1/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 40s

  frontend:
    build: ./frontend
    ports:
      - "127.0.0.1:8080:80"       # ★ 必须绑 127.0.0.1
    depends_on:
      backend:
        condition: service_healthy
    restart: unless-stopped

volumes:
  sqlite-data:
  uploads:
  logs:
```

---

## 5. 待实测的关键问题

| # | 问题 | 为什么重要 | 验证方法 |
| --- | --- | --- | --- |
| **D-01** | `host.docker.internal` 在 Windows Docker Desktop 下能否访问宿主机 Ollama？ | 若不能，容器内无法调用 Embedding | 容器内 `curl http://host.docker.internal:11434/api/version` |
| **D-02** | Ollama 默认只监听 `127.0.0.1`，容器能访问吗？ | `host.docker.internal` 解析到宿主 IP，但 Ollama 可能拒绝 | 需设 `OLLAMA_HOST=0.0.0.0`（**有安全风险**） |
| **D-03** | WSL2 后端内存是否足够跑容器 + Ollama？ | 8 GB 显存，内存也有限 | `wsl --status`、`docker stats` |
| **D-04** | SQLite 在命名卷上的文件锁是否正常？ | 跨文件系统锁可能出问题 | 并发写入测试 |
| **D-05** | Chroma 在容器内持久化是否正常？ | 路径映射错误会丢数据 | 重启容器后 count 是否保持 |
| **D-06** | 镜像体积多大？ | 影响分发与构建时间 | `docker images` |
| **D-07** | 构建耗时多久？ | 影响开发迭代 | 记录首次与增量构建时间 |

> **D-02 是最关键的风险**：若 Ollama 只监听 `127.0.0.1`，容器无法访问。解决方式（都有代价）：
>
> | 方案 | 代价 |
> | --- | --- |
> | 设 `OLLAMA_HOST=0.0.0.0` | **Ollama 暴露到局域网**，任何人可调用（安全风险） |
> | 用 `network_mode: host` | Linux 可用，Windows 不支持 |
> | Ollama 也容器化 | 需重新下载模型或挂载权重，复杂 |
> | 用 Docker 的 host 网络 + 防火墙限制 | 复杂，易出错 |
>
> **若无法安全解决，Docker 方案应放弃，保持本地运行。**

---

## 6. 数据持久化设计

| 数据 | 容器内路径 | 卷名 | 备份建议 |
| --- | --- | --- | --- |
| SQLite 数据库 | `/data/xuemai.db` | `sqlite-data` | 定期复制 `.db` 文件 |
| Chroma 向量库 | `/data/chroma` | `sqlite-data`（同卷） | 可重建（从 SQLite 重新向量化） |
| 上传文档 | `/data/documents` | `uploads` | **必须备份**（原始资料） |
| 日志 | `/logs` | `logs` | 可选 |
| 模型权重 | 宿主机 Ollama 目录 | **不挂载** | 由 Ollama 管理 |

**★ 关键**：`uploads` 卷是**唯一不可重建**的数据，必须备份。

---

## 7. 安全要求（★ 强制）

| # | 要求 | 理由 |
| --- | --- | --- |
| S-01 | 端口映射**必须**写 `127.0.0.1:端口:容器端口` | 否则 Docker 会绑到 `0.0.0.0`，暴露到局域网 |
| S-02 | 不得使用 `network_mode: host` | 绕过端口隔离 |
| S-03 | `.env` 不得 `COPY` 进镜像 | 密钥泄露 |
| S-04 | `.dockerignore` 必须排除 `.env`、`data/`、`storage/`、模型 | 减小上下文 + 防泄露 |
| S-05 | 容器内不用 root 运行 | 降低逃逸影响 |
| S-06 | 不暴露 Ollama 到公网 | 无认证，任何人可调用 |
| S-07 | 镜像不推送公开仓库 | 可能含代码与配置 |

**★ 常见错误**：

```yaml
# ❌ 错误：绑定到所有网卡
ports:
  - "8000:8000"

# ✅ 正确：只绑本地回环
ports:
  - "127.0.0.1:8000:8000"
```

---

## 8. GPU 支持（待评估）

| 方案 | 可行性 | 说明 |
| --- | --- | --- |
| **Ollama 在宿主机用 GPU**（推荐） | ✅ 高 | 容器只调 HTTP，不碰 GPU |
| 后端容器直通 GPU | ⚠️ 低 | 需要 nvidia-container-toolkit + WSL2，配置复杂 |
| 全部 CPU | ✅ 可行但慢 | 无 GPU 依赖，性能下降 |

**推荐**：**Ollama 留在宿主机用 GPU，容器只做 HTTP 调用**。这样：
- 无需配置 GPU 直通
- 无 nvidia-container-toolkit 依赖
- GPU 由 Ollama 独占管理

---

## 9. 实施计划（P1）

| 阶段 | 任务 | 前置条件 |
| --- | --- | --- |
| 1 | 启动 Docker Desktop，验证 daemon | 用户手动 |
| 2 | `docker run hello-world` | 同上 |
| 3 | 验证 D-01 / D-02（Ollama 连通性） | **最关键** |
| 4 | 编写 `backend/Dockerfile` 并构建 | D-01 通过 |
| 5 | 编写 `frontend/Dockerfile` + `nginx.conf` | — |
| 6 | 编写 `docker-compose.yml` | — |
| 7 | 端到端验证（上传→检索→问答） | 功能已实现 |
| 8 | 记录镜像体积、构建耗时 | — |
| 9 | 编写使用文档 | — |

**前置条件**：P0 功能已完成（否则容器里没东西可跑）。

---

## 10. 明确不做的事

| 不做 | 原因 |
| --- | --- |
| 创建未验证的 `docker-compose.yml` | 会误导团队以为可用 |
| 拉取大镜像（如完整 CUDA 镜像） | 浪费磁盘与时间 |
| 启动 Docker daemon | 需用户手动操作，且会占用资源 |
| 配置 GPU 直通 | 复杂度高，收益低（Ollama 在宿主机更好） |
| Kubernetes | 过度设计 |
| 镜像推送到 Docker Hub | 无必要，且有泄露风险 |

---

## 11. 当前状态总结

| 项 | 状态 |
| --- | --- |
| 环境检查 | ✅ 已做（CLI 有，daemon 未运行） |
| 架构设计 | ✅ 本文档 |
| Dockerfile | ❌ 未创建 |
| compose | ❌ 未创建 |
| 构建验证 | ❌ 未执行 |
| 连通性验证（D-01/D-02） | ❌ 未执行 |
| 优先级 | **P1**（P0 不阻塞） |

---

## 12. 相关文档

- [09 工程结构 §10 Docker](../architecture/09-project-structure.md)（Dockerfile 设计示意）
- [12 技术风险 §4.12](../architecture/12-technical-risks.md)（服务暴露风险）
- [根 README §9 隐私与安全](../../README.md)
- [阶段五 AI 验证计划](../planning/stage-05-ai-verification-plan.md)

---

> **再次强调**：本文档是**设计草案**。
> 截至 2026-12-19，**没有任何 Docker 配置被创建或验证**。
> 声称"项目支持 Docker 部署"在 P1 完成前是**不准确的**。
