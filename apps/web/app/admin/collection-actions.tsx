"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const labels = { launch: "开服", version: "版本", banner: "卡池", activity: "活动" } as const;
type CoverageCell = { state: "official" | "official_preview" | "forecast" | "missing"; date?: string | null; source?: string };
const coverageLabels = { official: "已确认", official_preview: "官方预告", forecast: "预测", missing: "缺口" };
export type Coverage = { game: string; types: Record<keyof typeof labels, CoverageCell> }[];

export function CoverageTable({ load }: { load: () => Promise<Coverage> }) {
  const [rows, setRows] = useState<Coverage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  async function refresh() {
    setBusy(true);
    setError(false);
    try { setRows(await load()); }
    catch { setError(true); }
    finally { setBusy(false); }
  }
  return <section className="space-y-2 rounded-lg border p-4">
    <div className="flex items-center justify-between gap-2">
      <h3 className="font-semibold">游戏日程覆盖</h3>
      <Button type="button" variant="outline" size="sm" onClick={refresh} disabled={busy}>
        {rows ? "刷新覆盖" : "查看覆盖"}
      </Button>
    </div>
    {error && <p role="alert" className="text-sm">读取覆盖失败，请重试。</p>}
    {rows && <div className="overflow-auto">
      <table className="w-full min-w-[36rem] text-left text-xs">
        <thead><tr><th className="p-2">游戏</th>{Object.values(labels).map(label => <th className="p-2" key={label}>{label}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.game} className="border-t">
          <th className="p-2">{row.game}</th>
          {(Object.keys(labels) as (keyof typeof labels)[]).map(kind => {
            const cell = row.types[kind];
            return <td className="p-2" key={kind}>
              {coverageLabels[cell.state]}
              {cell.date && <div>{cell.date}</div>}
              {cell.source && <div className="text-muted-foreground">{cell.source}</div>}
            </td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>}
  </section>;
}

function point(data: FormData, prefix: string) {
  const day = String(data.get(prefix + "_day") ?? "");
  if (!day) return null;
  return {
    day, clock: String(data.get(prefix + "_time") ?? "") || null,
    quote: String(data.get(prefix + "_quote") ?? "").trim(),
    year_inferred: data.has(prefix + "_inferred"),
  };
}

function DateFields({ prefix, label, required }: { prefix: string; label: string; required?: boolean }) {
  return <fieldset className="space-y-2 rounded border p-2">
    <legend className="px-1 text-xs">{label}（北京时间）</legend>
    <div className="flex flex-wrap gap-2">
      <Input aria-label={label + "日期"} name={prefix + "_day"} type="date" className="w-auto" required={required} />
      <Input aria-label={label + "时刻"} name={prefix + "_time"} type="time" className="w-auto" />
    </div>
    <Input aria-label={label + "证据引文"} name={prefix + "_quote"} placeholder="原文中的日期引文" required={required} />
    <label className="text-xs"><input type="checkbox" name={prefix + "_inferred"} /> 原文省略年份</label>
  </fieldset>;
}

export function CandidateDecisionForm({ duplicates, canPublish, submit }: {
  duplicates: { id: number; title: string; starts_on: string }[];
  canPublish: boolean;
  submit: (payload: object) => Promise<void>;
}) {
  const [mode, setMode] = useState("reject");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const start = point(data, "start");
    const end = point(data, "end");
    if (end && !start) {
      setError("补录结束时间时，请一并填写开始时间和引文。");
      return;
    }
    const link = String(data.get("link") ?? "");
    setBusy(true);
    setError("");
    void submit({
      status: mode === "reject" ? "rejected" : "approved",
      reason: data.get("reason"),
      ...(mode === "link" && link ? { link_event_id: Number(link) } : {}),
      ...(start ? { schedule: { start, end } } : {}),
    }).catch(issue => setError(issue instanceof Error ? issue.message : "审核失败。")).finally(() => setBusy(false));
  }
  return <details className="rounded-lg border p-3">
    <summary className="cursor-pointer text-sm font-medium">人工处理</summary>
    <form onSubmit={save} className="mt-3 space-y-3">
      <select aria-label="审核操作" value={mode} onChange={event => setMode(event.target.value)} className="rounded border bg-card p-2 text-sm">
        <option value="reject">拒绝发布</option>
        <option value="publish">发布日程</option>
        <option value="link">关联现有日程</option>
      </select>
      {mode === "link" && <div className="space-y-1">
        <Input aria-label="现有日程编号" name="link" type="number" min={1} required />
        {duplicates.map(item => <p key={item.id} className="text-xs">{item.id} · {item.title} · {item.starts_on}</p>)}
      </div>}
      {mode !== "reject" && <>
        <DateFields prefix="start" label={canPublish ? "更正开始时间（可选）" : "开始时间"} required={!canPublish} />
        <DateFields prefix="end" label="结束时间（可选）" />
      </>}
      <Input aria-label="审核理由" name="reason" placeholder="填写审核理由" maxLength={500} required />
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <Button size="sm" type="submit" disabled={busy}>{busy ? "正在保存…" : "保存决定"}</Button>
    </form>
  </details>;
}

export function LaunchLeadForm({ name, publish }: { name: string; publish: (payload: object) => Promise<number> }) {
  const [state, setState] = useState<"idle" | "saving" | "done">("idle");
  const [error, setError] = useState("");
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setState("saving");
    setError("");
    void publish({ game: data.get("game"), official_url: data.get("url"),
      evidence: data.get("evidence"), start: point(data, "start") })
      .then(() => setState("done"))
      .catch(issue => {
        setError(issue instanceof Error ? issue.message : "发布失败。");
        setState("idle");
      });
  }
  if (state === "done") return <p role="status" className="text-xs">已发布开服提醒。</p>;
  return <details className="rounded border p-2">
    <summary className="cursor-pointer text-xs">核验并发布开服</summary>
    <form className="mt-2 space-y-2" onSubmit={save}>
      <Input name="game" aria-label="规范游戏名" defaultValue={name} required maxLength={150} />
      <Input name="url" aria-label="官方公告链接" placeholder="官方公告 HTTPS 链接" type="url" required />
      <textarea name="evidence" aria-label="官方公告正文摘录" placeholder="粘贴可核对日期的官方正文" required
        maxLength={8000} className="min-h-20 w-full rounded border bg-card p-2 text-sm" />
      <DateFields prefix="start" label="开服时间" required />
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      <Button size="sm" disabled={state === "saving"} type="submit">确认发布</Button>
    </form>
  </details>;
}
