# Knowledge Lab · 知识实验室

Knowledge Lab 是一个可自托管的个人知识管理系统，也是从 Python 基础走向全栈开发的工程案例。你可以用 Markdown 积累笔记，把文档组织到多级文件夹，按照标签和正文检索，并从引用关系回到原文。每个账户的知识库独立保存在 PostgreSQL 中。

[智能问答](#智能问答) · [知识索引](#知识索引) · [移动端](#移动端阅读与联网搜索) · [快速启动](#快速启动)

![桌面工作台，左侧为目录和标签，中间为笔记列表，右侧为带有智能索引入口的 Markdown 阅读区](docs/media/workbench.png)

## 核心功能

- 文档支持实时 Markdown 预览、表格、数学公式、代码块和图片附件。自动与手动保存都使用修订号校验，可查看版本、恢复历史、收藏、置顶、归档和回收。
- 文件夹可嵌套和移动，文档可同时使用多个标签。中英文标题和正文支持子串搜索、命中高亮、相关度排序和分页。
- 文档引用、反向链接及关系图谱源自数据库。统计页汇总最近访问、最近编辑、目录分布、编辑活跃度和附件占用。
- 支持受权限保护的图片、PDF、DOCX、HTML 和 UTF-8 文本附件、Markdown 批量导入、个人知识库 ZIP 导出，以及整库备份和隔离恢复。
- 智能问答支持日常对话、分析推理和知识库问答。可以多轮追问、中断后继续生成，也可以限定目录、标签或单篇文档，核对笔记、附件和 PDF 页码。
- 使用 DeepSeek 官方接口时，可按次开启联网搜索，单独编辑搜索词，将网页摘要与个人资料放在一起比较，点击引用查看出处。
- 账户支持注册开关、Argon2id、服务端会话撤销、登录限流、修改密码和个人偏好。

## 功能预览

### 智能问答

选中「数据库实验」目录，分别询问要记录的指标和报告提交材料。点击回答旁的编号，可以核对对应的笔记原文。

下图使用独立测试账户的示例笔记，展示未配置生成模型时的**原文摘录**模式。接入模型后可获得带引用的生成式回答。

![智能问答展示三种回答模式、联网搜索开关和两轮带引用的知识库检索](docs/media/assistant.png)

### 知识索引

按目录或标签筛选资料，批量补充索引，或单独加入、移出和重新索引文档。每篇文档都能查看索引状态、文本块数量和更新时间。

![知识索引管理窗口，包含网页导入、范围筛选和文档索引状态](docs/media/knowledge-index.png)

### 移动端阅读与联网搜索

在手机上阅读笔记，或在提问前单独编辑公开搜索词。第二张图展示发送前的确认界面。

<p align="center">
  <img src="docs/media/mobile.png" width="320" alt="手机端阅读 PostgreSQL 查询计划笔记，可切换编辑和预览模式，查看历史版本与智能索引">
  <img src="docs/media/web-search.png" width="320" alt="手机端联网搜索，可单独编辑搜索词，查看哪些内容将发送给服务商">
</p>

## 技术与结构

前端使用 React、TypeScript、Vite、Radix UI、CodeMirror、React Markdown、KaTeX 和 PDF.js。后端使用 Python、FastAPI、Pydantic、SQLAlchemy、Alembic 和 PostgreSQL。完整依赖版本保存在 `backend/uv.lock` 和 `frontend/package-lock.json`。

```text
knowledge-lab/
├── backend/          FastAPI、业务层、ORM、迁移及 PostgreSQL 集成测试
├── frontend/         React 界面、生产构建、Nginx 配置和浏览器测试
├── deploy/           初始化 PostgreSQL 应用角色
├── scripts/          本地配置、备份恢复与提交检查
├── docs/             架构、数据库、API、部署、安全及源码学习指南
├── .github/          GitHub Actions
└── docker-compose.yml
```

浏览器从同一站点获取前端和 `/api`。前端经 Vite 开发代理或 Nginx 访问 FastAPI，FastAPI 执行业务和权限判断，再通过 SQLAlchemy 读写 PostgreSQL。附件字节和文档关系一起保存在 PostgreSQL 持久卷。

## 快速启动

Docker 方式需要支持 Linux 容器的 Docker 与 Compose。若系统安装了 Python 3.12 或更高版本，在仓库根目录生成本地配置，再构建并启动。

```powershell
python scripts/configure.py
docker compose up -d --build --wait
Invoke-RestMethod http://localhost:8080/api/health
```

Linux 可使用 `python3 scripts/configure.py` 和 `curl -fsS http://localhost:8080/api/health`。也可以复制 `.env.example` 到 `.env`，将两个数据库密码分别替换为生成的随机值。配置脚本会保留已有文件。

打开 [工作台](http://localhost:8080) 注册本机账户。启动后可访问 [Swagger](http://localhost:8080/api/docs) 和 [OpenAPI](http://localhost:8080/api/openapi.json)。准备接入公网时，将环境切换到生产并按部署指南配置 HTTPS 与注册权限。

### 启用智能问答

配置生成模型后，新会话默认进入「日常对话」，可以直接打招呼、解释概念。切换到「分析推理」可以接着比较方案或检查计算。这两种模式不会检索你的资料。

日常对话和分析推理默认分别允许 4096 和 8192 个输出 Token。上游达到上限、超时或连接中断时，已收到的正文会保留，带引用的回答只保留校验通过的段落。点击最近一条未完成回答下的「继续生成」，可沿用原来的资料接着写。

需要引用原文时，在输入框下方选择「知识库」。进入「知识索引」添加公开网页或选择要索引的文档，也可以在文档标题下打开「智能索引」。等待状态变成「已索引」，选定范围后提问，点击编号核对原文。

**联网搜索默认关闭。** 使用 DeepSeek 官方接口时，点击输入框上方的「联网搜索」，检查或改写搜索词后再发送。搜索词默认取自当前问题，搜索可能额外计费。切换模式或发送后自动关闭。搜索结果以网页摘要和来源链接展示，不会自动导入知识库。详见[联网搜索和续写说明](docs/rag.md#联网搜索)。

默认没有模型和对外模型调用，仍可用关键词找原文。部署者可在服务端配置 OpenAI 兼容的生成和向量接口，或接入已有的 Ollama 服务。使用远程模型前，请确认资料和对话允许发给第三方。

**升级已有实例请先备份并验证恢复。** 保留现有 `.env`、Compose 项目名和 PostgreSQL 卷。升级步骤、配置、评估和回滚见[智能问答指南](docs/rag.md)。

### 不使用 Docker

需要 Python 3.12–3.14、Node.js 22.12+（建议 24 LTS）、PostgreSQL 15 或以上、uv 及 npm。先创建 PostgreSQL 应用角色和数据库，然后用两个终端分别运行后端和前端。完整的 Windows PowerShell 与 Linux 步骤见 [部署指南](docs/deployment.md)。

### 主要配置

| 变量 | 用途 |
| --- | --- |
| `POSTGRES_HOST`、`POSTGRES_PORT`、`POSTGRES_DB` | 数据库地址、端口与库名。Compose 使用容器内部地址。 |
| `POSTGRES_USER`、`POSTGRES_PASSWORD` | 应用角色和随机密码。 |
| `KL_PG_ADMIN_PASSWORD` | Compose 初始化 PostgreSQL 管理角色的独立密码。 |
| `KL_ENV`、`KL_PUBLIC_ORIGIN` | 环境与准确访问源。生产环境要求 HTTPS。 |
| `KL_ALLOW_REGISTRATION` | 控制公开注册。生产环境通常设为 `false`。 |
| `KL_SESSION_HOURS` | 会话绝对有效期，示例为 72 小时。 |
| `KL_UPLOAD_MAX_BYTES`、`KL_STORAGE_MAX_BYTES` | 单个附件字节上限和每账户附件额度。 |
| `KL_WEB_PORT` | Compose 工作台的宿主机回环端口。 |
| `KL_LLM_BASE`、`KL_LLM_MODEL`、`KL_LLM_KEY` | 服务地址、模型名和后端密钥。密钥仅放在本机私有配置中。 |
| `KL_CHAT_MAX_TOKENS`、`KL_REASON_MAX_TOKENS`、`KL_AI_MAX_TOKENS` | 分别控制日常对话、分析推理、知识库的单次输出上限。 |
| `KL_AI_TIMEOUT`、`KL_REASON_TIMEOUT` | 常规和推理请求的超时秒数，默认 60 和 180。 |
| `KL_WEB_SEARCH_ENABLED` | 部署者可设为 `false` 禁用联网搜索。允许时仍需用户逐次开启。 |

## 测试与运行检查

后端测试接入真实 PostgreSQL，使用专用测试连接创建随机命名的隔离数据库。备份用例还需要 `pg_dump`、`pg_restore` 和 `createdb` 在 PATH 中。设置 `TEST_POSTGRES_PASSWORD` 及必要的 `TEST_POSTGRES_USER`、`TEST_POSTGRES_HOST`、`TEST_POSTGRES_PORT` 后执行：

```powershell
cd backend
uv sync --locked
uv run --locked pytest -q
uv run --locked ruff check .
cd ../frontend
npm ci --ignore-scripts
npm run typecheck
npm run lint
npm run build
```

端到端测试需要启用注册的空白测试实例。安装 Chromium 后，把 `KL_E2E_URL` 指向该实例并运行 `npx playwright test`。GitHub Actions 定义了依赖和敏感信息审计、数据库测试、前端构建及 Compose 联调。

## 数据、部署和学习

- 个人 ZIP 包含 Markdown、附件及目录和标签清单。系统备份由 `pg_dump` 生成，包含数据库内的附件。恢复会建立新数据库并保留原库。见 [备份、恢复和升级](docs/deployment.md#备份恢复和升级)。
- 发布前应按 [安全与仓库检查](docs/security.md) 核对跟踪文件、暂存区和历史。生产环境需要 HTTPS，数据库端口应只在内部网络使用。
- 阅读顺序建议从 [学习指南](docs/learning-guide.md) 的「保存一篇文档」开始，再看 [架构](docs/architecture.md)、[数据库实体关系图](docs/database.md) 和 [接口](docs/api.md)。

项目采用 [MIT License](LICENSE)。
