# REST API

通过站点入口访问 `/api/docs` 打开本地托管的 Swagger 界面，`/api/openapi.json` 提供契约。开发时可经 Vite 代理访问两者。认证后的写请求需要 `X-KL-Request: 1`，浏览器发出 `Origin` 时也必须匹配部署配置。Swagger 在当前站点自动添加该请求头。

## 资源及方法

| 方法与路径（省略 `/api`） | 用途 |
| --- | --- |
| `GET /health` | 验证数据库连接和初始表可查询。 |
| `GET /auth/config` | 查询注册开关、附件文件上限及总额度。 |
| `POST /auth/register`、`POST /auth/login` | 申请账户或登录并设置 Cookie。 |
| `GET /auth/me`、`PUT /auth/me` | 获取与更新个人资料及设置。 |
| `POST /auth/logout`、`PUT /auth/password` | 吊销会话，改密码会吊销同账户的全部会话。 |
| `GET /folders`、`POST /folders` | 查询目录节点和创建文件夹。 |
| `PUT /folders/{id}`、`DELETE /folders/{id}` | 重命名、移动或删除叶文件夹。删除后其文档移到上一级。 |
| `GET /tags`、`POST /tags` | 获取所有标签或创建标签。 |
| `PUT /tags/{id}`、`DELETE /tags/{id}` | 编辑或删除标签。 |
| `GET /documents`、`POST /documents` | 检索分页列表或创建文档。 |
| `GET /documents/{id}`、`PATCH /documents/{id}` | 查看内容或按修订号更新文档。 |
| `POST /documents/{id}/visit` | 记录当前账户的最近阅读时间。 |
| `DELETE /documents/{id}` | 使用查询参数 `expected_revision` 将文档移入回收站。 |
| `POST /documents/{id}/restore` | 从回收站恢复。 |
| `DELETE /documents/{id}/permanent` | 使用查询参数 `expected_revision` 永久删除回收站文档。 |
| `GET /documents/{id}/versions`、`GET /documents/{id}/versions/{revision}` | 查看历史列表和快照，列表支持 `before` 和 `limit`。 |
| `POST /documents/{id}/versions/{revision}/restore` | 将快照内容提交为新版本。 |
| `GET /documents/{id}/links`、`GET /graph` | 查看引用、反向链接和账户的关系图。 |
| `GET /documents/{id}/attachments`、`POST /documents/{id}/attachments` | 查看附件元信息或用 multipart 参数 `file` 上传。 |
| `GET /attachments/{id}`、`DELETE /attachments/{id}` | 下载与删除附件。图片下载可使用 `inline=true`。 |
| `POST /import/markdown` | multipart 参数 `files` 可重复，`folder_id` 可选。 |
| `GET /documents/{id}/markdown`、`GET /export/knowledge` | 导出单篇 Markdown 或个人知识库 ZIP。 |
| `GET /stats?timezone=Asia%2FShanghai` | 获取统计及 26 周活动，时区使用 IANA 名称。 |

## 文档检索与更新

列表参数有 `q`、`scope`（`active`、`favorite`、`recent`、`archived`、`trash`）、`folder`（UUID 或 `root`）、可重复的 `tag`、`sort`、`page`、`page_size`。多个标签取交集。响应包含 `items`、`total`、`page`、`page_size`。收藏和最近阅读视图只显示未归档且未删除的文档。

```json
{
  "expected_revision": 4,
  "title": "数据库笔记",
  "body": "本次保存的 Markdown 内容",
  "folder_id": null
}
```

`PATCH` 只修改显式提交的字段。将 `folder_id` 设为 `null` 移到根目录，将 `tag_ids` 设为空列表移除标签。修订号冲突时，保留本地编辑并读取服务端最新内容，提示用户处理冲突后提交。正文中采用 `[标题](/documents/<UUID>)` 建立引用。

## 状态码

成功响应使用 200、201 或 204。401 要求登录或会话已失效。403 用于不允许的请求来源或关闭的注册。不存在和非本人资源统一返回 404。409 用于版本冲突、重名、目录循环或附件额度不足。413 为大小超限，415 为文件类型无效，422 为输入校验错误，429 为限流，503 为暂时性数据库故障。

```json
{
  "error": {
    "code": "revision_conflict",
    "message": "文档已更新，请先对比服务器版本"
  }
}
```

响应头的 `X-Request-Id` 可用于查询服务器错误日志。身份相关输入、验证失败的原始值和内部异常详情不在响应体内回显。

## 智能问答

以下路径使用 `/api/ai` 前缀，均要求已登录，写请求沿用 `X-KL-Request: 1`。账号从当前会话取得。范围参数 `document`、`folder`、`tag` 是可选 UUID，组合时取交集。

| 方法及路径 | 说明 |
| --- | --- |
| GET /config、POST /test | 读取非敏感模型参数、各模式输出上限和 `web_search` 可用状态。测试会实际调用已配置的模型接口，不搜索网页。 |
| GET /sources | 可按范围和标题 `q` 筛选，`page` 从 1 开始，每页 30 项，返回本范围统计。 |
| POST /sources | `action` 为 `add`、`remove`、`rebuild`。未传范围时必须显式传 `all_documents: true`。 |
| POST /web、POST /web/{doc} | 导入 `url` 到可选 `folder`，或刷新本人的既有网页。重复或可能覆盖本地编辑时返回 409。 |
| GET、POST /chats | 列出会话或用可选的 `title` 创建。 |
| GET、PATCH、DELETE /chats/{id} | 读取历史、更新 `title` 或删除会话和所有问答快照。 |
| POST /chats/{id}/ask | 传入 `question` 和 `mode`。知识库支持 keyword、vector、hybrid（默认）、rerank 和可选范围。chat 为日常对话，reason 为分析推理，两者均不接受文档范围。 |

提问可选以下互斥字段。

- `web_query` 为经用户确认的单行搜索词，1 至 128 字符。省略时不会联网。必须启用官方 DeepSeek 服务。搜索词保存在历史的 `scope.web_query`，网页证据以 `kind: "web"` 区分，包含标题、站点、检索时间、摘要和 URL，无本地文档 ID。
- `regenerate` 为最后一轮 ID。原问题和回答模式须匹配，联网问题需作为新问题重新提交。
- `continue_from` 为最后一条未完成回答的 ID。传原问题和模式，省略范围及搜索词。服务端复核归属、来源和状态后沿用原快照，续写成功后更新同一条记录。

提问响应为 `application/x-ndjson`，每行一个 JSON 对象。按 `type` 处理 `sources` 的候选证据、`delta` 的正文和 `done` 的 ID、模式、耗时。普通对话和推理直接拼接文本，知识库和联网回答按段落用两个换行拼接。续写只推送新增内容。流中 `error` 表示失败，不能只看 HTTP 200。仅收到 `done` 才能确认提交。

已保存部分回答时，`timings.incomplete` 为 `length`、`timeout` 或 `network`，可手动续写。`capacity` 表示达到单条回答总容量，需要另起问题。完整证据和校验过的引文可再次读取会话获取。断开读取可停止，服务商已接收的请求可能继续计费。
