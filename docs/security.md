# 安全与仓库检查

## 账户、请求和数据访问

- Argon2id 参数定义在 `app/services/accounts.py`。明文密码仅用于当前请求验证或散列。匿名登录使用一个预计算的替代散列执行验证。
- 服务端生成 256 位随机会话令牌，数据库只保存 SHA-256 摘要。Cookie 使用 `HttpOnly`、`SameSite=Lax`、根路径及明确的到期时间。生产使用 `Secure` 和 `__Host-` 前缀。退出吊销当前会话，改密码吊销该用户全部会话。
- 登录每 15 分钟限制同一用户名 20 次、同一客户端 IP 60 次，注册每 IP 12 次。计数在 PostgreSQL 中原子更新。共享出口或反向代理会共享 IP 额度。需要互联网公开服务时，在最外层反向代理设置连接、速率及请求体大小限制。
- 所有写请求要求自定义请求头，浏览器来源必须匹配允许名单。生产 CORS 只接受明确的 HTTPS 源。服务资源读取和写入检查账户 ID，组合外键防止跨账户关联。
- 参数化查询以及输入长度和类型约束保护数据库。响应错误只提供固定消息与请求 ID。FastAPI 和 Nginx 的请求访问日志默认关闭，避免把查询词写入日志。
- HTML 在 Markdown 渲染中被丢弃。链接经过 URL 白名单转换，KaTeX 在 `trust: false` 下运行，公式扩展和大小受限。图片只自动加载当前站点的附件，避免外部图床获知阅读行为。

## 附件边界

上传要求安全文件名和允许的内容类型。文件名不会用于系统文件路径。Pillow 验证 PNG、JPEG、WebP、GIF 的识别结果、尺寸和格式结构。UTF-8 文本检查控制字节。PDF 检查文件头和结束标记，经授权下载后由本地 PDF.js 在浏览器 worker 中绘制页面。PDF 内容从未作为同源活动文档嵌入。

直接下载默认使用 `Content-Disposition: attachment`，只有受支持的图像可请求内联。附件响应附加 `nosniff`、禁止缓存与 CSP 限制。附件额度与上传限制之外，服务还限制整个 HTTP 请求体。附件验证用于限制支持的格式及解析面，无法判断文件内容来源或业务可信性。

## 发布前检查

可公开内容包括源代码、脱敏配置模板、锁文件、迁移、测试与合成测试数据、CI、部署脚本、许可证和经审查的演示截图。保留以下内容在工作区的忽略目录、独立数据卷或受控备份介质：

- 真实 `.env`、私钥、令牌、证书密钥和带认证的包工具配置。
- 附件、个人 Markdown、真实数据库、SQL dump、知识 ZIP、热备目录、日志、浏览器数据和诊断输出。
- 虚拟环境、`node_modules`、编译产物、缓存和编辑器私有配置。

执行仓库检查并查看提交候选清单：

```powershell
python scripts/check_repository.py
git status --short
git diff --cached --name-status
git ls-files
git log --oneline --all
gitleaks git . --log-opts=--all --redact=100 --no-banner
```

对工作树候选内容可用 `python scripts/check_repository.py --snapshot runtime/review-candidate` 创建只含 Git 候选文件的临时副本，再运行 `gitleaks dir runtime/review-candidate --redact=100 --no-banner`。对正在使用的 Git 实例在提交前重新审查暂存清单。文件名、截图、锁文件和密钥指纹也可能包含私人信息，需要人工确认。

若发现凭据曾经进入提交，立即撤销或轮换凭据，检查公开范围和第三方镜像，通知实际受影响人员，保留调查记录。清理或改写历史需要维护者批准及协调所有克隆、分支和缓存。忽略规则只控制未跟踪文件的候选范围。

依赖审计运行 `npm audit` 与 `pip-audit`，扫描结果随公告更新。CI 保持只读仓库权限。生产部署与备份放在独立的运维环境中。
