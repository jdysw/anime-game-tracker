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
  content_kind?: string;
  candidates: Candidate[]; published_events: Existing[];
  body?: string;
  ocr_text?: string | null;
};

const SESSION_KEY = "tracker_admin_token";

function mediaUrls(body?: string) {
  if (!body) return [];
  return body.split(/\r?\n/).map(line => line.trim()).filter(line =>
    /^https?:\/\/\S+\.(?:png|jpe?g|webp|gif)(?:\?\S*)?$/i.test(line)
  );
}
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
  const [copyStatus, setCopyStatus] = useState("");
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
      <span className={"review-status status-" + candidate.review.status}>
        {candidate.review.linked ? "已关联" : states[candidate.review.status]}
      </span>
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
      {[...new Set([candidate.title_quote, candidate.start?.quote, candidate.end?.quote].filter((quote): quote is string => Boolean(quote)))].map(quote =>
        <div className="review-quote" key={quote}>
          <blockquote>{quote}</blockquote>
          <button type="button" className="secondary" onClick={async () => {
            try { await navigator.clipboard.writeText(quote); setCopyStatus("已复制引文。"); }
            catch { setCopyStatus("无法复制，请直接选中引文。"); }
          }}>复制</button>
        </div>)}
      {copyStatus && <p className="review-copy-status" role="status">{copyStatus}</p>}
    </details>
    {candidate.review.reviewer && <p>审核者 {candidate.review.reviewer}{candidate.review.reason && " · " + candidate.review.reason}</p>}
    {pending && candidate.automation_note && <p className="review-attention">{candidate.automation_note}</p>}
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
  const [queueQuery, setQueueQuery] = useState("");
  const [cursors, setCursors] = useState<(number | null)[]>([null]);
  const [candidateNumber, setCandidateNumber] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [view, setView] = useState<"review" | "collection">("review");
  const [collection, setCollection] = useState<CollectionStatus | null>(null);
  const [collectionError, setCollectionError] = useState(false);
  const [lineCopied, setLineCopied] = useState("");
  const authenticated = page !== null;

  useEffect(() => {
    const saved = window.sessionStorage.getItem(SESSION_KEY);
    if (!saved) return;
    setToken(saved);
    setBusy(true);
    adminRequest<BatchPage>(saved, "/batches?pending=true")
      .then(next => { setPage(next); setPending(true); setCursors([null]); })
      .catch(() => { window.sessionStorage.removeItem(SESSION_KEY); setToken(""); })
      .finally(() => setBusy(false));
  }, []);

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

  function refresh(pendingOnly: boolean, before?: number | null) {
    return adminRequest<BatchPage>(token, "/batches?pending=" + pendingOnly + (before ? "&before=" + before : ""));
  }

  function filter(pendingOnly: boolean, nextCursors: (number | null)[] = [null]) {
    void load(async () => {
      const next = await refresh(pendingOnly, nextCursors.at(-1));
      window.sessionStorage.setItem(SESSION_KEY, token);
      setPage(next);
      setPending(pendingOnly);
      setCursors(nextCursors);
      setBatch(null);
      setCandidateNumber(null);
    });
  }

  function openBatch(id: number) {
    void load(async () => {
      const current = await adminRequest<Batch>(token, "/batches/" + id);
      setBatch(current);
      setCandidateNumber(current.candidates.find(item => item.review.status === "pending")?.number
        ?? current.candidates[0]?.number ?? null);
    });
  }

  function decide(candidate: Candidate, decision: Decision) {
    if (!batch) return;
    const route = "/batches/" + batch.batch_id;
    void load(async () => {
      await adminRequest(token, route + "/candidates/" + candidate.number + "/decision", decision);
      setNotice("已保存审核决定。");
      const [nextBatch, nextPage] = await Promise.all([
        adminRequest<Batch>(token, route), refresh(pending, cursors.at(-1)),
      ]);
      setBatch(nextBatch);
      setPage(nextPage);
      const waiting = nextBatch.candidates.filter(item => item.review.status === "pending");
      setCandidateNumber(waiting.find(item => item.number > candidate.number)?.number
        ?? waiting[0]?.number ?? candidate.number);
    });
  }

  const shownCandidate = batch?.candidates.find(item => item.number === candidateNumber);
  const waitingCount = batch?.candidates.filter(item => item.review.status === "pending").length ?? 0;
  const nextPending = page?.batches.find(item => item.remaining > 0 && item.current && item.id !== batch?.batch_id);
  const query = queueQuery.normalize("NFKC").trim().toLowerCase();
  const queue = page?.batches.filter(item => (item.title + " " + item.game + " " + item.source)
    .normalize("NFKC").toLowerCase().includes(query)) ?? [];

  return <>
    {error && <p className="review-message error" role="alert">{error}</p>}
    {notice && <p className="review-message" role="status">{notice}</p>}
    {!page ? <form className="review-login" onSubmit={event => { event.preventDefault(); filter(true); }}>
      <h2>登录审核后台</h2>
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
          window.sessionStorage.removeItem(SESSION_KEY);
          setPage(null); setBatch(null); setToken(""); setError(""); setNotice(""); setQueueQuery(""); setCursors([null]);
          setCandidateNumber(null);
          setCollection(null); setCollectionError(false); setView("review");
        }}>退出</button>
      </nav>
      {view === "collection" ? <CollectionMonitor status={collection} error={collectionError}
        refresh={() => void refreshCollection()} /> : <div className="review-layout" aria-busy={busy}>
      <aside className="review-queue" aria-label="审核批次">
        <h2>公告队列</h2>
        <div className="review-filters">
          <button type="button" className="secondary" aria-pressed={pending} disabled={busy} onClick={() => filter(true)}>待审核</button>
          <button type="button" className="secondary" aria-pressed={!pending} disabled={busy} onClick={() => filter(false)}>全部</button>
        </div>
        <label className="queue-search">本页筛选<input type="search" value={queueQuery}
          placeholder="按标题或游戏筛选" onChange={event => setQueueQuery(event.target.value)} /></label>
        {queue.length === 0 && <p className="review-empty">{query ? "本页没有匹配的公告。" :
          pending ? "没有待审核批次。" : "尚无候选批次。"}</p>}
        <ul>{queue.map(item => <li key={item.id}><button type="button" className="queue-item"
          aria-pressed={batch?.batch_id === item.id} disabled={busy}
          onClick={() => openBatch(item.id)}>
          <strong>{item.title}</strong>
          <span>{item.game}<span className={item.current && item.remaining ? "queue-pending" : ""}>
            {item.current ? item.remaining + " 待审" : "公告已更新"}
          </span></span>
        </button></li>)}</ul>
        {(cursors.length > 1 || page.next_before) && <div className="review-pages">
          <button type="button" className="secondary" disabled={busy || cursors.length < 2}
            onClick={() => filter(pending, cursors.slice(0, -1))}>上一页</button>
          <span>第 {cursors.length} 页</span>
          <button type="button" className="secondary" disabled={busy || !page.next_before}
            onClick={() => filter(pending, [...cursors, page.next_before])}>下一页</button>
        </div>}
      </aside>
      <section className="review-sheet" aria-label="批次详情">
        {!batch ? <div className="review-empty review-empty-sheet"><h2>选择公告</h2><p>从公告队列打开一条公告，查看候选日程和证据。</p></div> : <>
          <div className="review-sheet-heading">
            <div><p>{batch.game} · {waitingCount} 条待审</p><h2>{batch.title}</h2></div>
            <a href={batch.source_url} target="_blank" rel="noreferrer">打开官方公告 ↗</a>
          </div>
          {batch.candidates.length > 1 && <div className="candidate-nav" aria-label="切换候选日程">
            {batch.candidates.map(candidate => <button type="button" key={candidate.number} title={candidate.title}
              className={"secondary status-" + candidate.review.status}
              aria-pressed={candidate.number === candidateNumber} disabled={busy}
              onClick={() => setCandidateNumber(candidate.number)}>{candidate.number} · {states[candidate.review.status]}</button>)}
          </div>}
          {batch.candidates.length === 0 && <p className="review-empty">此公告没有候选日程。</p>}
          <div className="review-inspector">
            {shownCandidate && <CandidateReview key={batch.batch_id + "-" + shownCandidate.number}
              candidate={shownCandidate} published={batch.published_events} busy={busy}
              onDecision={decision => decide(shownCandidate, decision)} />}
            {(batch.body || batch.ocr_text) && <section className="review-original" aria-label="归档正文">
              <div className="review-original-head">
                <h3>{batch.content_kind === "official_media" ? "纯图片公告" : "归档正文"}</h3>
                {lineCopied ? <span className="review-copy-status" role="status">{lineCopied}</span> :
                  <span className="review-hint">点击任意行可复制引文</span>}
              </div>
              {batch.content_kind === "official_media" && mediaUrls(batch.body).length > 0 && (
                <div className="media-gallery">
                  {mediaUrls(batch.body).map((url, idx) => (
                    <a key={url} href={url} target="_blank" rel="noopener noreferrer" title="点击查看原图">
                      <img src={url} alt={batch.title + " 图片 " + (idx + 1)} loading="lazy" />
                    </a>
                  ))}
                </div>
              )}
              {batch.content_kind !== "official_media" && batch.body && (
                <div className="original-lines" tabIndex={0}>
                  {batch.body.split(/\r?\n/).filter(Boolean).map((line, index) => (
                    <button key={index} type="button" className="original-line" onClick={async () => {
                      try { await navigator.clipboard.writeText(line); setLineCopied("已复制该行"); }
                      catch { setLineCopied("复制失败，请手动选中"); }
                    }}>{line}</button>
                  ))}
                </div>
              )}
              {batch.ocr_text && <>
                <h4 className="ocr-heading">本地 OCR 识别文本</h4>
                <div className="original-lines" tabIndex={0}>
                  {batch.ocr_text.split(/\r?\n/).filter(Boolean).map((line, index) => (
                    <button key={index} type="button" className="original-line" onClick={async () => {
                      try { await navigator.clipboard.writeText(line); setLineCopied("已复制 OCR 行"); }
                      catch { setLineCopied("复制失败，请手动选中"); }
                    }}>{line}</button>
                  ))}
                </div>
              </>}
            </section>}
          </div>
          {!waitingCount && nextPending && <button type="button" className="secondary next-review"
            disabled={busy} onClick={() => openBatch(nextPending.id)}>下一批待审 →</button>}
        </>}
      </section>
      </div>}
    </>}
  </>;
}
