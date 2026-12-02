"use client";

import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import CollectionMonitor from "./collection-monitor";
import type { CollectionStatus } from "./collection-monitor";

const kinds = { launch: "开服", version: "版本", activity: "活动" };
const states = { pending: "待审核", approved: "已通过", rejected: "已拒绝", outdated: "公告已更新" };
type Kind = keyof typeof kinds;
type Point = { day: string; clock: string | null; year_inferred: boolean; quote: string };
type CorrectedSchedule = { start: Point; end: Point | null };
type Existing = { id: number; title: string; kind: Kind; starts_on: string; starts_at: string | null };
type Candidate = {
  number: number; title: string; title_quote: string; kind: Kind; start: Point | null; end: Point | null;
  review: { status: keyof typeof states; reviewer?: string; reason?: string; linked?: boolean; schedule?: CorrectedSchedule | null };
  automation_note?: string;
  possible_duplicates: Existing[];
};
type Batch = {
  batch_id: number; title: string; game: string; source: string; source_url: string;
  candidates: Candidate[]; published_events: Existing[];
  body?: string;
};
type BatchPage = {
  batches: { id: number; title: string; game: string; source: string; current: boolean; remaining: number }[];
  next_before: number | null;
};
type Decision = {
  status: "approved" | "rejected"; reason: string; title?: string; kind?: Kind;
  event_id?: number; link_event_id?: number; distinct?: boolean;
  schedule?: CorrectedSchedule;
};

async function adminRequest<T>(token: string, route: string, decision?: Decision, signal?: AbortSignal): Promise<T> {
  const response = await fetch("/backend/admin" + route, {
    cache: "no-store",
    signal,
    method: decision ? "POST" : "GET",
    headers: { Authorization: "Bearer " + token, ...(decision && { "Content-Type": "application/json" }) },
    body: decision ? JSON.stringify(decision) : undefined,
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : "请求失败，请重试。");
  }
  return response.json();
}

function pointLabel(point: Point) {
  return [point.day, point.clock, point.year_inferred ? "年份待核对" : null].filter(Boolean).join(" ");
}

function CandidateReview({ candidate, published, busy, onDecision }: {
  candidate: Candidate; published: Existing[]; busy: boolean;
  onDecision: (decision: Decision) => void;
}) {
  const [action, setAction] = useState(candidate.start ? "approve" : "reject");
  const [kind, setKind] = useState(candidate.kind);
  const [target, setTarget] = useState("");
  const [title, setTitle] = useState(candidate.title);
  const [reason, setReason] = useState("");
  const [correcting, setCorrecting] = useState(false);
  const [start, setStart] = useState(candidate.start ?? emptyPoint);
  const [end, setEnd] = useState(candidate.end ?? emptyPoint);
  const canPublish = Boolean(candidate.start || correcting);
  const pending = candidate.review.status === "pending";
  const needsTarget = action === "link" || action === "update";
  const needsReason = action === "reject" || action === "distinct";
  const alternate = candidate.possible_duplicates.filter(event => !published.some(item => item.id === event.id));
  const knownTargets = action === "update" ? published : alternate;

  function submit(event: FormEvent) {
    event.preventDefault();
    const decision: Decision = { status: action === "reject" ? "rejected" : "approved", reason };
    if (action !== "reject") decision.kind = kind;
    if (action === "link") decision.link_event_id = Number(target);
    if (action === "update") decision.event_id = Number(target);
    if (action === "distinct") decision.distinct = true;
    if (action !== "reject" && action !== "link") decision.title = title;
    if (action !== "reject" && correcting) decision.schedule = { start, end: end.day ? end : null };
    onDecision(decision);
  }

  return <article className="candidate">
    <div className="candidate-heading">
      <h3>{candidate.title}</h3>
      <span>{candidate.review.linked ? "已关联" : states[candidate.review.status]}</span>
    </div>
    <dl className="candidate-evidence">
      <div><dt>类别</dt><dd>{kinds[candidate.kind]}</dd></div>
      <div><dt>开始（北京时间）</dt><dd>{candidate.review.schedule?.start
        ? pointLabel(candidate.review.schedule.start) : candidate.start ? pointLabel(candidate.start) : "待确认"}</dd></div>
      {(candidate.review.schedule ? candidate.review.schedule.end : candidate.end) &&
        <div><dt>结束（北京时间）</dt><dd>{pointLabel((candidate.review.schedule ? candidate.review.schedule.end : candidate.end)!)}</dd></div>}
    </dl>
    <details open={pending || undefined}>
      <summary>公告引文</summary>
      {[...new Set([candidate.title_quote, candidate.start?.quote, candidate.end?.quote].filter(Boolean))].map(quote =>
        <blockquote key={quote}>{quote}</blockquote>)}
    </details>
    {candidate.review.reviewer && <p>审核者 {candidate.review.reviewer}{candidate.review.reason && " · " + candidate.review.reason}</p>}
    {pending && candidate.automation_note && <p>{candidate.automation_note}</p>}
    {pending && candidate.possible_duplicates.length > 0 && <div className="review-matches">
      <strong>可能重复</strong>
      <ul>{candidate.possible_duplicates.map(item =>
        <li key={item.id}>#{item.id} {item.title} · {item.starts_on} {item.starts_at}</li>)}</ul>
    </div>}
    {pending && <form className="decision-form" onSubmit={submit}>
      <label className="schedule-toggle"><input type="checkbox" checked={correcting} onChange={event => {
        setCorrecting(event.target.checked);
        if (!event.target.checked && !candidate.start) setAction("reject");
      }} />校正时间</label>
      <label>处理方式<select value={action} onChange={(event) => {
        setAction(event.target.value);
        setTarget("");
        setReason("");
      }}>
        <option value="approve" disabled={!canPublish}>发布新事件</option>
        <option value="update" disabled={!canPublish || !published.length}>更新同公告事件</option>
        <option value="link" disabled={!canPublish}>关联其他公告的事件</option>
        <option value="distinct" disabled={!canPublish}>确认是独立事件</option>
        <option value="reject">拒绝候选</option>
      </select></label>
      {action !== "reject" && <label>发布类别<select value={kind} onChange={event => setKind(event.target.value as Kind)}>
        {Object.entries(kinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>}
      {action !== "reject" && action !== "link" && <label>发布标题
        <input required maxLength={200} value={title} onChange={event => setTitle(event.target.value)} />
      </label>}
      {correcting && action !== "reject" && <div className="schedule-edit">
        <SchedulePoint label="开始" required point={start} onChange={setStart} />
        <SchedulePoint label="结束" required={Boolean(end.day)} point={end} onChange={setEnd} />
      </div>}
      {needsTarget && <label>已有事件 ID
        <input required type="number" min={1} value={target} onChange={event => setTarget(event.target.value)} />
      </label>}
      {needsTarget && knownTargets.length > 0 && <div className="review-targets">
        {knownTargets.map(item => <button type="button" className="secondary" key={item.id}
          onClick={() => setTarget(String(item.id))}>#{item.id} {item.title}</button>)}
      </div>}
      {needsReason && <label>审核理由
        <input required maxLength={500} value={reason} onChange={event => setReason(event.target.value)} />
      </label>}
      <button disabled={busy} type="submit">{action === "reject" ? "拒绝候选" :
        action === "link" ? "确认关联" : "确认并发布"}</button>
    </form>}
  </article>;
}

const emptyPoint: Point = { day: "", clock: null, year_inferred: true, quote: "" };

function SchedulePoint({ label, required, point, onChange }: {
  label: string; required: boolean; point: Point; onChange: (point: Point) => void;
}) {
  return <fieldset>
    <legend>{label}</legend>
    <label>{label}日期<input type="date" required={label === "开始"} value={point.day}
      onChange={event => onChange({ ...point, day: event.target.value })} /></label>
    <label>{label}时刻<input type="time" value={point.clock ?? ""}
      onChange={event => onChange({ ...point, clock: event.target.value || null })} /></label>
    <label>{label}原文引文<textarea required={required} maxLength={400} value={point.quote}
      onChange={event => onChange({ ...point, quote: event.target.value })} /></label>
  </fieldset>;
}

export default function ReviewDesk() {
  const [token, setToken] = useState("");
  const [page, setPage] = useState<BatchPage | null>(null);
  const [batch, setBatch] = useState<Batch | null>(null);
  const [pending, setPending] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [view, setView] = useState<"review" | "collection">("review");
  const [collection, setCollection] = useState<CollectionStatus | null>(null);
  const [collectionError, setCollectionError] = useState(false);
  const authenticated = page !== null;

  const refreshCollection = useCallback(async (signal?: AbortSignal) => {
    try {
      const result = await adminRequest<CollectionStatus>(token, "/collection", undefined, signal);
      if (!signal?.aborted) {
        setCollection(result);
        setCollectionError(false);
      }
    } catch {
      if (!signal?.aborted) setCollectionError(true);
    }
  }, [token]);

  useEffect(() => {
    if (!authenticated) return;
    const controller = new AbortController();
    void refreshCollection(controller.signal);
    const interval = window.setInterval(() => void refreshCollection(controller.signal), 30000);
    return () => { controller.abort(); window.clearInterval(interval); };
  }, [authenticated, refreshCollection]);

  async function load(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try { await task(); }
    catch (issue) { setError(issue instanceof Error ? issue.message : "操作失败。"); }
    finally { setBusy(false); }
  }

  function refresh(pendingOnly: boolean, before?: number) {
    return adminRequest<BatchPage>(token, "/batches?pending=" + pendingOnly + (before ? "&before=" + before : ""));
  }

  function filter(pendingOnly: boolean, before?: number) {
    void load(async () => {
      const next = await refresh(pendingOnly, before);
      setPage(next);
      setPending(pendingOnly);
      setBatch(null);
    });
  }

  function decide(candidate: Candidate, decision: Decision) {
    if (!batch) return;
    const route = "/batches/" + batch.batch_id;
    void load(async () => {
      await adminRequest(token, route + "/candidates/" + candidate.number + "/decision", decision);
      const [nextBatch, nextPage] = await Promise.all([
        adminRequest<Batch>(token, route), refresh(pending),
      ]);
      setBatch(nextBatch);
      setPage(nextPage);
      setNotice("已保存审核决定。");
    });
  }

  return <>
    {error && <p className="review-message error" role="alert">{error}</p>}
    {notice && <p className="review-message" role="status">{notice}</p>}
    {!page ? <form className="review-login" onSubmit={event => { event.preventDefault(); filter(true); }}>
      <label>访问密钥<input required type="password" autoComplete="off" value={token}
        onChange={event => setToken(event.target.value)} /></label>
      <button type="submit" disabled={busy}>进入审核</button>
    </form> : <>
      <nav className="admin-views" aria-label="管理后台">
        <button type="button" className="secondary" aria-pressed={view === "review"}
          onClick={() => setView("review")}>候选审核</button>
        <button type="button" className="secondary" aria-pressed={view === "collection"}
          onClick={() => setView("collection")}>
          采集运行{collection?.alerts.length ? "（" + collection.alerts.length + " 条告警）" : ""}
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={() => {
          setPage(null); setBatch(null); setToken(""); setError(""); setNotice("");
          setCollection(null); setCollectionError(false); setView("review");
        }}>退出</button>
      </nav>
      {view === "collection" ? <CollectionMonitor status={collection} error={collectionError}
        refresh={() => void refreshCollection()} /> : <div className="review-layout" aria-busy={busy}>
      <aside className="review-queue" aria-label="审核批次">
        <div className="review-filters">
          <button type="button" className="secondary" aria-pressed={pending} disabled={busy} onClick={() => filter(true)}>待审核</button>
          <button type="button" className="secondary" aria-pressed={!pending} disabled={busy} onClick={() => filter(false)}>全部</button>
        </div>
        {page.batches.length === 0 && <p>{pending ? "没有待审核批次。" : "尚无候选批次。"}</p>}
        <ul>{page.batches.map(item => <li key={item.id}><button type="button" className="queue-item"
          aria-pressed={batch?.batch_id === item.id} disabled={busy}
          onClick={() => void load(async () => setBatch(await adminRequest<Batch>(token, "/batches/" + item.id)))}>
          <strong>{item.title}</strong>
          <span>{item.game} · {item.current ? item.remaining + " 条待审核" : "公告已更新"}</span>
        </button></li>)}</ul>
        {page.next_before && <button type="button" className="secondary" disabled={busy}
          onClick={() => filter(pending, page.next_before ?? undefined)}>下一页</button>}
      </aside>
      <section className="review-sheet" aria-label="批次详情">
        {!batch ? <p>选择公告批次查看候选日程。</p> : <>
          <h2>{batch.title}</h2>
          <a href={batch.source_url} target="_blank" rel="noreferrer">{batch.source}原文</a>
          {batch.body && <details className="review-original"><summary>查看归档正文</summary><pre>{batch.body}</pre></details>}
          {batch.candidates.length === 0 && <p>此公告没有候选日程。</p>}
          {batch.candidates.map(candidate => <CandidateReview key={batch.batch_id + "-" + candidate.number}
            candidate={candidate} published={batch.published_events} busy={busy}
            onDecision={decision => decide(candidate, decision)} />)}
        </>}
      </section>
      </div>}
    </>}
  </>;
}
