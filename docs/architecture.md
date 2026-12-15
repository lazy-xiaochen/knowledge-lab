# 系统架构

```mermaid
flowchart LR
  Browser["React 工作台"] --> Proxy["Vite 开发代理 / Nginx"]
  Proxy --> Api["FastAPI 路由与安全边界"]
  Api --> Validation["Pydantic 请求与响应"]
  Api --> Services["账户、目录、文档、附件与转移服务"]
  Services --> Repository["按账户限定的数据查询"]
  Repository --> ORM["SQLAlchemy 会话与模型"]
  Services --> ORM
  ORM --> PG[("PostgreSQL 数据与附件")]
  Alembic --> PG
  PG --> Backup["pg_dump 一致性归档"]
```

业务在一个 Python 应用里运行。同步 SQLAlchemy 会话与 FastAPI 同步路由匹配。每次请求从连接池取连接并在离开依赖时关闭会话，未提交的事务随之回滚。

智能问答由 `backend/app/api/rag.py` 校验权限、限流和会话状态。`rag/answer.py` 区分直接对话与带证据的回答。日常对话与推理默认只用近期对话。知识库模式调用 `rag/search.py` 进行账号范围内的检索。显式提供搜索词时，`rag/online.py` 整理网页摘要，按上下文预算与本地结果交替合并。模型输出的引用须对应已返回证据和逐字片段。浏览器读取 NDJSON 流，续写从服务端保存的最近回答继续，不允许客户端传入自定义证据。

| 位置 | 职责 |
| --- | --- |
| `backend/app/main.py` | 应用工厂、请求体边界、CORS、错误封装、健康检查及接口文档。 |
| `backend/app/core/` | 环境变量校验、数据库连接池和领域异常。 |
| `backend/app/api/` | REST 路由、Cookie 解析、身份确认和事务入口。 |
| `backend/app/schemas/` | Pydantic 输入、输出和分页契约。 |
| `backend/app/services/` | 密码与会话、目录规则、修订与引用、附件验证、导入导出。 |
| `backend/app/repositories/knowledge.py` | 按所有者查找、批量取得文档标签、检索与排序。 |
| `backend/app/models/` | 表、时间戳、索引和数据归属约束。 |
| `frontend/src/app.tsx` | 登录后进入工作台、响应式导航、筛选和文档深链接。 |
| `frontend/src/editor.tsx` | 保存队列、冲突处理、草稿与操作入口。 |

## 写入一致性

认证写请求在同一事务内锁定账户行，并再次确认会话仍有效。同一账户的写操作按顺序执行，其他账户有各自的锁。文档更改使用 `expected_revision`，旧版本提交返回 409。保存正文时，在同一事务里更新文档、写入历史快照并重建来源文档的引用。目录移动在持锁状态下检查祖先链。附件额度检查与附件插入也在同一事务内完成。

文档列表根据视图筛选归档和逻辑删除状态。回收站恢复保留旧内容、标签、附件及引用。永久删除由 PostgreSQL 级联清理归属记录。删除非空目录中的文档无需逐篇移动，删除叶文件夹的事务会把文档移动到它的上一级目录。

## 草稿与部署

正文的权威副本由后端持久化。浏览器使用账户和文档标识在当前标签页保存未提交草稿，保存完成或显式退出时清除相应草稿。不同设备通过数据库读取已保存内容。浏览器禁用会话存储时，草稿保存在页面内并有可下载的副本。

Compose 使用单独的迁移容器。数据库通过健康检查后，迁移容器执行 `alembic upgrade head`。API 在迁移成功后启动，前端等待 API 就绪。PostgreSQL 数据和附件使用同一持久卷，通过一次数据库快照保持备份一致。
