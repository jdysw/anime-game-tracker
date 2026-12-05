"use client";

import { useState } from "react";

const statuses = {
  running: "采集中", retrying: "等待重试", failed: "已失败",
  succeeded: "已完成", skipped: "跳过重复", interrupted: "运行中断",
};
const triggers = { manual: "手动", queued: "手动入队", scheduled: "定时" };
const formatter = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", dateStyle: "medium", timeStyle: "short",
});

type LaunchLead = { game_id: string; name: string; hint: string; url: string };

type Run = {
  id: number; source_key: string; trigger: keyof typeof triggers; attempt: number;
  status: keyof typeof statuses; started_at: string; finished_at: string | null;
  error_message: string | null;
  counts: { announcements: number; events: number; rejected: number; launch_leads?: LaunchLead[] } | null;
};
type CoverageGap = { game: string; reason: string; hint: string };
export type CollectionStatus = {
  runs: Run[];
  alerts: Run[];
  launch_discovery?: Run | null;
  coverage_gaps?: CoverageGap[];
};

const SOURCE_LABELS: Record<string, string> = {
  "arknights-cn": "明日方舟 · 官网",
  "endfield-cn": "终末地 · 官网",
  "genshin-cn": "原神 · 游戏内公告",
  "starrail-cn": "星穹铁道 · 官网",
  "zzz-cn": "绝区零 · 官网",
  "wuwa-cn": "鸣潮 · 官网/Wiki",
  "re1999-cn": "重返未来：1999 · 官网",
  "re1999-cn-weibo": "重返未来：1999 · 微博",
  "re1999-cn-bili": "重返未来：1999 · B站动态",
  "nte-cn": "异环 · 官网",
  "nte-cn-bili": "异环 · B站动态",
  "promilia-cn": "蓝色星原 · 蛮啾公告",
  "ffxiv-cn": "最终幻想14 · 官网",
  "silverpalace-cn-launch": "白银之城 · 官方微博",
  "launch-discovery-cn": "好游快爆 · 新游时间表",
  "taptap-cn-launches": "TapTap · 新游开服",
  "bilibili-cn-livestreams": "B站 · 官方前瞻直播",
  "gacha-core-cn": "gacha-core · 聚合卡池",
  "sra-nte": "SRA · 异环活动",
  "community-nte-taptap": "社区预测 · 异环 TapTap",
  "community-wuwa-build": "社区预测 · 鸣潮 WuWaBuild",
};

function sourceLabel(key: string) {
  return SOURCE_LABELS[key] ?? key;
}

export default function CollectionMonitor({ status, error, refresh }: {
  status: CollectionStatus | null; error: boolean; refresh: () => void;
}) {
  const [filter, setFilter] = useState<"all" | "issues" | "running">("all");
  const [query, setQuery] = useState("");
  const leads = status?.launch_discovery?.counts?.launch_leads;
  const normalized = query.normalize("NFKC").trim().toLowerCase();

  const runs = (status?.runs ?? []).filter(run => {
    if (filter === "issues" && !["failed", "retrying", "interrupted"].includes(run.status)) return false;
    if (filter === "running" && run.status !== "running") return false;
    if (!normalized) return true;
    const text = `${sourceLabel(run.source_key)} ${run.source_key} ${run.error_message ?? ""}`.toLowerCase();
    return text.includes(normalized);
  });

  const issueCount = (status?.runs ?? []).filter(run => ["failed", "retrying", "interrupted"].includes(run.status)).length;
  const runningCount = (status?.runs ?? []).filter(run => run.status === "running").length;

  return <section className="admin-card collection-monitor" aria-label="采集运行与告警">
    <div className="panel-header">
      <div>
        <h2>采集运行监控</h2>
        <p>实时追踪各游戏官方接口、聚合引擎与社区预测源的抓取记录。</p>
      </div>
      <button type="button" className="secondary" onClick={refresh}>刷新记录</button>
    </div>

    {error && <p className="review-message error" role="status">采集记录暂时无法刷新，请稍后重试。</p>}
    {!status && !error && <p className="review-empty" role="status">正在加载采集记录…</p>}

    {status && <>
      {status.alerts.length > 0 && <section className="collection-alerts" aria-label="未恢复的告警">
        <h3>未恢复的告警（{status.alerts.length}）</h3>
        <ul>{status.alerts.map(run => <li key={run.id}>
          <strong>{sourceLabel(run.source_key)}</strong>
          <span>{run.error_message || "采集失败"} · {formatter.format(new Date(run.finished_at ?? run.started_at))}</span>
        </li>)}</ul>
      </section>}

      {status.coverage_gaps && status.coverage_gaps.length > 0 && <section className="coverage-gaps" aria-label="版本缺口巡检">
        <h3>版本排期缺口提醒（{status.coverage_gaps.length}）</h3>
        <ul>{status.coverage_gaps.map(gap => <li key={gap.game}>
          <strong>{gap.game}</strong>
          <span>{gap.reason} · {gap.hint}</span>
        </li>)}</ul>
      </section>}

      <div className="panel-toolbar">
        <div className="pill-group" role="group" aria-label="状态筛选">
          <button type="button" className="pill-btn" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
            全部 <span>{status.runs.length}</span>
          </button>
          <button type="button" className="pill-btn" aria-pressed={filter === "issues"} onClick={() => setFilter("issues")}>
            异常 <span>{issueCount}</span>
          </button>
          <button type="button" className="pill-btn" aria-pressed={filter === "running"} onClick={() => setFilter("running")}>
            采集中 <span>{runningCount}</span>
          </button>
        </div>
        <input
          type="search"
          className="toolbar-search"
          value={query}
          placeholder="筛选来源名称或错误信息…"
          onChange={event => setQuery(event.target.value)}
        />
      </div>

      {leads && <details className="leads-box">
        <summary>最新新游线索（{leads.length} 条）</summary>
        {leads.length > 0 ? <ul>{leads.map(lead => <li key={lead.game_id}>
          <a href={lead.url} target="_blank" rel="noreferrer">{lead.name} ↗</a>
          <span>{lead.hint}</span>
        </li>)}</ul> : <p className="review-empty">本轮暂无新游线索。</p>}
      </details>}

      {runs.length === 0 ? <p className="review-empty">{normalized || filter !== "all" ? "没有符合筛选条件的采集记录。" : "暂无采集记录。"}</p> :
        <div className="collection-table" tabIndex={0} role="region" aria-label="最近采集记录">
          <table>
            <thead>
              <tr>
                <th>采集来源</th>
                <th>开始时间（北京时间）</th>
                <th>触发方式</th>
                <th>状态</th>
                <th>结果详情</th>
              </tr>
            </thead>
            <tbody>{runs.map(run => <tr key={run.id}>
              <td>
                <div className="source-cell">
                  <strong>{sourceLabel(run.source_key)}</strong>
                  <code>{run.source_key}</code>
                </div>
              </td>
              <td><time className="mono-time" dateTime={run.started_at}>{formatter.format(new Date(run.started_at))}</time></td>
              <td><span className="muted-cell">{triggers[run.trigger]} · 第 {run.attempt} 次</span></td>
              <td><span className={"run-pill run-" + run.status}>{statuses[run.status]}</span></td>
              <td className="detail-cell">{run.error_message ? <span className="error-text">{run.error_message}</span> : (run.counts?.launch_leads
                ? `新游线索 ${run.counts.launch_leads.length}`
                : run.counts
                  ? `公告 ${run.counts.announcements} · 日程 ${run.counts.events} · 拒收 ${run.counts.rejected}`
                  : "—")}</td>
            </tr>)}</tbody>
          </table>
        </div>}
    </>}
  </section>;
}
