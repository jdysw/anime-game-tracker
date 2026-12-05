"use client";

import { useState } from "react";

export type ForecastCandidate = {
  candidate_key: string;
  source_key: string;
  source_name: string;
  source_url: string;
  tier: string;
  game: string;
  version: string;
  phase: string;
  kind: "banner" | "version";
  raw_slug: string;
  title: string;
  raw_title: string;
  aliases: string[];
  estimated_on: string | null;
  evidence: string;
  observed_at: string;
  status: "pending" | "published" | "approved" | "ignored";
  needs_name: boolean;
  reviewer: string | null;
  reviewed_at: string | null;
};

export type ForecastList = {
  pending_count: number;
  items: ForecastCandidate[];
};

const statusLabels: Record<ForecastCandidate["status"], string> = {
  pending: "待核名",
  published: "自动上线",
  approved: "已人工通过",
  ignored: "已忽略",
};

export default function ForecastManager({
  data,
  error,
  busy,
  refresh,
  onDecide,
}: {
  data: ForecastList | null;
  error: boolean;
  busy: boolean;
  refresh: () => void;
  onDecide: (
    item: ForecastCandidate,
    status: "approved" | "ignored" | "reset",
    title?: string,
    aliases?: string[],
  ) => Promise<void>;
}) {
  const [draftTitles, setDraftTitles] = useState<Record<string, string>>({});
  const [draftAliases, setDraftAliases] = useState<Record<string, string>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [savedKey, setSavedKey] = useState<string | null>(null);
  const [actionError, setActionError] = useState("");
  const [filter, setFilter] = useState<"all" | "pending" | "live" | "ignored">("all");
  const [query, setQuery] = useState("");

  async function submit(item: ForecastCandidate, status: "approved" | "ignored" | "reset") {
    setSavingKey(item.candidate_key);
    setActionError("");
    setSavedKey(null);
    try {
      const title = (draftTitles[item.candidate_key] ?? item.title).trim();
      const aliasRaw = draftAliases[item.candidate_key] ?? item.aliases.join(" / ");
      const aliases = aliasRaw.split(/[/／,，、]/).map(s => s.trim()).filter(Boolean);
      await onDecide(item, status, title, aliases);
      setSavedKey(item.candidate_key);
    } catch (issue) {
      setActionError(issue instanceof Error ? issue.message : "保存失败，请重试。");
    } finally {
      setSavingKey(null);
    }
  }

  const allItems = data?.items ?? [];
  const normalized = query.normalize("NFKC").trim().toLowerCase();
  const filtered = allItems.filter(item => {
    if (filter === "pending" && item.status !== "pending") return false;
    if (filter === "live" && item.status !== "published" && item.status !== "approved") return false;
    if (filter === "ignored" && item.status !== "ignored") return false;
    if (!normalized) return true;
    const text = `${item.game} ${item.version} ${item.title} ${item.raw_slug} ${item.source_name}`.toLowerCase();
    return text.includes(normalized);
  });

  const liveCount = allItems.filter(item => item.status === "published" || item.status === "approved").length;
  const ignoredCount = allItems.filter(item => item.status === "ignored").length;

  return <section className="admin-card forecast-panel" aria-label="社区预测候选">
    <div className="panel-header">
      <div>
        <h2>社区预测候选</h2>
        <p>管理持续采集源（L1）与社区帖（L2）提取的预测条目；未识别中文名的新角色可直接核名上线或忽略，无需改代码发版。</p>
      </div>
      <button type="button" className="secondary" disabled={busy} onClick={refresh}>刷新候选</button>
    </div>

    {actionError && <p className="review-message error" role="alert">{actionError}</p>}
    {error && <p className="review-message error" role="alert">无法加载预测候选列表，请稍后重试。</p>}

    {!data ? <p className="review-empty">正在加载预测候选…</p> : <>
      <div className="panel-toolbar">
        <div className="pill-group" role="group" aria-label="状态筛选">
          <button type="button" className="pill-btn" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
            全部 <span>{allItems.length}</span>
          </button>
          <button type="button" className="pill-btn" aria-pressed={filter === "pending"} onClick={() => setFilter("pending")}>
            待核名 <span>{data.pending_count}</span>
          </button>
          <button type="button" className="pill-btn" aria-pressed={filter === "live"} onClick={() => setFilter("live")}>
            已上线 <span>{liveCount}</span>
          </button>
          <button type="button" className="pill-btn" aria-pressed={filter === "ignored"} onClick={() => setFilter("ignored")}>
            已忽略 <span>{ignoredCount}</span>
          </button>
        </div>
        <input
          type="search"
          className="toolbar-search"
          value={query}
          placeholder="搜索游戏、角色名或标识…"
          onChange={event => setQuery(event.target.value)}
        />
      </div>

      {filtered.length === 0 ? <p className="review-empty">
        {normalized || filter !== "all" ? "没有符合条件的预测候选。" : "当前尚无社区预测快照。"}
      </p> : <div className="forecast-list">{filtered.map(item => {
        const titleVal = draftTitles[item.candidate_key] ?? item.title;
        const aliasVal = draftAliases[item.candidate_key] ?? item.aliases.join(" / ");
        const disabled = busy || savingKey === item.candidate_key;
        const tone = item.status === "ignored" ? "rejected" : item.status === "pending" ? "pending" : "approved";
        return <article key={item.candidate_key} className={"candidate forecast-card tone-" + tone}>
          <div className="candidate-heading">
            <div className="forecast-title-group">
              <span className="game-pill">{item.game}</span>
              <span className="meta-pill">{item.version}{item.phase ? " · " + item.phase : ""}</span>
              <h3>{item.title}</h3>
            </div>
            <div className="forecast-status-group">
              {savedKey === item.candidate_key && <span className="saved-pill">已生效</span>}
              <span className={"review-status status-" + tone}>{statusLabels[item.status]}</span>
            </div>
          </div>
          <dl className="candidate-evidence">
            <div><dt>来源</dt><dd><a href={item.source_url} target="_blank" rel="noreferrer">{item.source_name}（{item.tier}）↗</a></dd></div>
            <div><dt>预计日期</dt><dd>{item.estimated_on || "按版本日期锚定"}</dd></div>
            <div><dt>原始标识</dt><dd><code>{item.raw_slug}</code></dd></div>
            {item.reviewer && <div><dt>人工处理</dt><dd>{item.reviewer}</dd></div>}
          </dl>
          <blockquote>{item.evidence}</blockquote>
          <div className="forecast-controls">
            <label>
              <span>中文名称</span>
              <input type="text" value={titleVal} disabled={disabled}
                onChange={event => setDraftTitles(prev => ({ ...prev, [item.candidate_key]: event.target.value }))} />
            </label>
            <label>
              <span>匹配别名（用 / 分隔）</span>
              <input type="text" value={aliasVal} disabled={disabled}
                onChange={event => setDraftAliases(prev => ({ ...prev, [item.candidate_key]: event.target.value }))} />
            </label>
            <div className="forecast-actions">
              <button type="button" disabled={disabled || !titleVal.trim()}
                onClick={() => void submit(item, "approved")}>
                {savingKey === item.candidate_key ? "保存中…" : "通过上线"}
              </button>
              <button type="button" className="secondary" disabled={disabled}
                onClick={() => void submit(item, "ignored")}>忽略</button>
              {(item.status === "approved" || item.status === "ignored") && <button type="button"
                className="secondary" disabled={disabled}
                onClick={() => void submit(item, "reset")}>恢复默认</button>}
            </div>
          </div>
        </article>;
      })}</div>}
    </>}
  </section>;
}
