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

export type ManualPreviewItem = {
  id: number;
  game: string;
  version: string;
  kind: "version" | "banner";
  phase: string;
  pool: string;
  title: string;
  aliases: string[];
  day: string;
  official: boolean;
  estimate: string | null;
  source: string;
  url: string;
  created_by: string;
  created_at: string;
};

export type NewManualPreview = {
  game: string;
  version: string;
  kind: "version" | "banner";
  phase: string;
  pool: "" | "role" | "weapon";
  title: string;
  day: string;
  official: boolean;
  source: string;
  url: string;
};

export type ForecastList = {
  pending_count: number;
  items: ForecastCandidate[];
  manual_previews?: ManualPreviewItem[];
  supported_games?: string[];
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
  onCreateManual,
  onDeleteManual,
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
  onCreateManual: (payload: NewManualPreview) => Promise<void>;
  onDeleteManual: (id: number) => Promise<void>;
}) {
  const [draftTitles, setDraftTitles] = useState<Record<string, string>>({});
  const [draftAliases, setDraftAliases] = useState<Record<string, string>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [savedKey, setSavedKey] = useState<string | null>(null);
  const [actionError, setActionError] = useState("");
  const [filter, setFilter] = useState<"all" | "pending" | "live" | "ignored">("all");
  const [query, setQuery] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<NewManualPreview>({
    game: "白银之城",
    version: "",
    kind: "version",
    phase: "",
    pool: "",
    title: "",
    day: "",
    official: true,
    source: "官方前瞻预告",
    url: "",
  });

  async function submitManual(event: React.FormEvent) {
    event.preventDefault();
    setCreating(true);
    setActionError("");
    try {
      await onCreateManual(form);
      setForm(prev => ({ ...prev, version: "", phase: "", title: "", day: "", url: "" }));
      setShowAdd(false);
    } catch (issue) {
      setActionError(issue instanceof Error ? issue.message : "补录失败，请检查输入。");
    } finally {
      setCreating(false);
    }
  }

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
        <h2>社区预测与官方预告</h2>
        <p>管理自动抓取的社区预测候选，或一键补录官方前瞻版本/卡池预告（实时生效，无需重新发版）。</p>
      </div>
      <div className="panel-header-actions">
        <button type="button" onClick={() => setShowAdd(value => !value)}>
          {showAdd ? "收起表单" : "+ 补录官方预告"}
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={refresh}>刷新</button>
      </div>
    </div>

    {showAdd && <form className="manual-preview-form" onSubmit={event => void submitManual(event)}>
      <div className="manual-grid">
        <label>
          <span>游戏</span>
          <select value={form.game} onChange={e => setForm(prev => ({ ...prev, game: e.target.value }))}>
            {(data?.supported_games ?? ["白银之城", "原神", "崩坏：星穹铁道", "绝区零", "鸣潮", "异环", "重返未来：1999", "明日方舟", "明日方舟：终末地", "蓝色星原：旅谣"]).map(g =>
              <option key={g} value={g}>{g}</option>)}
          </select>
        </label>
        <label>
          <span>类型</span>
          <select value={form.kind} onChange={e => setForm(prev => ({
            ...prev,
            kind: e.target.value as "version" | "banner",
            pool: e.target.value === "banner" ? "role" : "",
          }))}>
            <option value="version">版本更新</option>
            <option value="banner">卡池预告</option>
          </select>
        </label>
        <label>
          <span>版本号</span>
          <input required placeholder="如 1.1" value={form.version}
            onChange={e => setForm(prev => ({ ...prev, version: e.target.value }))} />
        </label>
        <label>
          <span>日期</span>
          <input required type="date" value={form.day}
            onChange={e => setForm(prev => ({ ...prev, day: e.target.value }))} />
        </label>
        {form.kind === "banner" && <label>
          <span>期次</span>
          <input placeholder="如 上半 / 第二期" value={form.phase}
            onChange={e => setForm(prev => ({ ...prev, phase: e.target.value }))} />
        </label>}
        <label className="manual-span-2">
          <span>展示标题</span>
          <input required placeholder="如 1.1 版本「旧愿与新雪」" value={form.title}
            onChange={e => setForm(prev => ({ ...prev, title: e.target.value }))} />
        </label>
        <label>
          <span>来源名称</span>
          <input required value={form.source}
            onChange={e => setForm(prev => ({ ...prev, source: e.target.value }))} />
        </label>
        <label className="manual-span-2">
          <span>官方来源链接（https）</span>
          <input required type="url" placeholder="https://..." value={form.url}
            onChange={e => setForm(prev => ({ ...prev, url: e.target.value }))} />
        </label>
        <label className="manual-checkbox">
          <input type="checkbox" checked={form.official}
            onChange={e => setForm(prev => ({ ...prev, official: e.target.checked }))} />
          <span>标记为官方预告（取消勾选则显示为社区预测）</span>
        </label>
      </div>
      <div className="forecast-actions">
        <button type="submit" disabled={creating}>{creating ? "保存中…" : "确认上线"}</button>
        <button type="button" className="secondary" onClick={() => setShowAdd(false)}>取消</button>
      </div>
    </form>}

    {data?.manual_previews && data.manual_previews.length > 0 && <div className="manual-preview-list">
      <h3>已手动补录（{data.manual_previews.length}）</h3>
      <ul>{data.manual_previews.map(item => <li key={item.id} className="manual-preview-row">
        <div>
          <span className="game-pill">{item.game}</span>
          <span className="meta-pill">{item.version}{item.phase ? " · " + item.phase : ""}</span>
          <strong>{item.title}</strong>
          <span className="muted-cell">{item.day} · {item.source}</span>
        </div>
        <button type="button" className="secondary mini-btn" disabled={busy}
          onClick={() => void onDeleteManual(item.id)}>删除</button>
      </li>)}</ul>
    </div>}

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
