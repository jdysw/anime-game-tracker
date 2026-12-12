# 国服二游日历 (Anime Game Tracker)

> 一站式追踪国服二次元游戏的 **UP 卡池、版本更新、前瞻直播、新游开服与限时活动**。  
> 在线体验：**https://games.zhixia.uk/**

所有日程均自动采集自官方公告接口、官方社区 Wiki 与可信开源数据源，保留原始公告引文与变更历史，并支持一键跳转官方出处。

---

## 核心特性

### 1. 清爽直观的日历与列表体验
- **双视图切换**：默认「**列表**」视图按月份与日期纵向展开（默认展示进行中及全部未来日程，可一键勾选「仅未来 30 天」），并可随时切换「**日历**」月视图总览全局。
- **聚焦核心日程**：默认隐藏琐碎的非卡池常规活动，优先呈现 **卡池（含具体 UP 角色/武器名）、版本更新、前瞻直播、新游开服**；取消勾选「隐藏非卡池、版本更新活动」即可展开全部限时活动。
- **多维筛选与个性化隐藏**：支持按关键词、事件类型、日程状态（未开始 / 进行中 / 已结束）和游戏多选筛选；支持点击「管理显示」自定义隐藏不关注的游戏（本地自动记忆，随时一键恢复）。
- **可追溯的详情抽屉**：点击任意日程即可查看精确起止时间（北京时间）、UP 角色与武器摘要、官方公告直达链接、同版本关联日程及完整变更历史。

### 2. 已覆盖游戏与数据源

| 类别 | 覆盖游戏 | 主要数据源 |
| --- | --- | --- |
| **主力国服二游** | 原神、崩坏：星穹铁道、绝区零、明日方舟、明日方舟：终末地、鸣潮、重返未来：1999、异环、蓝色星原：旅谣 | 官网公告 API / 游戏内公告 API / 库街区官方 Wiki / 蛮啾官方 API / SRA 公共活动 API / `gacha-calendar-core` |
| **前瞻直播** | 原神、星铁、绝区零、明日方舟、终末地、鸣潮、1999、异环、白银之城、蓝色星原、无限大 | B 站官方企业认证号直播预约 API（每 30 分钟自动同步） |
| **新游开服** | 无限大、白银之城、星布谷地、伍六七：暗影交锋、异人之下等 | TapTap 国服新游日历（自动抓取官方图标）+ 官网开服公告 |
| **一键扩展（66 款）** | 蔚蓝档案、无限暖暖、少女前线2：追放、战双帕弥什、崩坏3、P5X、无期迷途、FGO 等 | 集成零依赖 [`gacha-calendar-core`](https://github.com/EastMG/dsh-gacha-calendar) 引擎，配置环境变量即可启用 |

### 3. 工程化采集与自检保障
- **主备源容错与缓存降级**：通过薄桥接层集成上游 `gacha-calendar-core`，保留完整的主备源 Failover、本地持久化缓存降级（`stale`）与三态健康状态（`ok` / `nomatch` / `down`），并支持一条命令跟进上游升级。
- **本地 CPU OCR 识图**：对纯海报长图公告（如官网长图、B 站官方动态海报）自动调用本地 `rapidocr-onnxruntime` 识别文字，无需依赖外部付费 OCR 服务。
- **统一健康检查与审核后台**：
  - `GET /health/collectors`：实时查看全部采集源的运行状态与 `gacha-calendar-core` 定时解析器自检（`selfCheck`）报告。
  - `/admin`：受独立密钥保护的审核与运维后台，可查看公告原文、OCR、采集历史和逐游戏覆盖。人工可以拒绝、补时间发布或关联公告证据。
  - 采集页的「新游核验队列」保留最近 30 天发现的线索，提交官方链接和可核对日期的原文后可发布开服提醒。
  - 公开日程的「订阅日历」可复制 ICS 地址，支持游戏和日程类型筛选，以及可选的带日期预告和预测。

---

## 快速开始（本地运行）

### 环境要求
- Python `3.11+` 与 [`uv`](https://docs.astral.sh/uv/)
- Node.js `20.9+`（用于前端 Next.js 与 `gacha-calendar-core` 桥接）

### 1. 启动后端与采集数据

```bash
# 安装依赖并初始化本地 SQLite 数据库（默认位于 .data/tracker.db）
uv sync --locked
uv run alembic upgrade head

# 手动采集几个数据源体验（可按需组合）
uv run python -m workers.cli --genshin
uv run python -m workers.cli --starrail
uv run python -m workers.cli --zzz
uv run python -m workers.cli --wuwa
uv run python -m workers.cli --promilia
uv run python -m workers.cli --bilibili-livestreams
uv run python -m workers.cli --gacha-core

# 启动 FastAPI 服务（默认 http://127.0.0.1:8000）
uv run uvicorn apps.api.main:app
```

### 2. 启动前端页面

```bash
cd apps/web
npm ci
npm run dev
```

打开 **http://localhost:3000** 即可访问本地日历界面。

---

## 生产部署（Docker Compose + Vercel）

本项目支持前后端分离部署（详细步骤见 [docs/部署.md](docs/部署.md)）：
- **后端（VPS / Docker Compose）**：使用 [compose.production.yaml](compose.production.yaml) 一键拉起 PostgreSQL、Redis、FastAPI、Celery Worker 与 Celery Beat（内置 Python 3.12 + Node 22 运行时与 RapidOCR）。
- **前端（Vercel）**：将 `apps/web` 部署至 Vercel，配置环境变量 `TRACKER_API_URL` 指向后端 API 地址即可。

### 常用运维与扩展命令

```bash
# 1. 一键跟进上游 gacha-calendar-core 最新解析器与游戏列表
uv run python scripts/sync_gacha_core.py

# 2. 查看 gacha-calendar-core 支持的全部 66 款游戏 ID
node workers/gacha_core_bridge.mjs list

# 3. 扩展更多游戏（在 .env.production 中追加游戏 ID，逗号分隔）
TRACKER_GACHA_CORE_GAMES=r1999,nte,ba-cn,wxnn,gf2,zspms

# 4. 运行自动化测试与前端构建检查
uv run pytest -q
npm --prefix apps/web run build
```

---

## 目录结构

```text
├── apps/
│   ├── api/                  # FastAPI 后端（公开日历 API、可见性规则、审核与健康检查）
│   └── web/                  # Next.js (App Router) 前端日历与 /admin 后台
├── workers/
│   ├── collectors/           # 各游戏官方 API、B 站直播/动态、TapTap、SRA、gacha-core 采集器
│   ├── vendor/               # 只读上游 gacha-calendar-core（不直接修改，由脚本同步）
│   ├── gacha_core_bridge.mjs # 零依赖 Node 桥接器（刷新 / 缓存降级 / 解析器自检）
│   ├── ocr.py                # 本地 CPU RapidOCR 海报识字管线
│   └── tasks.py              # Celery Worker 与 Beat 定时采集/审核/自检调度
├── migrations/               # Alembic 数据库迁移脚本
├── scripts/                  # 上游同步与维护脚本
├── infrastructure/           # Dockerfile 与生产环境变量示例
├── docs/                     # 技术规划、来源接入与部署文档
└── tests/                    # 单元测试与接口验收测试
```

---

## 致谢与许可

- 感谢 [EastMG/dsh-gacha-calendar](https://github.com/EastMG/dsh-gacha-calendar)（MIT License）提供的零依赖 `gacha-calendar-core` 引擎与多源解析思路。
- 感谢 [StarRailAssistant](https://starrailassistant.top/reference/public-api/) 提供的免费公共活动 JSON API。
- 本项目主代码基于 **Apache-2.0** 协议开源，详见 [LICENSE](LICENSE)。

## 日程类型同步

修改 `apps/api/public_schema.py` 后，在仓库根目录重新生成前端类型并提交差异。

```bash
uv run python -m scripts.export_calendar_schema > calendar.openapi.json
npx --yes openapi-typescript@7.10.1 calendar.openapi.json --default-non-nullable false -o apps/web/app/generated-calendar.d.ts
```

## 升级与巡检

- 生产环境用同一版本的 Compose 文件和镜像一次更新 Beat、worker、worker-heavy、worker-review。只启动旧 worker 会导致新队列积压。默认并发分别为 2、1、1，可用 TRACKER_WORKER_CONCURRENCY、TRACKER_HEAVY_CONCURRENCY 和 TRACKER_REVIEW_CONCURRENCY 调节。部署前检查 VPS 内存。本地未启用 TRACKER_SPLIT_QUEUES 时仍使用单队列。
- 普通采集使用 celery 队列。OCR、第三方引擎采集与自检、归档及模型提取使用 heavy，审核和巡检使用 review。新增定时采集源在 workers/collector_registry.py 注册，新增游戏在 apps/api/game_registry.py 注册并运行游戏表同步脚本。
- 每 30 分钟在审核 Worker 日志检查 calendar_quality。启用且未暂停的采集源首次成功前为 no_success。距最近一次完全成功超过 3 个采集周期且超过 30 分钟时触发超时告警。invalid_range 表示公开候选中存在结束早于开始的活动。日志告警不向外部服务发送数据。
- API 响应含 Server-Timing。超过 1 秒或返回 5xx 的响应在 API 日志标记路由模板、状态码及耗时。首页预取超时为 1.8 秒，未返回的部分由浏览器补取。公共日程与预告缓存周期为 60 秒，游戏列表为 600 秒。管理接口不参与公共缓存。
- /games 提供独立游戏页面入口，公开日程可通过 /events/{id} 分享。自托管时设置 TRACKER_SITE_URL 为公开站点根地址，重新构建站点地图。

采集器按账号和频道区分部分成功、缓存降级和失败。新游线索由好游快爆和 17173 补充，直播撤回须在后台核验。生产环境已有显式暂停列表时，部署不会自动覆盖。详见[来源接入与健康巡检](docs/来源接入.md)。
