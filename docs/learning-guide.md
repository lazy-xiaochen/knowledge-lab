# 从 Python 基础到完整后端

建议先在本机注册一个测试账户、创建文件夹、保存两次文档，再打开浏览器开发者工具的 Network 面板。用开发账户操作可观察真实请求，同时保护实际知识库。

## 保存一篇文档

先看 `frontend/src/editor.tsx` 中的 `save`。它捕获当时的标题、正文和修订号，再调用 `api.ts` 的 `json`，发送 `PATCH /api/documents/{id}`。浏览器为同源请求带上 Cookie，客户端添加自定义请求头。开发时 Vite 把 `/api` 转向 Uvicorn，部署后由 Nginx 做同样的路由。

请求到达 Uvicorn 后，ASGI 应用接收到请求事件。阅读 `backend/app/main.py` 的 `RequestBoundary`，它限制请求体并添加安全响应头。FastAPI 根据方法和路径找到路由，解析 URL、查询参数和 JSON，由 Pydantic 把参数转成带类型的 Python 对象。它同时解析依赖并将结果注入处理器，例如当前用户和数据库会话。

接着看 `backend/app/api/documents.py` 的 `patch_document`。它从仓储读取属于当前用户的文档，将已验证的补丁交给 `services/documents.py`。服务比对修订号、写入版本和刷新引用，然后提交事务。路由返回对象，FastAPI 用 `DocumentOut` 序列化为 JSON。编辑器更新基准修订号，刷新列表，将该次内容标为已同步。保存期间新输入的文字依然属于下一份草稿。

## REST、验证与错误

同一个文档路径支持 GET、PATCH 和 DELETE。GET 查询资源，PATCH 修改提交的字段，DELETE 将文档移入回收站。新建使用 `POST /documents`，返回 201 和新资源。批量导入、还原历史等业务动作拥有单独路径。可以在站点 `/api/docs` 中登录后试用接口，也可在开发者工具查看 `expected_revision` 和服务器返回的 `revision`。

试着在两个标签页同时打开同一篇测试文档。先保存第一份，再保存第二份。旧修订号得到 409，编辑器保留草稿，允许查看服务器副本。看 `app/core/errors.py` 和 `app/main.py`，同类错误由中央处理器生成固定结构及请求 ID。错误体带给用户可以行动的信息，敏感输入只留在请求生命周期中。

## 数据库与迁移

查看 `app/core/db.py`，引擎负责连接池，每次请求在一个 SQLAlchemy `Session` 中工作。读操作常以 `select(Model).where(...)` 构造。SQLAlchemy 生成包含绑定参数的 SQL，由 psycopg 发送给 PostgreSQL。写操作通过 `add`、属性赋值或显式 DML 记录变更。`flush` 把 SQL 发给数据库并取回 UUID 等值，`commit` 使事务里完整的变更生效。异常退出时未提交状态随会话关闭而回滚。

对照 [数据库实体关系图](database.md) 阅读 `models/knowledge.py`。文件夹与文档是一对多，标签与文档通过 `DocumentTag` 形成多对多。文档引用表的来源和目标都是文档 ID，反向查询沿目标 ID 的索引。组合外键同时检查实体 ID 和所有者。

阅读 `migrations/env.py` 和 `migrations/versions/0001_initial_schema.py`。Alembic 根据迁移版本按顺序运行可审查的 DDL，数据库记录当前版本。开发新功能时先改模型，再生成并仔细审查迁移，最后在测试库执行升级。迁移可以包含数据库特定语句，例如启用 `pg_trgm`。已有数据库用迁移升级并保留数据。

## 认证与权限

从 `api/accounts.py` 的登录路由开始。账号和密码先经过速率限制，然后服务用 Argon2id 验证。应用生成随机令牌，把令牌摘要和到期时间存入 `login_sessions`。明文令牌进入 HttpOnly Cookie。后续请求由 `api/deps.py` 验证 Cookie，查到当前账户；仓储再根据账户 ID 限制资源。会话的所有者与文档的所有者是两项独立判定。

写请求在数据库事务内锁定用户记录并重新验证会话。密码变更能在同一事务撤销该用户的会话。目录移动也受同一个用户锁约束，因此来自该账户的两个写请求不会同时通过循环检测并写出环。

## 从上传到下载

选一张测试图片，查看 Network 面板中的 multipart 请求。浏览器的 FormData 传递文件名和字节，API 通过 UploadFile 读取允许大小。查看 `services/storage.py` 的文件名、内容校验和额度计算。数据库将附件作为文档所属数据持久化，网页通过按 UUID 授权的 URL 获取。PDF.js 在浏览器 worker 绘制 PDF，文本用纯文本预览，图片通过授权 URL 内联。完整数据库备份因此能在同一快照内包含文件字节和引用它的文档。

## 容器、测试与日常改动

两份 Dockerfile 分别准备 Python 运行环境与静态前端。Compose 带起 PostgreSQL、迁移任务、FastAPI 和 Nginx。容器部署、健康检查和持久卷的作用可通过 `docker compose ps -a` 观察。应用重建时 PostgreSQL 继续使用持久卷。

先读 `backend/tests/conftest.py` 了解临时数据库如何建立。随后读 `tests/test_documents.py` 中的跨账户、并发和中文检索用例，以及 `tests/test_transfer.py` 中的备份恢复用例。测试生成自己的用户和内容，因此可以针对真实 PostgreSQL 逐项验证约束。浏览器场景位于 `frontend/e2e/`，它检查同源登录、编辑、关系跳转与移动布局。

建议的源码阅读顺序：

1. `frontend/src/editor.tsx` 和 `frontend/src/api.ts`。
2. `backend/app/main.py`、`api/deps.py` 和 `api/documents.py`。
3. `schemas/knowledge.py`、`services/documents.py` 和 `repositories/knowledge.py`。
4. `models/knowledge.py`、数据库迁移及实际 PostgreSQL 索引。
5. `services/accounts.py`、`services/storage.py` 和 `services/transfer.py`。
6. `docker-compose.yml`、系统备份脚本和两端自动化测试。
