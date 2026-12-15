# 数据库设计

PostgreSQL 通过 Alembic 管理表结构。基线迁移为 `backend/migrations/versions/0001_initial_schema.py`。运行 `alembic check` 可检查模型和迁移是否一致。

```mermaid
erDiagram
    USERS ||--o{ LOGIN_SESSIONS : signs_in
    USERS ||--o{ FOLDERS : owns
    USERS ||--o{ TAGS : owns
    USERS ||--o{ DOCUMENTS : owns
    FOLDERS o|--o{ FOLDERS : parents
    FOLDERS o|--o{ DOCUMENTS : groups
    DOCUMENTS ||--o{ DOCUMENT_TAGS : classified_as
    TAGS ||--o{ DOCUMENT_TAGS : labels
    DOCUMENTS ||--o{ DOCUMENT_LINKS : source
    DOCUMENTS ||--o{ DOCUMENT_LINKS : target
    DOCUMENTS ||--o{ VERSIONS : records
    DOCUMENTS ||--o{ ATTACHMENTS : contains
    USERS {
      uuid id PK
      varchar username UK
      varchar password_hash
      varchar theme
      varchar editor_layout
      int autosave_seconds
    }
    DOCUMENTS {
      uuid id PK
      uuid owner_id FK
      uuid folder_id FK
      varchar title
      text body
      int revision
      bool favorite
      bool pinned
      bool archived
      timestamptz deleted_at
    }
    DOCUMENT_TAGS {
      uuid document_id PK,FK
      uuid tag_id PK,FK
      uuid owner_id FK
    }
    DOCUMENT_LINKS {
      uuid source_id PK,FK
      uuid target_id PK,FK
      uuid owner_id FK
    }
    VERSIONS {
      uuid document_id PK,FK
      int revision PK
      text body
      timestamptz created_at
    }
    ATTACHMENTS {
      uuid id PK
      uuid document_id FK
      uuid owner_id FK
      bigint size
      bytea content
    }
    RATE_BUCKETS {
      varchar key PK
      int window PK
      int attempts
    }
```

## 约束与归属

- 应用以 UUID 定位账户资源。服务查询匹配 `owner_id`，数据库使用组合外键保护文件夹、文档标签、引用、版本和附件的所有权。
- 用户名全局唯一。标签按账户和名称唯一。文件夹按账户、父目录和名称唯一，`NULLS NOT DISTINCT` 覆盖根级同名文件夹，要求 PostgreSQL 15 或更高版本。
- 收藏、置顶和归档是每个账户文档自己的字段。偏好存于 `users`，因此同一账户跨界面共享偏好。
- 版本表以 `(document_id, revision)` 为主键。文档标题或正文保存会产生快照。标签和目录变更使用同一修订号校验，历史快照中的修订号可有间隔。
- 版本、标签中间表、引用和附件随文档硬删除级联清理。一个文档可有多个出站或入站引用。回收站保留软删除记录，图谱查询排除回收站中的节点。
- 附件元信息与 `bytea` 一起持久化。附件列表仅查询元信息，导出和下载才加载字节。附件大小约束确保记录值和实际字节一致。

## 智能问答记录

增量迁移 `0002_rag.py` 添加索引来源、向量、分块、会话和问答五张表。此次对话与联网功能沿用现有表结构。每条 `ai_turns` 记录归属于一个账户和会话，`mode` 记录回答类型，`scope` 保存知识范围和可选搜索词，`evidence` 保存文档或网页证据快照，`timings` 包含耗时和可选的中断原因。历史记录缺少可选字段时仍可正常读取。继续生成时，后端确认会话锁、回答及来源仍然有效后，在事务内更新原记录。

## 索引及中英文检索

文档列表使用 `owner_id` 配合目录、更新时间、阅读时间与删除状态的 B-tree 索引。反向链接按目标文档与所有者索引，标签用标签 ID 与所有者索引。各资源仍以账户 ID 过滤。

搜索把查询拆成空白分隔的关键词，每项匹配标题或正文，关键词之间取交集。使用经过转义的 `ILIKE` 子串匹配，中文不依赖空格分词，英文支持大小写不敏感匹配。标题完整匹配优先，其次为标题命中和正文命中，后续使用置顶、编辑时间和 ID 打破平局。数据库返回首个正文命中附近的摘要，浏览器以纯文本节点渲染高亮。

标题和正文建立 `pg_trgm` GIN 索引。数据库可在存在足够三元片段时使用索引，单字、双字和某些低选择性条件仍可能扫描匹配账户的文档。查询计划受到数据库排序规则、版本和数据分布影响。参考 [PostgreSQL pg_trgm](https://www.postgresql.org/docs/current/pgtrgm.html)。

## 统计口径

文档总量、目录分布和累计趋势覆盖当前保留的文档并包含归档。编辑热力图按时区聚合仍保留的版本记录。最近活动展示文档最近访问时间和最后一次内容编辑时间。附件用量覆盖该账户所有附件，包括回收站内的附件，直到永久删除释放额度。
