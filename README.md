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

此命令从明日方舟国服官网采集最多 6 篇最新公告。使用 `--endfield` 采集终末地国服官网，使用 `--starrail` 和 `--zzz` 采集星穹铁道和绝区零国服官网。正文写入归档，纯图片稿件另外保留图片地址。[来源接入记录](docs/来源接入.md)

## 提取并复核候选

先升级数据库。配置所选模型的 `TRACKER_LLM_BASE_URL`、`TRACKER_LLM_MODEL` 和 `TRACKER_LLM_API_KEY`。模型服务需要支持 OpenAI 兼容的 Chat Completions。默认使用 `json_schema`，只支持 JSON 对象模式的服务可设 `TRACKER_LLM_OUTPUT_MODE=json`。模型服务支持关闭推理时，可设 `TRACKER_LLM_REASONING_EFFORT=none`，避免推理占满输出额度。运行 `run` 时，所选官网公告的标题和正文会发给该模型服务。

```powershell
uv run alembic upgrade head
uv run python -m workers.extract_cli list
uv run python -m workers.extract_cli run <revision_id>
uv run python -m workers.extract_cli show <batch_id>
```

候选保留原文引文、所在字段、字符位置和年份是否推断。同一公告版本与模型重复运行会返回已有批次。`show` 显示候选编号、审核状态、已有日历事件及其 ID。核对引文、北京时间、推断年份和类别后，可以在受信任的运行环境执行：

```powershell
uv run python -m workers.extract_cli show 1
uv run python -m workers.extract_cli approve 1 1 --reviewer "审核人"
uv run python -m workers.extract_cli reject 1 2 --reviewer "审核人" --reason "公告未给出活动日期"
```

使用实际批次和候选编号。通过审核会立即更新该数据库的日历。`--title` 和 `--kind` 可更正标题、类别。日期必须由已校验的公告原文支持。若原发布公告的新版本修改同一项，审核时追加 `--event-id` 并填写原有事件 ID，可保留改期历史。过期批次的待审项无法发布，既有的审核和已发布内容仍可追溯。相同审核命令重跑会返回原决定；每个候选的审核记录只写入一次。

### 跨公告关联

`show` 会列出同一游戏、地区、类别和开始日期的可能重复项。两边均有开始时刻时，两者需一致。审核时看清来源和时间，再决定：

- 另一篇公告描述同一项时，追加 `--link-event-id 事件ID`。类别和已知时间须兼容。日历会在现有事件的相应版本下显示补充来源和引文。
- 同一时段确有两项独立活动时，追加 `--distinct --reason "独立活动的依据"`，保留审核理由。
- 原发布公告改期时，使用 `--event-id` 更新同一事件。补充公告的引文留在原日程版本，当前版本可重新审核关联。

重复提示按时间和类别筛选，审核者仍需判断活动是否相同。补充公告存在时间冲突时，应先复核原发布公告的日期。

### 网页审核后台

在启动 FastAPI 的终端设置 `TRACKER_ADMIN_USER` 为审核者名称，并设置 `TRACKER_ADMIN_TOKEN` 为至少 24 字符的随机访问密钥。启动 API 和网站后，打开 `/admin` 并输入密钥。审核者身份由服务端写入记录，本阶段支持一组操作者配置。

审核页支持待审和全部批次、公告引文、重复提示、标题或类别更正、独立发布、关联和拒绝。后台和命令行使用同一套发布规则。环境变量仅设置在 API，勿使用 `NEXT_PUBLIC_` 前缀，也勿将密钥写入项目文件。若从本机以外访问，请在 HTTPS 下部署，并限制后台入口的访问范围。

《明日方舟》自动审核每 5 分钟检查最新官网公告快照。模板明确的版本维护、闪断更新和 SideStory 主活动可自动发布。活动商店、限时寻访、时装及礼包等章节有独立的起止时间时，也可自动发布。旧模型对同一章节的候选会由该章节的官网证据接替。月份日期省略年份时，只有官网正文的运营组署名日期能够锚定短期日程才采用。通讯中的模糊时间、冲突及无法校验的日程进入人工审核。审核人可查看归档正文，填写更正后的日期及逐字引文。可运行 `uv run python -m workers.arknights_auto` 手动触发同一规则。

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

使用自定义数据库地址时，请先创建 `.data` 目录，或将 `--schedule` 指向可写的持久目录。启动 Beat 后，已接入的国服官网默认各每 30 分钟采集一次。通过 `TRACKER_ARKNIGHTS_INTERVAL_SECONDS`、`TRACKER_ENDFIELD_INTERVAL_SECONDS`、`TRACKER_STARRAIL_INTERVAL_SECONDS` 和 `TRACKER_ZZZ_INTERVAL_SECONDS` 调整对应来源，最短 60 秒，设为 `0` 可停用。归档和审核分别定时执行。

在 `/admin` 的「采集运行」查看运行记录和未恢复的告警。暂时性网络或官网错误最多自动重试 3 次，以 15、30、60 秒间隔退避。缺文件或无效输入直接记录失败。同一来源已有活跃采集时会跳过重叠任务。运行超过 30 分钟，或重试长时间未到达时，后台会提示中断。后续成功清除该来源的活跃告警，历史记录仍可追溯。告警显示在后台，无需配置外部通知渠道。

## 部署和对象归档

Vercel 前台、VPS 后端、Cloudflare HTTPS 接入、私有 R2 归档和备份恢复步骤见 [分层部署](docs/部署.md)。

## 验证

```powershell
uv run pytest -q
npm --prefix apps/web run build
```

项目代码采用 Apache-2.0。
