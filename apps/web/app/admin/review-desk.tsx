"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  Lock,
  LogOut,
  RefreshCw,
  Search,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Separator } from "@/components/ui/separator";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import CollectionMonitor from "./collection-monitor";
import type { CollectionStatus } from "./collection-monitor";
import ForecastManager from "./forecast-manager";
import type { ForecastCandidate, ForecastList, NewManualPreview } from "./forecast-manager";
import { prepareManualPreviewPayload } from "./manual-preview";
import { CandidateDecisionForm, CoverageTable, VersionAudit } from "./collection-actions";
import type { AuditRow, Coverage } from "./collection-actions";
import { STATUS_BORDER_STYLES, StatusPill } from "../ui-primitives";
import type { StatusTone } from "../ui-primitives";
import { labels } from "../calendar-filters";
import type { Kind } from "../calendar-filters";

const kinds: Record<Kind, string> = {
  ...labels,
  version: "版本",
  activity: "活动",
};

const states = {
  pending: "自动处理中",
  withheld: "暂不发布",
  approved: "已通过",
  rejected: "已排除",
  outdated: "公告已更新",
  carried: "沿用上次审核",
};

const candidateStateTones: Record<keyof typeof states, StatusTone> = {
  pending: "info",
  withheld: "warn",
  approved: "ok",
  rejected: "danger",
  outdated: "muted",
  carried: "info",
};

type Point = { day: string; clock: string | null; quote: string };

const reviewReasons: Record<string, string> = {
  previous_rejection: "曾被驳回", ambiguous_update: "更新对象不明确", update_conflict: "更新规则冲突",
  duplicate: "疑似重复", schedule_conflict: "时间冲突", stale: "候选已变化", validation: "证据校验失败",
  missing_start: "缺少开始时间", ocr_conflict: "图片与已发布日程冲突", version_conflict: "版本时间冲突",
  source_conflict: "跨来源冲突", title: "标题不合规",
};
type EventSnapshot = { title: string; kind: string; starts_on: string; starts_at?: string; ends_on?: string; ends_at?: string };
function describeEvent(item: EventSnapshot) {
  return [item.title, item.starts_on, item.starts_at, item.ends_on && "至", item.ends_on, item.ends_at].filter(Boolean).join(" ");
}

type Candidate = {
  fingerprint: string;
  number: number;
  title: string;
  title_quote: string;
  kind: keyof typeof kinds;
  start: Point | null;
  end: Point | null;
  automation_note?: string;
  possible_duplicates?: { id: number; title: string; starts_on: string }[];
  review: {
    status: keyof typeof states;
    reviewer?: string;
    reason?: string;
    linked?: boolean;
    audit?: {
      action?: "created" | "updated" | "linked" | "unchanged";
      reason_code?: string;
      before?: EventSnapshot;
      after?: EventSnapshot;
    };
    original_batch_id?: number;
    original_number?: number;
    original_status?: keyof typeof states;
    schedule?: { start: Point; end: Point | null } | null;
  };
};

type Batch = {
  batch_id: number;
  title: string;
  game: string;
  source_url: string;
  content_kind?: string;
  current: boolean;
  candidates: Candidate[];
  body?: string;
  ocr_text?: string | null;
  ocr_status?: string | null;
};

type BatchPage = {
  batches: {
    id: number;
    title: string;
    game: string;
    source: string;
    current: boolean;
    remaining: number;
    withheld: number;
  }[];
  next_before: number | null;
};

const SESSION_KEY = "tracker_admin_token";

type Snapshot = {id:number; game:string; title:string; text:string};

function PublicationCard({ token }: { token: string }) {
  const [source, setSource] = useState<Snapshot>();
  const [url, setUrl] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setStatus("");
    try { await action(); }
    catch (e) { setStatus(e instanceof Error ? e.message : "操作失败"); }
    finally { setBusy(false); }
  }
  const field = "block w-full rounded-md border bg-background p-2 mt-1";
  return <details className="rounded-xl border bg-card p-4 text-sm">
    <summary className="cursor-pointer font-semibold">人工发布日程</summary>
    <fieldset disabled={busy} className="mt-4 space-y-3">
      <label>已采集公告链接<input className={field} value={url} onChange={e=>{
        setUrl(e.target.value); setSource(undefined); setStatus("");
      }}/></label>
      <button type="button" className="rounded border px-3 py-2" onClick={()=>run(async()=>{
        setSource(await adminRequest<Snapshot>(token,"/publication-source?url="+encodeURIComponent(url.trim())));
      })}>读取来源</button>
      {source && <form className="grid gap-3 md:grid-cols-2" onSubmit={e=>{
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        const val = (k:string)=>String(data.get(k)||"").trim();
        const point = (k:string)=>val(k) ? {day:val(k), clock:val(k+"Time")||null,
          quote:val(k+"Quote"), year_inferred:!/[0-9]{4}/.test(val(k+"Quote"))} : null;
        if (!!val("end") !== !!val("endQuote") || (!val("end") && val("endTime"))) {
          setStatus("结束日期和引文需一起填写"); return;
        }
        if (!confirm("确认发布 "+source.game+" · "+val("title")+"（"+val("start")+"）？")) return;
        run(async()=>{
          const result = await adminRequest<{event_id:number}>(token,"/publications",undefined,{
            method:"POST",body:JSON.stringify({revision_id:source.id,kind:val("kind"),title:val("title"),
              title_quote:val("quote"),start:point("start"),end:point("end"),reason:val("reason"),
              distinct:data.has("distinct"),link_event_id:Number(val("link"))||null})
          });
          setStatus("已发布或关联日程 #"+result.event_id);
          setSource(undefined);
        });
      }}>
        <div className="md:col-span-2"><strong>{source.game} · {source.title}</strong>
          <pre className="max-h-52 overflow-auto whitespace-pre-wrap break-all bg-muted p-3">{source.text}</pre>
        </div>
        <label>类型<select name="kind" className={field}><option value="activity">活动 / 卡池</option>
          <option value="version">版本</option><option value="launch">开服</option><option value="livestream">直播</option></select></label>
        <label>日程标题<input required className={field} name="title" placeholder="「池名」限时剧目 · 角色名"/></label>
        <label className="md:col-span-2">标题依据（公告或 OCR 原文）<textarea required name="quote" className={field}/></label>
        {["start","end"].map((k,i)=><div key={k} className="space-y-2">
          <label>{i?"结束日期（可选）":"开始日期"}<input name={k} required={!i} type="date" className={field}/></label>
          <label>北京时间（可选）<input name={k+"Time"} type="time" className={field}/></label>
          <label>含日期和时刻的原文<textarea name={k+"Quote"} required={!i} className={field}/></label>
        </div>)}
        <label>审核说明<input name="reason" required className={field}/></label>
        <label>关联已有日程编号（可选）<input type="number" min="1" name="link" className={field}/></label>
        <label><input type="checkbox" name="distinct"/> 已核实与同日日程相互独立</label>
        <button className="rounded bg-primary p-2 text-primary-foreground">确认并发布</button>
      </form>}
    </fieldset>
    <p role="status">{busy?"处理中…":status}</p>
  </details>;
}

async function adminRequest<T>(token: string, route: string, signal?: AbortSignal, init?: RequestInit): Promise<T> {
  const response = await fetch("/backend/admin" + route, {
    cache: "no-store",
    signal,
    ...init,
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

function CandidateResult({ candidate, openOriginal }: { candidate: Candidate; openOriginal: (id: number) => void }) {
  const { review } = candidate;
  const start = review.schedule?.start ?? candidate.start;
  const end = review.schedule ? review.schedule.end : candidate.end;
  const quotes = [candidate.title_quote, start?.quote, end?.quote].filter(Boolean);
  const uniqueQuotes = [...new Set(quotes)];
  const label = (point: Point) => [point.day, point.clock].filter(Boolean).join(" ");

  return (
    <Card className={cn("gap-3 border-l-4 py-4 shadow-none", STATUS_BORDER_STYLES[candidateStateTones[review.status]])}>
      <CardContent className="space-y-3 px-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h3 className="text-sm font-bold text-foreground sm:text-base">{candidate.title}</h3>
          <StatusPill tone={candidateStateTones[review.status]}>
            {review.linked ? "已关联" : states[review.status]}
          </StatusPill>
        </div>

        <dl className="grid gap-x-4 gap-y-2 rounded-lg bg-muted/45 px-3 py-2.5 text-xs sm:grid-cols-2">
          <div>
            <dt className="text-[11px] font-medium text-muted-foreground">类别</dt>
            <dd className="mt-0.5 font-medium text-foreground">{kinds[candidate.kind] ?? candidate.kind}</dd>
          </div>
          <div>
            <dt className="text-[11px] font-medium text-muted-foreground">开始（北京时间）</dt>
            <dd className="mt-0.5 font-medium text-foreground tabular-nums">
              {start ? label(start) : "未核实"}
            </dd>
          </div>
          {end && (
            <div>
              <dt className="text-[11px] font-medium text-muted-foreground">结束（北京时间）</dt>
              <dd className="mt-0.5 font-medium text-foreground tabular-nums">{label(end)}</dd>
            </div>
          )}
          {review.reviewer && (
            <div>
              <dt className="text-[11px] font-medium text-muted-foreground">处理记录</dt>
              <dd className="mt-0.5 font-medium text-foreground">
                {review.reviewer}
                {review.reason ? " · " + review.reason : ""}
              </dd>
            </div>
          )}
        </dl>
        {review.audit?.reason_code && <p className="text-sm">{reviewReasons[review.audit.reason_code] ?? review.audit.reason_code}</p>}
        {review.audit?.action && (
          <div className="space-y-1 text-sm">
            <strong>{{created: "新增日程", updated: "更新日程", linked: "关联来源", unchanged: "日程未变化"}[review.audit.action]}</strong>
            {review.audit.action === "updated" && review.audit.before && review.audit.after && (
              <>
                <p>修订前　{describeEvent(review.audit.before)}</p>
                <p>修订后　{describeEvent(review.audit.after)}</p>
              </>
            )}
          </div>
        )}
        {review.original_batch_id && (
          <Button type="button" variant="link" size="sm" onClick={() => openOriginal(review.original_batch_id!)}>
            查看原审核 · {review.original_status ? states[review.original_status] : "已处理"} · 候选 {review.original_number}
          </Button>
        )}

        {(review.status === "pending" || review.status === "withheld") && candidate.automation_note && (
          <p className="rounded-lg border border-[#ead6b2] bg-[var(--status-warn-bg)] px-3 py-2 text-xs font-medium text-[var(--status-warn-fg)]">
            {candidate.automation_note}
          </p>
        )}

        {uniqueQuotes.length > 0 && (
          <details className="rounded-lg border border-border/80 bg-background/70 px-3 py-2 text-xs">
            <summary className="cursor-pointer font-semibold text-muted-foreground select-none">
              公告引文（{uniqueQuotes.length}）
            </summary>
            <div className="mt-2 space-y-1.5 border-t border-border/60 pt-2">
              {uniqueQuotes.map((quote) => (
                <blockquote
                  key={quote}
                  className="border-l-2 border-[#b7ccb9] pl-2.5 leading-relaxed text-muted-foreground"
                >
                  {quote}
                </blockquote>
              ))}
            </div>
          </details>
        )}
      </CardContent>
    </Card>
  );
}

function Archive({ batch }: { batch: Batch }) {
  const [copied, setCopied] = useState(false);
  const isMedia = batch.content_kind === "official_media";
  const images = isMedia
    ? (batch.body ?? "")
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter((line) => /^https?:\/\/\S+\.(?:png|jpe?g|webp|gif)(?:\?\S*)?$/i.test(line))
    : [];

  if (!batch.body && !batch.ocr_text) return null;

  async function copyBody() {
    const content = [batch.body, batch.ocr_text].filter(Boolean).join("\n\n--- OCR ---\n");
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      toast.success("已复制归档原文");
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      toast.error("无法访问剪贴板，请手动复制");
    }
  }

  return (
    <section className="space-y-3 rounded-xl border border-border bg-muted/30 p-4" aria-label="归档正文">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-foreground">{isMedia ? "归档图片" : "归档正文"}</h3>
        {!isMedia && (
          <Button type="button" variant="outline" size="xs" onClick={() => void copyBody()}>
            {copied ? <Check className="size-3 text-[var(--status-ok-fg)]" /> : <Copy className="size-3" />}
            {copied ? "已复制" : "复制原文"}
          </Button>
        )}
      </div>

      {isMedia && images.length > 0 && (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
          {images.map((url, index) => (
            <a
              key={url}
              href={url}
              target="_blank"
              rel="noreferrer"
              className="group overflow-hidden rounded-lg border border-border bg-card transition hover:border-primary/50"
            >
              <img
                src={url}
                alt={batch.title + " 图片 " + (index + 1)}
                loading="lazy"
                className="aspect-[4/3] w-full object-cover transition group-hover:scale-[1.02]"
              />
            </a>
          ))}
        </div>
      )}

      {!isMedia && batch.body && (
        <div
          className="max-h-96 overflow-y-auto rounded-lg border border-border bg-card p-3.5 text-xs leading-relaxed whitespace-pre-wrap text-foreground/90"
          tabIndex={0}
        >
          {batch.body}
        </div>
      )}

      {batch.content_kind === "official_media" && (
        <p className="text-xs text-muted-foreground" role="status">
          图片 OCR · {({
            queued: "分批处理中", retry: "等待重试", failed: "识别失败",
            partial: "部分识别", done: "已完成", empty: "未识别到文字",
          } as Record<string, string>)[batch.ocr_status ?? ""] ?? "待识别"}
        </p>
      )}
      {batch.ocr_text && (
        <div className="space-y-1.5">
          <h4 className="text-xs font-semibold text-muted-foreground">本地 OCR 识别文本</h4>
          <div
            className="max-h-72 overflow-y-auto rounded-lg border border-border bg-card p-3.5 text-xs leading-relaxed whitespace-pre-wrap text-foreground/90"
            tabIndex={0}
          >
            {batch.ocr_text}
          </div>
        </div>
      )}
    </section>
  );
}

export default function ReviewDesk() {
  const [token, setToken] = useState("");
  const [showToken, setShowToken] = useState(false);
  const [page, setPage] = useState<BatchPage | null>(null);
  const [reasonFilter, setReasonFilter] = useState("");
  const [batch, setBatch] = useState<Batch | null>(null);
  useEffect(() => setReasonFilter(""), [batch]);
  const [withheld, setWithheld] = useState(false);
  const [gameFilter, setGameFilter] = useState("");
  const [query, setQuery] = useState("");
  const [cursors, setCursors] = useState<(number | null)[]>([null]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [view, setView] = useState<"review" | "collection" | "forecasts">("review");
  const [collection, setCollection] = useState<CollectionStatus | null>(null);
  const [collectionError, setCollectionError] = useState(false);
  const [collectionSyncedAt, setCollectionSyncedAt] = useState<Date | null>(null);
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
      .then(async (data) => {
        setPage(data);
        if (data.batches[0]) {
          try {
            setBatch(await adminRequest<Batch>(saved, "/batches/" + data.batches[0].id));
          } catch {
            // Keep list visible even if first detail fails.
          }
        }
      })
      .catch(() => {
        window.sessionStorage.removeItem(SESSION_KEY);
        setToken("");
      })
      .finally(() => setBusy(false));
  }, []);

  const refreshCollection = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const result = await adminRequest<CollectionStatus>(token, "/collection", signal);
        if (signal?.aborted) return;
        setCollection(result);
        setCollectionSyncedAt(new Date());
        setCollectionError(false);
      } catch {
        if (!signal?.aborted) setCollectionError(true);
      }
    },
    [token],
  );

  const refreshForecasts = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const result = await adminRequest<ForecastList>(token, "/forecasts", signal);
        if (signal?.aborted) return;
        setForecasts(result);
        setForecastsError(false);
      } catch {
        if (!signal?.aborted) setForecastsError(true);
      }
    },
    [token],
  );

  useEffect(() => {
    if (!authenticated) return;
    const controller = new AbortController();
    void refreshCollection(controller.signal);
    void refreshForecasts(controller.signal);
    const interval = window.setInterval(() => {
      void refreshCollection(controller.signal);
      void refreshForecasts(controller.signal);
    }, 30000);
    return () => {
      controller.abort();
      window.clearInterval(interval);
    };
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
    const prepared = prepareManualPreviewPayload(payload);
    if (!prepared.ok) {
      throw new Error(prepared.error);
    }
    await adminRequest(token, "/previews", undefined, {
      method: "POST",
      body: JSON.stringify(prepared.payload),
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
    try {
      await task();
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "读取失败。");
    } finally {
      setBusy(false);
    }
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
  const pageGames = [...new Set((page?.batches ?? []).map((item) => item.game))].sort();
  const queue = (page?.batches ?? []).filter(
    (item) =>
      (!gameFilter || item.game === gameFilter) &&
      (item.title + " " + item.game + " " + item.source).normalize("NFKC").toLowerCase().includes(normalized),
  );
  const currentIndex = batch ? queue.findIndex((item) => item.id === batch.batch_id) : -1;

  useEffect(() => {
    if (!authenticated || view !== "review" || queue.length === 0) return;
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)) return;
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

  const withheldInPage = (page?.batches ?? []).filter((item) => item.withheld > 0).length;
  const successCount = collection?.recent_successes?.length;

  if (!page) {
    return (
      <div className="flex min-h-[calc(100vh-140px)] items-center justify-center py-8">
        <Card className="w-full max-w-md shadow-sm">
          <CardHeader className="flex flex-row items-start gap-3.5 pb-2">
            <span
              className="flex size-10 shrink-0 items-center justify-center rounded-xl border border-[#cde0cd] bg-secondary text-primary"
              aria-hidden="true"
            >
              <Lock className="size-5" />
            </span>
            <div className="space-y-1">
              <CardTitle className="text-xl font-bold">登录后台</CardTitle>
              <CardDescription>管理公告自动审核、采集运行状态与社区预测候选。</CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <form
              className="space-y-4"
              onSubmit={(event) => {
                event.preventDefault();
                browse(false);
              }}
            >
              {error && (
                <p
                  className="rounded-lg border border-[#ecc7bf] bg-[var(--status-danger-bg)] px-3 py-2 text-xs font-medium text-[var(--status-danger-fg)]"
                  role="alert"
                >
                  {error}
                </p>
              )}
              <label className="block space-y-1.5">
                <span className="text-xs font-semibold text-foreground">访问密钥</span>
                <div className="relative">
                  <Input
                    required
                    type={showToken ? "text" : "password"}
                    autoComplete="current-password"
                    placeholder="输入管理员访问密钥"
                    value={token}
                    onChange={(event) => setToken(event.target.value)}
                    className="bg-background pr-14"
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    aria-label={showToken ? "隐藏密钥" : "显示密钥"}
                    onClick={() => setShowToken((value) => !value)}
                    className="absolute top-1/2 right-1.5 -translate-y-1/2 text-xs text-muted-foreground hover:text-foreground"
                  >
                    {showToken ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                    {showToken ? "隐藏" : "显示"}
                  </Button>
                </div>
              </label>
              <Button className="w-full" type="submit" disabled={busy || !token.trim()}>
                {busy ? "正在验证…" : "进入后台"}
              </Button>
              <p className="text-center text-xs text-muted-foreground">
                密钥仅暂存于当前标签页会话中，关闭页面后自动清除。
              </p>
            </form>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {error && (
        <p
          className="rounded-lg border border-[#ecc7bf] bg-[var(--status-danger-bg)] px-3.5 py-2.5 text-sm font-medium text-[var(--status-danger-fg)]"
          role="alert"
        >
          {error}
        </p>
      )}

      <PublicationCard token={token} />
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label="后台概览">
        <button
          type="button"
          onClick={() => {
            setView("review");
            if (!withheld) browse(true);
          }}
          className="flex flex-col gap-1 rounded-xl border border-border bg-card p-4 text-left shadow-xs transition hover:border-primary/40 hover:shadow-sm"
        >
          <span className="text-xs font-medium text-muted-foreground">本页暂不发布</span>
          <strong
            className={cn(
              "text-2xl font-extrabold tracking-tight tabular-nums",
              withheldInPage ? "text-[var(--status-warn-fg)]" : "text-foreground",
            )}
          >
            {withheldInPage}
          </strong>
          <span className="text-xs text-muted-foreground">本页共 {page.batches.length} 条公告</span>
        </button>

        <button
          type="button"
          onClick={() => setView("forecasts")}
          className="flex flex-col gap-1 rounded-xl border border-border bg-card p-4 text-left shadow-xs transition hover:border-primary/40 hover:shadow-sm"
        >
          <span className="text-xs font-medium text-muted-foreground">预测待核名</span>
          <strong
            className={cn(
              "text-2xl font-extrabold tracking-tight tabular-nums",
              (forecasts?.pending_count ?? 0) > 0
                ? "text-[var(--status-warn-fg)]"
                : "text-[var(--status-ok-fg)]",
            )}
          >
            {forecasts ? forecasts.pending_count : "—"}
          </strong>
          <span className="text-xs text-muted-foreground">
            共 {forecasts ? forecasts.items.length : "—"} 条社区候选
          </span>
        </button>

        <button
          type="button"
          onClick={() => setView("collection")}
          className="flex flex-col gap-1 rounded-xl border border-border bg-card p-4 text-left shadow-xs transition hover:border-primary/40 hover:shadow-sm"
        >
          <span className="text-xs font-medium text-muted-foreground">采集未恢复告警</span>
          <strong
            className={cn(
              "text-2xl font-extrabold tracking-tight tabular-nums",
              (collection?.alerts.length ?? 0) > 0
                ? "text-[var(--status-danger-fg)]"
                : "text-[var(--status-ok-fg)]",
            )}
          >
            {collection ? collection.alerts.length : "—"}
          </strong>
          <span className="text-xs text-muted-foreground">
            {collection?.alerts.length ? "点击查看异常详情" : "启用的采集源暂无未恢复告警"}
          </span>
        </button>

        <button
          type="button"
          onClick={() => setView("collection")}
          className="flex flex-col gap-1 rounded-xl border border-border bg-card p-4 text-left shadow-xs transition hover:border-primary/40 hover:shadow-sm"
        >
          <span className="text-xs font-medium text-muted-foreground">最近采集成功</span>
          <strong className="text-2xl font-extrabold tracking-tight text-foreground tabular-nums">
            {successCount === undefined ? "—" : `${successCount} 个来源`}
          </strong>
          <span className="text-xs text-muted-foreground">
            {collectionError
              ? "同步失败，显示上次数据"
              : collectionSyncedAt
                ? `已同步 ${collectionSyncedAt.toLocaleTimeString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false })}（北京时间）`
                : "每 30 秒自动同步状态"}
          </span>
        </button>
      </section>

      <Tabs
        value={view}
        onValueChange={(next) => setView(next as "review" | "collection" | "forecasts")}
        className="gap-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <TabsList className="h-10 rounded-xl border border-border bg-card p-1 shadow-xs" aria-label="管理后台">
            <TabsTrigger
              value="review"
              className="rounded-lg px-3.5 text-xs font-semibold data-[state=active]:bg-primary data-[state=active]:text-primary-foreground sm:text-sm"
            >
              审核记录
            </TabsTrigger>
            <TabsTrigger
              value="forecasts"
              className="rounded-lg px-3.5 text-xs font-semibold data-[state=active]:bg-primary data-[state=active]:text-primary-foreground sm:text-sm"
            >
              预测候选
              {(forecasts?.pending_count ?? 0) > 0 && (
                <span className="ml-1 rounded-full bg-[var(--status-warn-bg)] px-1.5 py-0 text-[11px] font-bold text-[var(--status-warn-fg)] tabular-nums">
                  {forecasts?.pending_count}
                </span>
              )}
            </TabsTrigger>
            <TabsTrigger
              value="collection"
              className="rounded-lg px-3.5 text-xs font-semibold data-[state=active]:bg-primary data-[state=active]:text-primary-foreground sm:text-sm"
            >
              采集运行
              {(collection?.alerts.length ?? 0) > 0 && (
                <span className="ml-1 rounded-full bg-[var(--status-danger-bg)] px-1.5 py-0 text-[11px] font-bold text-[var(--status-danger-fg)] tabular-nums">
                  {collection?.alerts.length}
                </span>
              )}
            </TabsTrigger>
          </TabsList>

          <div className="flex items-center gap-2">
            <Button type="button" variant="outline" size="sm" disabled={busy} onClick={refreshAll}>
              <RefreshCw className="size-3.5" />
              刷新全部
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => {
                window.sessionStorage.removeItem(SESSION_KEY);
                setPage(null);
                setBatch(null);
                setToken("");
                setError("");
                setQuery("");
                setGameFilter("");
                setCursors([null]);
                setCollection(null);
                setCollectionError(false);
                setForecasts(null);
                setForecastsError(false);
                setView("review");
              }}
            >
              <LogOut className="size-3.5" />
              退出登录
            </Button>
          </div>
        </div>

        <TabsContent value="collection">
          <CoverageTable load={() => adminRequest<Coverage>(token, "/coverage")} />
          <VersionAudit load={() => adminRequest<AuditRow[]>(token, "/version-audit")}
            openBatch={(id) => { setView("review"); void openBatch(token, id); }} />
          <CollectionMonitor
            status={collection}
            error={collectionError}
            refresh={() => void refreshCollection()}
            fetchHistory={(before) => adminRequest<CollectionStatus>(token, `/collection?before=${before}`)}
            withdrawReservation={async (id, observedAt) => {
              await adminRequest(token, `/reservations/${id}/withdraw`, undefined, {
                method: "POST", body: JSON.stringify({ observed_at: observedAt }),
              });
            }}
            publishLead={async (id, payload) => {
              const result = await adminRequest<{ event_id: number }>(token, `/launch-leads/${id}/publish`, undefined, {
                method: "POST", body: JSON.stringify(payload),
              });
              void refreshCollection();
              return result.event_id;
            }}
          />
        </TabsContent>

        <TabsContent value="forecasts">
          <ForecastManager
            data={forecasts}
            error={forecastsError}
            busy={busy}
            refresh={() => void refreshForecasts()}
            onDecide={decideForecast}
            onCreateManual={createManualPreview}
            onDeleteManual={deleteManualPreview}
          />
        </TabsContent>

        <TabsContent value="review">
          <div
            className="grid items-start gap-4 lg:grid-cols-[340px_minmax(0,1fr)] xl:grid-cols-[370px_minmax(0,1fr)]"
            aria-busy={busy}
          >
            <Card className="gap-3 py-4 shadow-xs lg:sticky lg:top-[74px]" aria-label="审核批次">
              <CardHeader className="flex flex-row items-center justify-between px-4 pb-0">
                <CardTitle className="text-base font-bold">公告队列</CardTitle>
                <span className="text-[11px] font-medium text-muted-foreground">↑↓ 快捷切换</span>
              </CardHeader>

              <CardContent className="space-y-3 px-4">
                <div className="inline-flex w-full rounded-lg border border-border bg-muted/60 p-0.5">
                  <button
                    type="button"
                    aria-pressed={!withheld}
                    disabled={busy}
                    onClick={() => browse(false)}
                    className={cn(
                      "flex-1 rounded-md px-3 py-1.5 text-xs font-semibold transition",
                      !withheld
                        ? "bg-card text-primary shadow-xs"
                        : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    全部
                  </button>
                  <button
                    type="button"
                    aria-pressed={withheld}
                    disabled={busy}
                    onClick={() => browse(true)}
                    className={cn(
                      "flex-1 rounded-md px-3 py-1.5 text-xs font-semibold transition",
                      withheld
                        ? "bg-card text-primary shadow-xs"
                        : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    仅暂不发布
                  </button>
                </div>

                <div className="relative">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    type="search"
                    value={query}
                    placeholder="筛选公告标题、游戏或来源…"
                    onChange={(event) => setQuery(event.target.value)}
                    className="h-8 bg-background pl-8 text-xs sm:text-sm"
                  />
                </div>

                {pageGames.length > 1 && (
                  <div className="flex flex-wrap gap-1.5" aria-label="按游戏筛选">
                    <button
                      type="button"
                      aria-pressed={!gameFilter}
                      onClick={() => setGameFilter("")}
                      className={cn(
                        "rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition",
                        !gameFilter
                          ? "border-primary bg-primary text-primary-foreground"
                          : "border-border bg-background text-muted-foreground hover:bg-secondary/60 hover:text-foreground",
                      )}
                    >
                      全部游戏
                    </button>
                    {pageGames.map((game) => {
                      const active = gameFilter === game;
                      return (
                        <button
                          key={game}
                          type="button"
                          aria-pressed={active}
                          onClick={() => setGameFilter((prev) => (prev === game ? "" : game))}
                          className={cn(
                            "rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition",
                            active
                              ? "border-primary bg-primary text-primary-foreground"
                              : "border-border bg-background text-muted-foreground hover:bg-secondary/60 hover:text-foreground",
                          )}
                        >
                          {game}
                        </button>
                      );
                    })}
                  </div>
                )}

                {queue.length === 0 ? (
                  <p className="rounded-lg border border-dashed border-border py-8 text-center text-xs text-muted-foreground">
                    {normalized || gameFilter ? "本页没有匹配的公告。" : "暂无公告记录。"}
                  </p>
                ) : (
                  <ul className="max-h-[420px] space-y-1.5 overflow-y-auto pr-1 lg:max-h-[calc(100vh-310px)]">
                    {queue.map((item) => {
                      const badgeTone: StatusTone = !item.current
                        ? "muted"
                        : item.remaining
                          ? "info"
                          : item.withheld
                            ? "warn"
                            : "ok";
                      const badgeText = !item.current
                        ? "已更新"
                        : item.remaining
                          ? `${item.remaining} 处理中`
                          : item.withheld
                            ? `${item.withheld} 暂不发布`
                            : "已处理";
                      const selected = batch?.batch_id === item.id;

                      return (
                        <li key={item.id}>
                          <button
                            type="button"
                            aria-pressed={selected}
                            disabled={busy}
                            onClick={() => void openBatch(token, item.id)}
                            className={cn(
                              "flex w-full flex-col gap-1.5 rounded-lg border px-3 py-2.5 text-left transition",
                              selected
                                ? "border-primary/50 bg-secondary/75 shadow-xs"
                                : "border-border/80 bg-background/70 hover:border-primary/30 hover:bg-secondary/40",
                            )}
                          >
                            <strong className="line-clamp-2 text-xs leading-snug font-semibold text-foreground sm:text-[13px]">
                              {item.title}
                            </strong>
                            <span className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                              <span>{item.game}</span>
                              <StatusPill tone={badgeTone} className="px-1.5 py-0 text-[10px]">
                                {badgeText}
                              </StatusPill>
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}

                {(cursors.length > 1 || page.next_before) && (
                  <div className="flex items-center justify-between border-t border-border pt-3 text-xs">
                    <Button
                      type="button"
                      variant="outline"
                      size="xs"
                      disabled={busy || cursors.length < 2}
                      onClick={() => browse(withheld, cursors.slice(0, -1))}
                    >
                      上一页
                    </Button>
                    <span className="font-medium text-muted-foreground tabular-nums">第 {cursors.length} 页</span>
                    <Button
                      type="button"
                      variant="outline"
                      size="xs"
                      disabled={busy || !page.next_before}
                      onClick={() => browse(withheld, [...cursors, page.next_before])}
                    >
                      下一页
                    </Button>
                  </div>
                )}
              </CardContent>
            </Card>

            <Card className="min-w-0 gap-4 py-5 shadow-xs" aria-label="审核详情">
              {!batch ? (
                <CardContent className="flex min-h-[320px] flex-col items-center justify-center gap-2 px-6 text-center">
                  <h2 className="text-base font-bold text-foreground">选择一条公告</h2>
                  <p className="max-w-sm text-sm text-muted-foreground">
                    在左侧队列选择公告查看自动审核结果、提取日程与原文证据。
                  </p>
                </CardContent>
              ) : (
                <CardContent className="space-y-4 px-5">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="space-y-1.5">
                      <Badge variant="secondary" className="bg-secondary text-primary">
                        {batch.game}
                      </Badge>
                      <h2 className="text-lg leading-snug font-bold text-foreground sm:text-xl">{batch.title}</h2>
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-2">
                      {queue.length > 1 && currentIndex >= 0 && (
                        <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-background p-0.5">
                          <Button
                            type="button"
                            variant="ghost"
                            size="xs"
                            disabled={busy || currentIndex <= 0}
                            onClick={() => void openBatch(token, queue[currentIndex - 1].id)}
                          >
                            <ChevronLeft className="size-3.5" />
                            上一条
                          </Button>
                          <span className="px-1.5 text-xs font-medium text-muted-foreground tabular-nums">
                            {currentIndex + 1}/{queue.length}
                          </span>
                          <Button
                            type="button"
                            variant="ghost"
                            size="xs"
                            disabled={busy || currentIndex >= queue.length - 1}
                            onClick={() => void openBatch(token, queue[currentIndex + 1].id)}
                          >
                            下一条
                            <ChevronRight className="size-3.5" />
                          </Button>
                        </div>
                      )}

                      <Button type="button" variant="outline" size="sm" asChild>
                        <a href={batch.source_url} target="_blank" rel="noreferrer">
                          打开官方公告
                          <ExternalLink className="size-3.5" />
                        </a>
                      </Button>
                    </div>
                  </div>

                  <Separator />

                  <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,0.95fr)] xl:items-start">
                    <div className="space-y-3">
                      {batch.candidates.some(item => item.review.audit?.reason_code) && (
                        <select aria-label="当前批次审核原因" className="rounded-md border bg-background p-2 text-sm"
                          value={reasonFilter} onChange={event => setReasonFilter(event.target.value)}>
                          <option value="">当前批次全部原因</option>
                          {Object.entries(reviewReasons).map(([code, label]) => (
                            <option key={code} value={code}>{label}</option>
                          ))}
                        </select>
                      )}
                      {batch.candidates.filter(item => !reasonFilter || item.review.audit?.reason_code === reasonFilter).map((candidate) => (
                        <div key={candidate.number} className="space-y-2">
                          <CandidateResult candidate={candidate} openOriginal={(id) => void openBatch(token, id)} />
                          {batch.current && (candidate.review.status === "pending" || candidate.review.status === "withheld") && (
                            <CandidateDecisionForm
                              key={batch.batch_id + "-" + candidate.number + candidate.fingerprint}
                              duplicates={candidate.possible_duplicates ?? []}
                              canPublish={Boolean(candidate.start)}
                              submit={async (payload) => {
                                const result = await adminRequest<Batch>(token,
                                  `/batches/${batch.batch_id}/candidates/${candidate.number}/decision`, undefined,
                                  { method: "POST", body: JSON.stringify({ ...payload, fingerprint: candidate.fingerprint }) });
                                setBatch(current => current?.batch_id === result.batch_id ? result : current);
                                const params = new URLSearchParams();
                                if (withheld) params.set("withheld", "true");
                                const before = cursors[cursors.length - 1];
                                if (before) params.set("before", String(before));
                                void adminRequest<BatchPage>(token, "/batches?" + params).then(setPage).catch(() => undefined);
                              }}
                            />
                          )}
                        </div>
                      ))}
                      {!batch.candidates.length && (
                        <p className="rounded-lg border border-dashed border-border py-8 text-center text-sm text-muted-foreground">
                          此公告没有提取出候选日程。
                        </p>
                      )}
                    </div>
                    <Archive batch={batch} />
                  </div>
                </CardContent>
              )}
            </Card>
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
}
