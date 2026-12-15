# 部署与日常运行

## Windows PowerShell 与 Docker

安装能运行 Linux 容器的 Docker Desktop 或连接到具备 Docker Engine 和 Compose 的主机。从仓库根目录运行：

```powershell
python scripts/configure.py
docker compose config --quiet
docker compose up -d --build --wait
Invoke-RestMethod 'http://localhost:8080/api/health'
docker compose ps -a
```

迁移容器成功后退出，数据库、API 和前端持续运行。只把前端端口绑定至宿主回环接口。停止整个应用可用 `docker compose stop`，再次 `docker compose up -d --wait` 即可启动。保留 `pgdata` 数据卷以保留资料。

已有实例升级前请[备份并验证恢复](#完整系统备份)。沿用原项目名、目录和私有 `.env`，更新源码后执行 `docker compose up -d --build --wait`。仅启动旧容器不会更新前端和 API。从已应用迁移 0002 的实例升级到支持联网搜索和继续生成的版本，无需额外迁移。新增参数由 Compose 提供默认值，无须重填密钥。

升级后在「智能问答 → 模型服务」查看生效的输出上限、超时和联网能力。使用自己的反向代理时，请关闭回答接口的响应缓冲，读取超时应长于最长推理等待时间。生产环境建议按需关闭注册和付费联网能力。配置及验收方法见[智能问答指南](rag.md)。

如关闭公开注册，可在宿主机交互式创建账户：

```powershell
docker compose exec backend python -m app.manage create-user YOUR_USERNAME
```

两个 PostgreSQL 密码需分别生成，应用容器只接收应用角色的密码。首次初始化时，Compose 的脚本为应用创建无超级用户、建库或建角色权限的数据库角色。Compose 环境变量的密码用于首次初始化，现有数据卷上的密码轮换应在 PostgreSQL 中完成后同步配置。

## Windows PowerShell 原生开发

1. 安装 Python、uv、Node.js、PostgreSQL 和客户端工具。添加 PostgreSQL 的 `bin` 到 PATH，确认 `psql --version` 与 `pg_dump --version`。
2. 在项目根目录运行 `python scripts/configure.py`。用本地编辑器打开 `.env`，将 `KL_PUBLIC_ORIGIN` 调整为 `http://localhost:5173`。
3. 用本机 PostgreSQL 管理账户执行 `psql -U postgres -d postgres`，在 psql 中运行：

```sql
CREATE ROLE knowledge_lab WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
\password knowledge_lab
CREATE DATABASE knowledge_lab OWNER knowledge_lab ENCODING 'UTF8' TEMPLATE template0;
REVOKE CONNECT ON DATABASE knowledge_lab FROM PUBLIC;
\q
```

为应用角色设置 `.env` 中的 `POSTGRES_PASSWORD`。保留本机绑定与 SCRAM 密码认证。

从仓库根目录分别开启两个 PowerShell 窗口：

```powershell
cd backend
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log --limit-concurrency 32
```

```powershell
cd frontend
npm.cmd ci --ignore-scripts
npm.cmd run dev
```

打开 [http://localhost:5173](http://localhost:5173)。Swagger 与前端静态资源从同一入口提供。Windows 下可以直接使用 `npm.cmd`，无需调整 PowerShell 运行脚本策略。

## Linux 与 HTTPS

原生开发采用相同的 psql 初始化和 uv/npm 命令。将 `python` 换为发行版提供的 `python3`，用 `npm` 代替 `npm.cmd`。部署建议使用 Compose 和具备 TLS 的反向代理。将 `.env` 的 `KL_ENV` 设置为 `production`，`KL_PUBLIC_ORIGIN` 设置为实际公开站点的完整 HTTPS 源，`KL_ALLOW_REGISTRATION` 设置为 `false`。

代理安装在同一宿主机时，Caddy 可使用类似配置：

```caddyfile
knowledge.example.com {
    request_body {
        max_size 24MiB
    }
    header Strict-Transport-Security "max-age=31536000"
    reverse_proxy 127.0.0.1:8080
}
```

使用自己的 DNS 和已验证的证书，公网只开放所需的 HTTP/HTTPS 端口。默认只让 Nginx 把其直接客户端地址传给 API。反向代理接入后，外部用户通常共享应用的 IP 限额。部署多用户公开服务时，可在受信任的边缘代理按真实连接地址限流。生产 Cookie 只在 HTTPS 入口工作。前端生产文件必须由能路由 `/api` 的站点提供。

## 备份、恢复和升级

### 个人知识导出

在「设置 → 数据与状态」下载知识 ZIP。压缩包包含 `documents/<UUID>.md`、`attachments/<UUID>.<扩展名>` 和 `manifest.json`。清单记录原文件名、文档标题、目录、标签、关系和时间戳。Markdown 正文按原样导出，清单提供关系及附件的移植映射。Markdown 导入支持最多 25 个文件，并由后端统一提交事务。历史版本和账户资料随系统备份保留。

### 完整系统备份

数据库自包含文档、标签、附件字节和历史版本。一份一致的 PostgreSQL 归档可恢复这些数据。备份里有密码散列与私密内容，请加密存储并限制读取权限。备份排除登录会话和限流数据，在恢复后重新登录。

原生部署使用对应或更高兼容版本的 PostgreSQL 客户端工具，配置 `PGHOST`、`PGPORT`、`PGUSER` 及受权限保护的 `PGPASSFILE`（也可临时设置 `PGPASSWORD`）。执行：

```powershell
python scripts/backup.py --source knowledge_lab create backups/knowledge-lab-2026-12-07.dump
python scripts/backup.py --source knowledge_lab restore backups/knowledge-lab-2026-12-07.dump --new-database knowledge_lab_recovered --owner knowledge_lab
```

恢复需要具备建库权限且可以切换到应用角色的数据库账户。备份脚本将完成文件原子发布到同目录，目标已存在或文件系统不支持硬链接时停止。恢复校验归档头和目录清单，使用 `createdb` 拒绝任何同名数据库，并在单事务中恢复。操作失败后安全检查目标库再重试，或另选一个新的数据库名。

Compose 可以在容器内导出，再使用 `docker compose cp` 复制二进制文件。PowerShell 示例：

```powershell
$archive = 'knowledge-lab-' + [guid]::NewGuid().ToString('N') + '.dump'
New-Item -ItemType Directory -Path backups -Force | Out-Null
docker compose exec -T db pg_dump -U postgres -d knowledge_lab -Fc --no-owner --no-privileges --exclude-table-data=public.login_sessions --exclude-table-data=public.rate_buckets -f "/tmp/$archive"
if ($LASTEXITCODE -ne 0) { throw 'pg_dump failed' }
docker compose cp "db:/tmp/$archive" "backups/$archive"
if ($LASTEXITCODE -ne 0) { throw 'Backup copy failed' }
docker compose exec -T db rm -- "/tmp/$archive"
Get-FileHash -Algorithm SHA256 -LiteralPath "backups/$archive"
```

在 Linux 可使用 `archive="knowledge-lab-$(date -u +%Y%m%dT%H%M%SZ)-$(openssl rand -hex 8).dump"`、`mkdir -p backups` 与 `sha256sum`。保留散列并定期在独立环境试恢复。

Compose 恢复演练可在现有 PostgreSQL 实例中创建新库。示例假设 `$archive` 是上述已生成的备份文件名：

```powershell
docker compose exec -T db createdb -U postgres --template=template0 --owner=knowledge_lab knowledge_lab_recovered
if ($LASTEXITCODE -ne 0) { throw 'Create recovery database failed' }
docker compose cp "backups/$archive" "db:/tmp/$archive"
if ($LASTEXITCODE -ne 0) { throw 'Restore copy failed' }
docker compose exec -T db pg_restore -U postgres --role=knowledge_lab --single-transaction --exit-on-error --no-owner --no-privileges -d knowledge_lab_recovered "/tmp/$archive"
if ($LASTEXITCODE -ne 0) { throw 'Restore failed' }
docker compose exec -T db rm -- "/tmp/$archive"
```

验证新库的迁移版本、文档数量、样例文档和附件。切换时停止前端和后端，保留原 `.env` 的受限副本，将 `POSTGRES_DB` 指向新库后执行 `docker compose up -d --build --wait`。验证结果后再决定如何处理旧库，回退可切回原配置。归档应来自自己信任的 PostgreSQL 系统备份。

升级应用前先备份并演练恢复，读取迁移脚本，再更新代码和锁文件。Compose 应用升级可用 `docker compose up -d --build --wait`。PostgreSQL 的大版本升级应通过 PostgreSQL 支持的备份恢复或 `pg_upgrade` 计划执行。保留现有卷直至验证新实例及备份。
