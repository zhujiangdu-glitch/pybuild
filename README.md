# PyBuild · Python 多架构镜像打包平台

面向团队内网的 Web 打包平台：接入内网 GitLab 仓库，一个项目（Git 仓库）下可以维护多个 **Agent 构建目标**，按 Agent 分别或批量打包为 `linux/amd64` / `linux/arm64` 镜像，并推送到私有镜像仓库（Harbor / Docker Registry）。

界面只有 3 个菜单：

| 菜单 | 说明 |
| --- | --- |
| **项目** | GitLab 项目列表，展开即可看到该项目下的 Agent 列表；新建 / 编辑项目、新增 / 编辑 Agent（带 Dockerfile 实时预览）、一键发起打包（单选或批量勾选 Agent） |
| **构建记录** | 状态筛选、搜索、任务列表；侧滑详情抽屉包含 4 步进度条、可复制的镜像地址与各架构 Digest、SSE 实时日志、取消与重试 |
| **基础配置** | 私有镜像仓库（含连通性测试）与 Git / 仓库凭证（AES-GCM 加密存储，只显示掩码） |

## 技术栈

- 后端：Python 3.11+ · FastAPI · SQLAlchemy 2.x · Pydantic v2 · SQLite · cryptography（AES-256-GCM）
- 前端：React 18 · TypeScript · Vite
- 构建：Docker Buildx（真实模式）/ 内置演示模式（dry-run）

## 目录结构

```
pybuild/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI 入口、生命周期（建表、演示数据、启动 Worker）
│   │   ├── config.py          # 环境变量配置
│   │   ├── crypto.py          # AES-256-GCM 加密 / 解密、掩码、日志脱敏
│   │   ├── database.py        # 引擎与会话
│   │   ├── models.py          # Registry / Credential / Project / AgentTarget / BuildTask / BuildLog
│   │   ├── schemas.py         # Pydantic 请求与响应模型（响应永不包含明文密钥）
│   │   ├── seed.py            # 演示数据
│   │   ├── routers/           # projects.py / builds.py / config.py
│   │   └── services/          # dockerfile_gen.py / git_service.py / builder.py
│   ├── tests/test_api.py      # pytest 接口测试
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/                   # api.ts、页面与弹窗组件、原型样式 styles.css
│   ├── nginx.conf             # 托管静态资源并代理 /api（SSE 关闭缓冲）
│   └── Dockerfile
├── docker-compose.yml
├── .env.example
└── README.md
```

## 快速开始（本地开发）

### 1. 启动后端

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

默认开启演示模式（`PYBUILD_DRY_RUN=true`），首次启动会写入演示数据：
`enterprise-agent-hub`（4 个 Agent）、`rag-gateway`（2 个 Agent）、`nlp-inference-api`（1 个 Agent），以及演示镜像仓库与掩码凭证。

### 2. 启动前端

```bash
cd frontend
npm install
npm run dev
```

打开 http://localhost:5173 ，Vite 会把 `/api` 代理到 `http://localhost:8000`。

## Docker Compose 部署

```bash
cp .env.example .env      # 修改 PYBUILD_SECRET_KEY
docker compose up -d --build
```

访问 http://localhost:8080 。

## 运行模式

- **演示模式（默认，`PYBUILD_DRY_RUN=true`）**：不需要 Docker 守护进程和真实 Git。构建任务会按「拉取代码 → 多架构构建 → 推送仓库 → 完成」逐步输出仿真日志，并生成模拟的各架构 Digest，适合演示与测试。
- **真实模式（`PYBUILD_DRY_RUN=false`）**：
  1. 使用项目配置的凭证浅克隆指定分支 / Tag（HTTP Token 或 SSH Key；SSH 私钥写入权限为 600 的临时文件，用完立即删除）；
  2. Agent 为「项目自带」时使用仓库中的 Dockerfile，「自动生成」时按 Python 版本、依赖文件（`requirements.txt` / `pyproject.toml`）、pip 源与启动命令生成多阶段 Dockerfile；
  3. 执行 `docker buildx build --platform linux/amd64,linux/arm64 -t <镜像> --push <代码目录>`，实时写入日志（自动脱敏密钥），并记录 manifest 与各架构 Digest。

  真实模式要求运行后端的机器安装 `git`、`docker` 与 `buildx`，并能访问内网 GitLab 与镜像仓库；多架构构建需要 buildx builder 支持（QEMU 或远程节点）。

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./data/pybuild.db` | 数据库连接 |
| `PYBUILD_SECRET_KEY` | 开发默认值 | 派生 AES-256-GCM 密钥，生产务必修改；修改后旧密文无法解密 |
| `PYBUILD_DRY_RUN` | `true` | 演示模式开关 |
| `PYBUILD_SEED_DEMO` | `true` | 数据库为空时写入演示数据 |
| `PYBUILD_WORK_DIR` | `./data/work` | 构建临时目录 |
| `PYBUILD_MAX_CONCURRENCY` | `2` | 最大并发构建数 |
| `PYBUILD_DRY_RUN_STEP_DELAY` | `0.35` | 演示模式日志输出间隔（秒） |

## 主要接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / POST | `/api/projects` | 项目列表 / 新建项目 |
| GET / PUT / DELETE | `/api/projects/{id}` | 项目详情 / 修改 / 删除 |
| GET / POST | `/api/projects/{id}/agents` | Agent 列表 / 新增 Agent |
| PUT / DELETE | `/api/projects/{id}/agents/{agent_id}` | 修改 / 删除 Agent |
| POST | `/api/projects/test-git` | 测试 Git 连通性 |
| GET | `/api/projects/{id}/refs` | 分支与 Tag 列表 |
| POST | `/api/dockerfile/preview` | Dockerfile 预览 |
| POST | `/api/builds` | 发起打包（`agent_target_ids` 可多选，每个 Agent 一个独立任务） |
| GET | `/api/builds` · `/api/builds/{id}` | 构建记录 / 详情 |
| POST | `/api/builds/{id}/cancel` · `/api/builds/{id}/retry` | 取消 / 重试 |
| GET | `/api/builds/{id}/logs` | 日志 |
| GET | `/api/builds/{id}/logs/stream` | SSE 实时日志 |
| GET / POST | `/api/registries` · `/api/credentials` | 镜像仓库 / 凭证 |
| POST | `/api/registries/{id}/test` | 镜像仓库连通性测试 |

## 测试

```bash
cd backend && pytest -q
cd frontend && npx tsc --noEmit && npm run build
```
