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

此命令从明日方舟国服官网采集最多 6 篇最新公告。官网正文仅写入归档，供下一阶段提取候选事件。[来源接入记录](docs/来源接入.md)

## PostgreSQL 与队列

支持 Docker 的机器可先执行 `docker compose up -d`，为 API、迁移和任务进程设置相同的配置。Compose 凭据仅供本机开发。

```powershell
$env:DATABASE_URL = "postgresql+psycopg://tracker:tracker_local@127.0.0.1:55432/tracker"
$env:CELERY_BROKER_URL = "redis://127.0.0.1:56379/0"
uv run alembic upgrade head
uv run celery -A workers.tasks:app worker --pool=solo --loglevel=INFO
```

提交任务的 CLI 命令追加 `--queue`。原始文件路径须能被任务进程访问。Redis 仅供受信任的进程使用。前台使用 `TRACKER_API_URL` 在构建时配置 API 地址，默认是 `http://127.0.0.1:8000`。

## 验证

```powershell
uv run pytest -q
npm --prefix apps/web run build
```

项目代码采用 Apache-2.0。
