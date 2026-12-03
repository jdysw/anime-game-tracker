# 国服二游日历

聚合中国大陆运营的二次元游戏开服、版本更新和限时活动。项目处于首批开发阶段。[技术规划](docs/技术规划.md) 记录已定选型、验收口径及后续实施顺序。

## 本地预览

需要 Python 3.11+、uv 和 Node.js 20.9+。以下以 PowerShell 为例，在项目根目录执行。

```powershell
uv sync --locked
uv run alembic upgrade head
uv run python -m workers.cli tests/fixtures/announcement.xml --source-key demo --source-name "虚构来源" --game "星港纪事" --source-url https://example.com/demo --publish-structured
uv run python -m workers.cli tests/fixtures/revised.xml --source-key demo --source-name "虚构来源" --game "星港纪事" --source-url https://example.com/demo --publish-structured
uv run uvicorn apps.api.main:app
```

新终端运行：

```powershell
cd apps/web
npm ci
npm run dev
```

打开 http://localhost:3000，在 2026 年 12 月点击「星港纪事 1.1 更新」查看 12 月 18 日和 17 日的记录。数据库默认位于 `.data/tracker.db`。样例日期及链接均为演示用。

CLI 默认归档 RSS 公告内容。显式指定 `--publish-structured` 时，RSS 描述每行使用 `稳定标识|类型|标题|开始日期|结束日期`，类型为 `launch`、`version`、`activity`，结束日期可空。同一公告的完全有效描述代表该公告的完整日程。使用项目维护者验证过的来源，示例选项主要用于开发验收。

## 归档真实官网公告

在项目根目录执行以下命令，或追加 `--queue` 提交至已启动的 Celery。

```powershell
uv sync --locked
uv run alembic upgrade head
uv run python -m workers.cli --arknights
```

此命令从明日方舟国服官网采集最多 6 篇最新公告。使用 `--endfield`、`--starrail`、`--zzz`、`--genshin`、`--wuwa`、`--re1999`、`--nte` 采集其他已接入的国服来源。正文写入归档，纯图片稿件保留图片地址并可进入 OCR 队列。[来源接入记录](docs/来源接入.md)

## 自动审核与候选证据

先升级数据库。配置所选模型的 `TRACKER_LLM_BASE_URL`、`TRACKER_LLM_MODEL` 和 `TRACKER_LLM_API_KEY`。模型服务需要支持 OpenAI 兼容的 Chat Completions。默认使用 `json_schema`，只支持 JSON 对象模式的服务可设 `TRACKER_LLM_OUTPUT_MODE=json`。模型服务支持关闭推理时，可设 `TRACKER_LLM_REASONING_EFFORT=none`，避免推理占满输出额度。运行 `run` 时，所选官网公告的标题和正文会发给该模型服务。

```powershell
uv run alembic upgrade head
uv run python -m workers.extract_cli list
uv run python -m workers.extract_cli run <revision_id>
uv run python -m workers.extract_cli show <batch_id>
```

候选保留原文引文、所在字段、字符位置和年份是否推断。同一公告版本与模型重复运行会返回已有批次。`show` 显示候选证据、审核状态和相关日历事件。

Celery 每 5 分钟运行来源审核和结果收尾。证据通过规则校验后自动发布或关联已发布的日程。含糊、冲突和 OCR 证据不足的候选记为「暂不发布」，在后续规则运行时可根据新版本锚点或公告证据自动通过。原公告及既有审核记录均可追溯。

### 网页审核后台

配置 `TRACKER_ADMIN_USER` 和至少 24 字符的随机访问密钥 `TRACKER_ADMIN_TOKEN`。打开 `/admin` 后可查看审核记录、暂不发布原因、公告引文、新游线索和采集运行。后台只读。环境变量仅设置在 API，密钥不进入前台构建和项目文件。

## PostgreSQL 与队列

支持 Docker 的机器可先执行 `docker compose up -d`，为 API、迁移和任务进程设置相同的配置。Compose 凭据仅供本机开发。

```powershell
$env:DATABASE_URL = "postgresql+psycopg://tracker:tracker_local@127.0.0.1:55432/tracker"
$env:CELERY_BROKER_URL = "redis://127.0.0.1:56379/0"
uv run alembic upgrade head
uv run celery -A workers.tasks:app worker --pool=solo --loglevel=INFO
```

提交任务的 CLI 命令追加 `--queue`。原始文件路径须能被任务进程访问。Redis 仅供受信任的进程使用。前台使用 `TRACKER_API_URL` 在构建时配置 API 地址，默认是 `http://127.0.0.1:8000`。

本地验收使用 PostgreSQL 17.12、Redis 7.4.3 的 Windows 测试实例。验证了 Alembic 迁移、网页审核、不同来源并发提交的去重，以及用 Celery 经 Redis 入队、归档明日方舟国服官网公告。部署环境可继续用上面的 Compose 配置。

### 周期采集与告警

完成迁移并启动 Celery 工作进程后，在独立终端使用相同数据库和队列配置启动一个 Celery Beat 实例：

```powershell
uv run celery -A workers.tasks:app beat --loglevel=INFO --schedule .data/collection-beat
```

使用自定义数据库地址时，请先创建 `.data` 目录，或将 `--schedule` 指向可写的持久目录。启动 Beat 后，已接入的国服来源默认各每 30 分钟采集一次。各来源的 `TRACKER_*_INTERVAL_SECONDS` 配置列于 [生产环境变量示例](infrastructure/production.env.example)，最短 60 秒，设为 `0` 可停用。归档和审核分别定时执行。

在 `/admin` 的「采集运行」查看运行记录和未恢复的告警。暂时性网络或官网错误最多自动重试 3 次，以 15、30、60 秒间隔退避。缺文件或无效输入直接记录失败。同一来源已有活跃采集时会跳过重叠任务。运行超过 30 分钟，或重试长时间未到达时，后台会提示中断。后续成功清除该来源的活跃告警，历史记录仍可追溯。告警显示在后台，无需配置外部通知渠道。

## 部署和对象归档

Vercel 前台、VPS 后端、Cloudflare HTTPS 接入、私有 R2 归档和备份恢复步骤见 [分层部署](docs/部署.md)。

## 验证

```powershell
uv run pytest -q
npm --prefix apps/web run build
```

项目代码采用 Apache-2.0。
