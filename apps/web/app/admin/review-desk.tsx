"use client";

import { useCallback, useEffect, useState } from "react";
import CollectionMonitor from "./collection-monitor";
import type { CollectionStatus } from "./collection-monitor";
import ForecastManager from "./forecast-manager";
import type { ForecastCandidate, ForecastList, NewManualPreview } from "./forecast-manager";

const kinds = { launch: "开服", version: "版本", livestream: "前瞻直播", activity: "活动" };
const states = {
  pending: "自动处理中", withheld: "暂不发布", approved: "已通过", rejected: "已排除", outdated: "公告已更新",
};
type Point = { day: string; clock: string | null; quote: string };
type Candidate = {
  number: number; title: string; title_quote: string; kind: keyof typeof kinds; start: Point | null; end: Point | null;
  automation_note?: string;
  review: {
    status: keyof typeof states; reviewer?: string; reason?: string; linked?: boolean;
    schedule?: { start: Point; end: Point | null } | null;
  };
};
type Batch = {
  batch_id: number; title: string; game: string; source_url: string; content_kind?: string;
  candidates: Candidate[]; body?: string; ocr_text?: string | null;
};
type BatchPage = {
  batches: {
    id: number; title: string; game: string; source: string; current: boolean; remaining: number; withheld: number;
  }[];
  next_before: number | null;
};

const SESSION_KEY = "tracker_admin_token";

async function adminRequest<T>(token: string, route: string, signal?: AbortSignal, init?: RequestInit): Promise<T> {
  const response = await fetch("/backend/admin" + route, {
    cache: "no-store", signal, ...init,
    headers: {
      Authorization: "Bearer " + token,
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : "请求失败，请重试。");
  }
  return response.json();
}

function CandidateResult({ candidate }: { candidate: Candidate }) {
  const { review } = candidate;
  const start = review.schedule?.start ?? candidate.start;
  const end = review.schedule ? review.schedule.end : candidate.end;
  const quotes = [candidate.title_quote, start?.quote, end?.quote].filter(Boolean);
  const label = (point: Point) => [point.day, point.clock].filter(Boolean).join(" ");
  return <article className={"candidate tone-" + review.status}>
    <div className="candidate-heading">
      <h3>{candidate.title}</h3>
      <span className={"review-status status-" + review.status}>{review.linked ? "已关联" : states[review.status]}</span>
    </div>
    <dl className="candidate-evidence">
      <div><dt>类别</dt><dd>{kinds[candidate.kind]}</dd></div>
      <div><dt>开始（北京时间）</dt><dd>{start ? label(start) : "未核实"}</dd></div>
      {end && <div><dt>结束（北京时间）</dt><dd>{label(end)}</dd></div>}
      {review.reviewer && <div><dt>处理记录</dt><dd>{review.reviewer}{review.reason ? " · " + review.reason : ""}</dd></div>}
    </dl>
    {(review.status === "pending" || review.status === "withheld") && candidate.automation_note &&
      <p className="review-attention">{candidate.automation_note}</p>}
    {quotes.length > 0 && <details className="quote-details">
      <summary>公告引文（{[...new Set(quotes)].length}）</summary>
      {[...new Set(quotes)].map(quote => <blockquote key={quote}>{quote}</blockquote>)}
    </details>}
  </article>;
}

function Archive({ batch }: { batch: Batch }) {
  const [copied, setCopied] = useState(false);
  const isMedia = batch.content_kind === "official_media";
  const images = isMedia ? (batch.body ?? "").split(/\r?\n/).map(line => line.trim()).filter(line =>
    /^https?:\/\/\S+\.(?:png|jpe?g|webp|gif)(?:\?\S*)?$/i.test(line),
  ) : [];
  if (!batch.body && !batch.ocr_text) return null;

  async function copyBody() {
    const content = [batch.body, batch.ocr_text].filter(Boolean).join("\n\n--- OCR ---\n");
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable.
    }
  }

  return <section className="review-original" aria-label="归档正文">
    <div className="original-head">
      <h3>{isMedia ? "归档图片" : "归档正文"}</h3>
      {!isMedia && <button type="button" className="mini-btn" onClick={() => void copyBody()}>
        {copied ? "已复制" : "复制原文"}
      </button>}
    </div>
    {isMedia && images.length > 0 && <div className="media-gallery">{images.map((url, index) =>
      <a key={url} href={url} target="_blank" rel="noreferrer">
        <img src={url} alt={batch.title + " 图片 " + (index + 1)} loading="lazy" />
      </a>,
    )}</div>}
    {!isMedia && batch.body && <div className="original-lines" tabIndex={0}>{batch.body}</div>}
    {batch.ocr_text && <>
      <h4>本地 OCR 识别文本</h4>
      <div className="original-lines" tabIndex={0}>{batch.ocr_text}</div>
    </>}
  </section>;
}

export default function ReviewDesk() {
  const [token, setToken] = useState("");
  const [showToken, setShowToken] = useState(false);
  const [page, setPage] = useState<BatchPage | null>(null);
  const [batch, setBatch] = useState<Batch | null>(null);
  const [withheld, setWithheld] = useState(false);
  const [gameFilter, setGameFilter] = useState("");
  const [query, setQuery] = useState("");
  const [cursors, setCursors] = useState<(number | null)[]>([null]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [view, setView] = useState<"review" | "collection" | "forecasts">("review");
  const [collection, setCollection] = useState<CollectionStatus | null>(null);
  const [collectionError, setCollectionError] = useState(false);
  const [forecasts, setForecasts] = useState<ForecastList | null>(null);
  const [forecastsError, setForecastsError] = useState(false);
  const authenticated = page !== null;

  const openBatch = useCallback(async (authToken: string, batchId: number) => {
    setBusy(true);
    setError("");
    try {
      setBatch(await adminRequest<Batch>(authToken, "/batches/" + batchId));
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "读取详情失败。");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    const saved = window.sessionStorage.getItem(SESSION_KEY);
    if (!saved) return;
    setToken(saved);
    setBusy(true);
    adminRequest<BatchPage>(saved, "/batches")
      .then(async data => {
        setPage(data);
        if (data.batches[0]) {
          try {
            setBatch(await adminRequest<Batch>(saved, "/batches/" + data.batches[0].id));
          } catch {
            // Keep list visible even if first detail fails.
          }
        }
      })
      .catch(() => { window.sessionStorage.removeItem(SESSION_KEY); setToken(""); })
      .finally(() => setBusy(false));
  }, []);

  const refreshCollection = useCallback(async (signal?: AbortSignal) => {
    try {
      const result = await adminRequest<CollectionStatus>(token, "/collection", signal);
      if (signal?.aborted) return;
      setCollection(result);
      setCollectionError(false);
    } catch {
      if (!signal?.aborted) setCollectionError(true);
    }
  }, [token]);

  const refreshForecasts = useCallback(async (signal?: AbortSignal) => {
    try {
      const result = await adminRequest<ForecastList>(token, "/forecasts", signal);
      if (signal?.aborted) return;
      setForecasts(result);
      setForecastsError(false);
    } catch {
      if (!signal?.aborted) setForecastsError(true);
    }
  }, [token]);

  useEffect(() => {
    if (!authenticated) return;
    const controller = new AbortController();
    void refreshCollection(controller.signal);
    void refreshForecasts(controller.signal);
    const interval = window.setInterval(() => {
      void refreshCollection(controller.signal);
      void refreshForecasts(controller.signal);
    }, 30000);
    return () => { controller.abort(); window.clearInterval(interval); };
  }, [authenticated, refreshCollection, refreshForecasts]);

  async function decideForecast(
    item: ForecastCandidate,
    status: "approved" | "ignored" | "reset",
    title?: string,
    aliases?: string[],
  ) {
    await adminRequest(token, "/forecasts/decision", undefined, {
      method: "POST",
      body: JSON.stringify({
        candidate_key: item.candidate_key,
        source_key: item.source_key,
        game: item.game,
        version: item.version,
        phase: item.phase,
        kind: item.kind,
        raw_slug: item.raw_slug,
        status,
        title,
        aliases,
      }),
    });
    await refreshForecasts();
  }

  async function createManualPreview(payload: NewManualPreview) {
    await adminRequest(token, "/previews", undefined, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    await Promise.all([refreshForecasts(), refreshCollection()]);
  }

  async function deleteManualPreview(id: number) {
    await adminRequest(token, "/previews/" + id, undefined, { method: "DELETE" });
    await Promise.all([refreshForecasts(), refreshCollection()]);
  }

  async function load(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await task(); }
    catch (issue) { setError(issue instanceof Error ? issue.message : "读取失败。"); }
    finally { setBusy(false); }
  }

  function browse(onlyWithheld: boolean, nextCursors: (number | null)[] = [null]) {
    void load(async () => {
      const params = new URLSearchParams({ withheld: String(onlyWithheld) });
      const cursor = nextCursors.at(-1);
      if (cursor) params.set("before", String(cursor));
      const next = await adminRequest<BatchPage>(token, "/batches?" + params);
      window.sessionStorage.setItem(SESSION_KEY, token);
      setPage(next);
      setWithheld(onlyWithheld);
      setCursors(nextCursors);
      setGameFilter("");
      if (next.batches[0]) {
        setBatch(await adminRequest<Batch>(token, "/batches/" + next.batches[0].id));
      } else {
        setBatch(null);
      }
    });
  }

  function refreshAll() {
    browse(withheld, cursors);
    void refreshCollection();
    void refreshForecasts();
  }

  const normalized = query.normalize("NFKC").trim().toLowerCase();
  const pageGames = [...new Set((page?.batches ?? []).map(item => item.game))].sort();
  const queue = (page?.batches ?? []).filter(item =>
    (!gameFilter || item.game === gameFilter)
    && (item.title + " " + item.game + " " + item.source).normalize("NFKC").toLowerCase().includes(normalized),
  );
  const currentIndex = batch ? queue.findIndex(item => item.id === batch.batch_id) : -1;

  useEffect(() => {
    if (!authenticated || view !== "review" || queue.length === 0) return;
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      if (event.key === "ArrowDown" || event.key === "j") {
        event.preventDefault();
        const nextIdx = currentIndex < 0 ? 0 : Math.min(queue.length - 1, currentIndex + 1);
        if (queue[nextIdx] && queue[nextIdx].id !== batch?.batch_id) {
          void openBatch(token, queue[nextIdx].id);
        }
      } else if (event.key === "ArrowUp" || event.key === "k") {
        event.preventDefault();
        const prevIdx = currentIndex <= 0 ? 0 : currentIndex - 1;
        if (queue[prevIdx] && queue[prevIdx].id !== batch?.batch_id) {
          void openBatch(token, queue[prevIdx].id);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [authenticated, view, queue, currentIndex, batch, token, openBatch]);

  const withheldInPage = (page?.batches ?? []).filter(item => item.withheld > 0).length;
  const succeededRuns = (collection?.runs ?? []).filter(run => run.status === "succeeded").length;

  return <>
    {!page ? <div className="admin-auth-stage">
      <form className="review-login-card" onSubmit={event => { event.preventDefault(); browse(false); }}>
        <div className="login-card-head">
          <span className="login-emblem" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="11" width="18" height="11" rx="2" />
              <path d="M7 11V7a5 5 0 0 1 10 0v4" />
            </svg>
          </span>
          <div>
            <h1>登录审核后台</h1>
            <p>管理公告自动审核、采集运行状态与社区预测候选。</p>
          </div>
        </div>
        {error && <p className="login-error" role="alert">{error}</p>}
        <label className="login-field">
          <span>访问密钥</span>
          <div className="login-input-wrap">
            <input
              required
              type={showToken ? "text" : "password"}
              autoComplete="current-password"
              placeholder="输入管理员访问密钥"
              value={token}
              onChange={event => setToken(event.target.value)}
            />
            <button
              type="button"
              className="login-toggle"
              aria-label={showToken ? "隐藏密钥" : "显示密钥"}
              onClick={() => setShowToken(value => !value)}
            >
              {showToken ? "隐藏" : "显示"}
            </button>
          </div>
        </label>
        <button className="login-submit" type="submit" disabled={busy || !token.trim()}>
          {busy ? "正在验证…" : "进入审核后台"}
        </button>
        <p className="login-footnote">密钥仅暂存于当前标签页会话中，关闭页面后自动清除。</p>
      </form>
    </div> : <div className="admin-workspace">
      {error && <p className="review-message error" role="alert">{error}</p>}

      <section className="admin-kpi-grid" aria-label="后台概览">
        <button type="button" className="kpi-card" onClick={() => { setView("review"); if (!withheld) browse(true); }}>
          <span className="kpi-label">本页暂不发布</span>
          <strong className={"kpi-value" + (withheldInPage ? " is-warn" : "")}>{withheldInPage}</strong>
          <span className="kpi-sub">本页共 {page.batches.length} 条公告</span>
        </button>
        <button type="button" className="kpi-card" onClick={() => setView("forecasts")}>
          <span className="kpi-label">预测待核名</span>
          <strong className={"kpi-value" + ((forecasts?.pending_count ?? 0) > 0 ? " is-warn" : " is-ok")}>
            {forecasts ? forecasts.pending_count : "—"}
          </strong>
          <span className="kpi-sub">共 {forecasts ? forecasts.items.length : "—"} 条社区候选</span>
        </button>
        <button type="button" className="kpi-card" onClick={() => setView("collection")}>
          <span className="kpi-label">采集未恢复告警</span>
          <strong className={"kpi-value" + ((collection?.alerts.length ?? 0) > 0 ? " is-danger" : " is-ok")}>
            {collection ? collection.alerts.length : "—"}
          </strong>
          <span className="kpi-sub">{collection?.alerts.length ? "点击查看异常详情" : "全部采集源运行正常"}</span>
        </button>
        <button type="button" className="kpi-card" onClick={() => setView("collection")}>
          <span className="kpi-label">最近采集成功</span>
          <strong className="kpi-value">{collection ? `${succeededRuns}/${collection.runs.length}` : "—"}</strong>
          <span className="kpi-sub">每 30 秒自动同步状态</span>
        </button>
      </section>

      <nav className="admin-views" aria-label="管理后台">
        <div className="admin-tabs">
          <button type="button" className="tab-btn" aria-pressed={view === "review"}
            onClick={() => setView("review")}>
            审核记录
          </button>
          <button type="button" className="tab-btn" aria-pressed={view === "forecasts"}
            onClick={() => setView("forecasts")}>
            预测候选
            {(forecasts?.pending_count ?? 0) > 0 && <span className="tab-badge warn">{forecasts?.pending_count}</span>}
          </button>
          <button type="button" className="tab-btn" aria-pressed={view === "collection"}
            onClick={() => setView("collection")}>
            采集运行
            {(collection?.alerts.length ?? 0) > 0 && <span className="tab-badge danger">{collection?.alerts.length}</span>}
          </button>
        </div>
        <div className="admin-bar-actions">
          <button type="button" className="secondary" disabled={busy} onClick={refreshAll}>刷新全部</button>
          <button type="button" className="secondary" disabled={busy} onClick={() => {
            window.sessionStorage.removeItem(SESSION_KEY);
            setPage(null); setBatch(null); setToken(""); setError(""); setQuery(""); setGameFilter("");
            setCursors([null]); setCollection(null); setCollectionError(false);
            setForecasts(null); setForecastsError(false); setView("review");
          }}>退出登录</button>
        </div>
      </nav>

      {view === "collection" ? <CollectionMonitor status={collection} error={collectionError}
        refresh={() => void refreshCollection()} /> :
        view === "forecasts" ? <ForecastManager data={forecasts} error={forecastsError} busy={busy}
          refresh={() => void refreshForecasts()} onDecide={decideForecast}
          onCreateManual={createManualPreview} onDeleteManual={deleteManualPreview} /> :
        <div className="review-layout" aria-busy={busy}>
          <aside className="review-queue" aria-label="审核批次">
            <div className="queue-head">
              <h2>公告队列</h2>
              <span className="queue-hint">↑↓ 快捷切换</span>
            </div>
            <div className="pill-group queue-filter-row">
              <button type="button" className="pill-btn" aria-pressed={!withheld} disabled={busy}
                onClick={() => browse(false)}>全部</button>
              <button type="button" className="pill-btn" aria-pressed={withheld} disabled={busy}
                onClick={() => browse(true)}>仅暂不发布</button>
            </div>
            <input
              type="search"
              className="queue-search-input"
              value={query}
              placeholder="筛选公告标题、游戏或来源…"
              onChange={event => setQuery(event.target.value)}
            />
            {pageGames.length > 1 && <div className="queue-games" aria-label="按游戏筛选">
              <button type="button" className="game-chip-btn" aria-pressed={!gameFilter}
                onClick={() => setGameFilter("")}>全部游戏</button>
              {pageGames.map(game => <button key={game} type="button" className="game-chip-btn"
                aria-pressed={gameFilter === game}
                onClick={() => setGameFilter(prev => prev === game ? "" : game)}>{game}</button>)}
            </div>}
            {queue.length === 0 && <p className="review-empty">{normalized || gameFilter ? "本页没有匹配的公告。" : "暂无公告记录。"}</p>}
            <ul className="queue-list">{queue.map(item => {
              const badgeTone = !item.current ? "muted" : item.remaining ? "pending" : item.withheld ? "warn" : "ok";
              const badgeText = !item.current ? "已更新" : item.remaining ? `${item.remaining} 处理中`
                : item.withheld ? `${item.withheld} 暂不发布` : "已处理";
              return <li key={item.id}><button type="button" className="queue-item"
                aria-pressed={batch?.batch_id === item.id} disabled={busy}
                onClick={() => void openBatch(token, item.id)}>
                <strong>{item.title}</strong>
                <span className="queue-meta">
                  <span>{item.game}</span>
                  <span className={"queue-badge tone-" + badgeTone}>{badgeText}</span>
                </span>
              </button></li>;
            })}</ul>
            {(cursors.length > 1 || page.next_before) && <div className="review-pages">
              <button type="button" className="secondary" disabled={busy || cursors.length < 2}
                onClick={() => browse(withheld, cursors.slice(0, -1))}>上一页</button>
              <span>第 {cursors.length} 页</span>
              <button type="button" className="secondary" disabled={busy || !page.next_before}
                onClick={() => browse(withheld, [...cursors, page.next_before])}>下一页</button>
            </div>}
          </aside>

          <section className="review-sheet" aria-label="审核详情">
            {!batch ? <div className="review-empty review-empty-sheet"><h2>选择一条公告</h2><p>在左侧队列选择公告查看自动审核结果、提取日程与原文证据。</p></div> : <>
              <div className="review-sheet-heading">
                <div className="sheet-title-block">
                  <span className="game-pill">{batch.game}</span>
                  <h2>{batch.title}</h2>
                </div>
                <div className="sheet-actions">
                  {queue.length > 1 && currentIndex >= 0 && <div className="sheet-stepper">
                    <button type="button" className="secondary mini-btn" disabled={busy || currentIndex <= 0}
                      onClick={() => void openBatch(token, queue[currentIndex - 1].id)}>上一条</button>
                    <span>{currentIndex + 1}/{queue.length}</span>
                    <button type="button" className="secondary mini-btn" disabled={busy || currentIndex >= queue.length - 1}
                      onClick={() => void openBatch(token, queue[currentIndex + 1].id)}>下一条</button>
                  </div>}
                  <a className="sheet-source-link" href={batch.source_url} target="_blank" rel="noreferrer">打开官方公告 ↗</a>
                </div>
              </div>
              <div className="review-inspector">
                <div>{batch.candidates.map(candidate => <CandidateResult key={candidate.number} candidate={candidate} />)}
                  {!batch.candidates.length && <p className="review-empty">此公告没有提取出候选日程。</p>}
                </div>
                <Archive batch={batch} />
              </div>
            </>}
          </section>
        </div>}
    </div>}
  </>;
}
