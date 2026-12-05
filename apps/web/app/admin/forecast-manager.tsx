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
  const [actionError, setActionError] = useState("");

  async function submit(item: ForecastCandidate, status: "approved" | "ignored" | "reset") {
    setSavingKey(item.candidate_key);
    setActionError("");
    try {
      const title = (draftTitles[item.candidate_key] ?? item.title).trim();
      const aliasRaw = draftAliases[item.candidate_key] ?? item.aliases.join(" / ");
      const aliases = aliasRaw.split(/[/／,，、]/).map(s => s.trim()).filter(Boolean);
      await onDecide(item, status, title, aliases);
    } catch (issue) {
      setActionError(issue instanceof Error ? issue.message : "保存失败，请重试。");
    } finally {
      setSavingKey(null);
    }
  }

  return <section className="forecast-panel" aria-label="社区预测候选">
    <div className="forecast-head">
      <div>
        <h2>社区预测候选</h2>
        <p>查看持续采集源（L1）与社区帖（L2）提取的预测条目；未识别中文名的新角色可直接核名上线或忽略，无需改代码发版。</p>
      </div>
      <button type="button" className="secondary" disabled={busy} onClick={refresh}>刷新</button>
    </div>
    {actionError && <p className="review-message error" role="alert">{actionError}</p>}
    {error && <p className="review-message error" role="alert">无法加载预测候选列表，请稍后重试。</p>}
    {!data ? <p className="review-empty">正在加载预测候选…</p> :
      data.items.length === 0 ? <p className="review-empty">当前尚无社区预测快照。</p> :
      <div className="forecast-list">{data.items.map(item => {
        const titleVal = draftTitles[item.candidate_key] ?? item.title;
        const aliasVal = draftAliases[item.candidate_key] ?? item.aliases.join(" / ");
        const disabled = busy || savingKey === item.candidate_key;
        return <article key={item.candidate_key} className="candidate forecast-card">
          <div className="candidate-heading">
            <h3>
              {item.game} {item.version}{item.phase ? " · " + item.phase : ""} · {item.title}
            </h3>
            <span className={"review-status status-" + (item.status === "ignored" ? "rejected" : item.status === "pending" ? "pending" : "approved")}>
              {statusLabels[item.status]}
            </span>
          </div>
          <dl className="candidate-evidence">
            <div><dt>来源</dt><dd><a href={item.source_url} target="_blank" rel="noreferrer">{item.source_name}（{item.tier}）↗</a></dd></div>
            <div><dt>预计日期</dt><dd>{item.estimated_on || "按版本锚定"}</dd></div>
            <div><dt>原始标识</dt><dd><code>{item.raw_slug}</code></dd></div>
          </dl>
          <blockquote>{item.evidence}</blockquote>
          {item.reviewer && <p className="forecast-audit">人工处理：{item.reviewer} · {item.reviewed_at}</p>}
          <div className="forecast-controls">
            <label>
              中文名称
              <input type="text" value={titleVal} disabled={disabled}
                onChange={event => setDraftTitles(prev => ({ ...prev, [item.candidate_key]: event.target.value }))} />
            </label>
            <label>
              别名（/ 分隔）
              <input type="text" value={aliasVal} disabled={disabled}
                onChange={event => setDraftAliases(prev => ({ ...prev, [item.candidate_key]: event.target.value }))} />
            </label>
            <div className="forecast-actions">
              <button type="button" disabled={disabled || !titleVal.trim()}
                onClick={() => void submit(item, "approved")}>通过上线</button>
              <button type="button" className="secondary" disabled={disabled}
                onClick={() => void submit(item, "ignored")}>忽略</button>
              {(item.status === "approved" || item.status === "ignored") && <button type="button"
                className="secondary" disabled={disabled}
                onClick={() => void submit(item, "reset")}>恢复默认</button>}
            </div>
          </div>
        </article>;
      })}</div>}
  </section>;
}
