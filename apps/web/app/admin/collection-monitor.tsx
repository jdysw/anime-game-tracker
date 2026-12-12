"use client";

import { useState } from "react";
import { AlertTriangle, ExternalLink, RefreshCw, Search, ShieldAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { LaunchLeadForm } from "./collection-actions";
import gameRegistry from "../game-registry.generated.json";
import { StatusPill } from "../ui-primitives";
import type { StatusTone } from "../ui-primitives";

const componentLabels: Record<string, string> = {
  ok: "正常", partial: "部分成功", failed: "失败", stale: "缓存降级", nomatch: "未匹配",
};

const statuses = {
  running: "采集中",
  retrying: "等待重试",
  failed: "已失败",
  succeeded: "已完成",
  partial: "部分成功",
  stale: "缓存降级",
  skipped: "跳过重复",
  interrupted: "运行中断",
};

const statusTones: Record<keyof typeof statuses, StatusTone> = {
  succeeded: "ok",
  partial: "warn",
  stale: "warn",
  running: "info",
  retrying: "warn",
  failed: "danger",
  interrupted: "danger",
  skipped: "muted",
};

const triggers = { manual: "手动", queued: "手动入队", scheduled: "定时" };

const formatter = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  dateStyle: "medium",
  timeStyle: "short",
});

type LaunchLead = { game_id: string; name: string; hint: string; url: string; published_event_id?: number | null };

type Run = {
  id: number;
  task_id: string;
  source_key: string;
  trigger: keyof typeof triggers;
  attempt: number;
  status: keyof typeof statuses;
  error_code?: string | null;
  started_at: string;
  finished_at: string | null;
  error_message: string | null;
  counts: {
    announcements: number;
    events: number;
    rejected: number;
    launch_leads?: LaunchLead[];
    components?: Record<string, string>;
    fetched?: number;
    parsed?: number;
    skipped_articles?: { url: string; reason: string }[];
  } | null;
};

type CoverageGap = { game: string; reason: string; hint: string };

export type CollectionStatus = {
  missing_reservations?: { id: number; uid: string; title: string; day: string; checks: number; observed_at: string }[];
  runs: Run[];
  next_before?: number | null;
  recent_successes?: Run[];
  alerts: Run[];
  launch_discovery?: Run | null;
  launch_leads?: LaunchLead[];
  bilibili_ocr?: Partial<Record<"pending" | "queued" | "retry" | "done" | "partial" | "empty" | "failed", number>>;
  coverage_gaps?: CoverageGap[];
  paused_sources?: string[];
};

const SOURCE_LABELS: Record<string, string> = {
  ...gameRegistry.bilibiliSourceLabels,
  "arknights-cn": "明日方舟 · 官网",
  "endfield-cn": "终末地 · 官网",
  "genshin-cn": "原神 · 游戏内公告",
  "starrail-cn": "星穹铁道 · 官网",
  "zzz-cn": "绝区零 · 官网",
  "wuwa-cn": "鸣潮 · 官网/Wiki",
  "re1999-cn": "重返未来：1999 · 官网",
  "re1999-cn-weibo": "重返未来：1999 · 微博",
  "nte-cn": "异环 · 官网",
  "promilia-cn": "蓝色星原 · 蛮啾公告",
  "ffxiv-cn": "最终幻想14 · 官网",
  "silverpalace-cn-launch": "白银之城 · 官方微博",
  "launch-17173-cn": "17173 · 新游测试表",
  "launch-discovery-cn": "好游快爆 · 新游时间表",
  "taptap-cn-launches": "TapTap · 新游开服",
  "bilibili-cn-livestreams": "B站 · 官方前瞻直播",
  "gacha-core-cn": "gacha-core · 聚合卡池",
  "sra-nte-cn": "SRA · 异环活动",
  "community-nte-taptap": "社区预测 · 异环 TapTap",
  "community-wuwa-build": "社区预测 · 鸣潮 WuWaBuild",
};

function sourceLabel(key: string) {
  return SOURCE_LABELS[key] ?? key;
}

export default function CollectionMonitor({
  status,
  error,
  refresh,
  fetchHistory,
  publishLead,
  withdrawReservation,
}: {
  status: CollectionStatus | null;
  error: boolean;
  refresh: () => void;
  fetchHistory: (before: number) => Promise<CollectionStatus>;
  withdrawReservation: (id: number, observedAt: string) => Promise<void>;
  publishLead: (id: string, payload: object) => Promise<number>;
}) {
  const [filter, setFilter] = useState<"all" | "successes" | "issues" | "running">("successes");
  const [query, setQuery] = useState("");
  const [older, setOlder] = useState<{ runs: Run[]; next_before?: number | null } | null>(null);
  const [historyState, setHistoryState] = useState<"idle" | "loading" | "error">("idle");
  const leads = status?.launch_leads ?? status?.launch_discovery?.counts?.launch_leads;
  const normalized = query.normalize("NFKC").trim().toLowerCase();

  const history = status?.runs ?? [];
  const oldest = older ? older.next_before : status?.next_before;
  const currentIds = new Set(history.map((run) => run.id));
  const attempts = [...history, ...(older?.runs ?? []).filter((run) => !currentIds.has(run.id))];
  const successes = status?.recent_successes ?? [];
  const issues = status?.alerts ?? [];
  const latestAttempts = new Map<string, Run>();
  for (const run of history) {
    const previous = latestAttempts.get(run.task_id);
    if (!previous || run.attempt > previous.attempt) latestAttempts.set(run.task_id, run);
  }
  const inProgress = [...latestAttempts.values()].filter(
    (run) => run.status === "running" || run.status === "retrying",
  );
  const groups = { all: attempts, successes, issues, running: inProgress };
  const runs = groups[filter].filter((run) => {
    if (!normalized) return true;
    const text = `${sourceLabel(run.source_key)} ${run.source_key} ${run.error_message ?? ""}`.toLowerCase();
    return text.includes(normalized);
  });

  const filterPills: { key: keyof typeof groups; label: string; count: number }[] = [
    { key: "successes", label: "最近成功", count: successes.length },
    { key: "issues", label: "未恢复异常", count: issues.length },
    { key: "running", label: "进行中", count: inProgress.length },
    { key: "all", label: "尝试记录", count: attempts.length },
  ];

  async function loadOlder() {
    if (!oldest || historyState === "loading") return;
    setHistoryState("loading");
    try {
      const page = await fetchHistory(oldest);
      setOlder((previous) => ({
        runs: [...(previous?.runs ?? history), ...page.runs],
        next_before: page.next_before,
      }));
      setHistoryState("idle");
    } catch {
      setHistoryState("error");
    }
  }

  return (
    <Card className="gap-4 py-5 shadow-xs" aria-label="采集运行与告警">
      <CardHeader className="flex flex-col gap-3 px-5 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-1">
          <CardTitle className="text-lg font-bold tracking-tight">采集运行监控</CardTitle>
          <CardDescription>实时追踪各游戏官方接口、聚合引擎与社区预测源的抓取记录。</CardDescription>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={refresh}>
          <RefreshCw className="size-3.5" />
          刷新记录
        </Button>
      </CardHeader>

      <CardContent className="space-y-4 px-5">
        {error && (
          <p
            className="rounded-lg border border-[#ecc7bf] bg-[var(--status-danger-bg)] px-3.5 py-2.5 text-sm font-medium text-[var(--status-danger-fg)]"
            role="status"
          >
            采集记录暂时无法刷新，请稍后重试。
          </p>
        )}

        {!status && !error && (
          <p className="py-8 text-center text-sm text-muted-foreground" role="status">
            正在加载采集记录…
          </p>
        )}

        {status && (
          <>
            {Boolean(status.paused_sources?.length) && (
              <p className="text-xs text-muted-foreground" role="status">
                已停用 · {status.paused_sources?.map(sourceLabel).join("、")}
              </p>
            )}
            {status.missing_reservations?.map(item => (
              <section key={item.id} className="space-y-2 rounded-xl border p-4 text-sm">
                <h3 className="font-semibold">待核验直播 · {item.title}（{item.day}）</h3>
                <p>该账号已有 {item.checks} 次成功采集未发现此预约。请先核实官方信息。</p>
                <a className="underline" target="_blank" rel="noreferrer" href={"https://space.bilibili.com/" + item.uid}>查看官方账号</a>
                <Button className="ml-3" size="sm" variant="outline" onClick={async () => {
                  if (!window.confirm("已核实预约取消，确认撤下这条直播日程？")) return;
                  try {
                    await withdrawReservation(item.id, item.observed_at);
                  } catch {
                    window.alert("未能撤下，预约状态可能已变化，请刷新核对。");
                  }
                  refresh();
                }}>核验后撤下</Button>
              </section>
            ))}
            {status.alerts.length > 0 && (
              <section
                className="rounded-xl border border-[#ecc7bf] bg-[var(--status-danger-bg)] p-4 text-[var(--status-danger-fg)]"
                aria-label="未恢复的告警"
              >
                <h3 className="mb-2 flex items-center gap-1.5 text-sm font-bold">
                  <ShieldAlert className="size-4" />
                  未恢复的告警（{status.alerts.length}）
                </h3>
                <ul className="space-y-1.5 text-xs sm:text-sm">
                  {status.alerts.map((run) => (
                    <li key={run.id} className="flex flex-wrap items-baseline justify-between gap-2">
                      <strong className="font-semibold">{sourceLabel(run.source_key)}</strong>
                      <span className="opacity-90">
                        {run.error_message || "采集失败"} ·{" "}
                        {formatter.format(new Date(run.finished_at ?? run.started_at))}
                      </span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {status.coverage_gaps && status.coverage_gaps.length > 0 && (
              <section
                className="rounded-xl border border-[#ead6b2] bg-[var(--status-warn-bg)] p-4 text-[var(--status-warn-fg)]"
                aria-label="版本缺口巡检"
              >
                <h3 className="mb-2 flex items-center gap-1.5 text-sm font-bold">
                  <AlertTriangle className="size-4" />
                  版本排期缺口提醒（{status.coverage_gaps.length}）
                </h3>
                <ul className="space-y-1.5 text-xs sm:text-sm">
                  {status.coverage_gaps.map((gap) => (
                    <li key={gap.game} className="flex flex-wrap items-baseline justify-between gap-2">
                      <strong className="font-semibold">{gap.game}</strong>
                      <span className="opacity-90">
                        {gap.reason} · {gap.hint}
                      </span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {status.bilibili_ocr && (
              <p className="text-xs text-muted-foreground" aria-label="B 站图片 OCR 状态">
                B 站图片 OCR · 已完成 {status.bilibili_ocr.done ?? 0}
                {" · "}部分识别 {status.bilibili_ocr.partial ?? 0}
                {" · "}待处理 {(status.bilibili_ocr.pending ?? 0) + (status.bilibili_ocr.queued ?? 0) + (status.bilibili_ocr.retry ?? 0)}
                {" · "}空白 {status.bilibili_ocr.empty ?? 0}
                {" · "}失败 {status.bilibili_ocr.failed ?? 0}
              </p>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex flex-wrap items-center gap-1.5" role="group" aria-label="状态筛选">
                {filterPills.map((pill) => {
                  const active = filter === pill.key;
                  return (
                    <button
                      key={pill.key}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setFilter(pill.key)}
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition",
                        active
                          ? "border-primary bg-primary text-primary-foreground"
                          : "border-border bg-card text-muted-foreground hover:border-[#b7ccb9] hover:bg-secondary/60 hover:text-foreground",
                      )}
                    >
                      <span>{pill.label}</span>
                      <span
                        className={cn(
                          "rounded-full px-1.5 py-0.2 text-[11px] tabular-nums",
                          active ? "bg-white/20 text-primary-foreground" : "bg-muted text-muted-foreground",
                        )}
                      >
                        {pill.count}
                      </span>
                    </button>
                  );
                })}
              </div>
              <div className="relative w-full sm:w-64">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
                <Input
                  type="search"
                  value={query}
                  placeholder="筛选来源名称或错误信息…"
                  onChange={(event) => setQuery(event.target.value)}
                  className="h-8 bg-card pl-8 text-xs sm:text-sm"
                />
              </div>
            </div>

            {leads && (
              <details className="rounded-lg border border-border bg-muted/40 px-3.5 py-2.5 text-sm">
                <summary className="cursor-pointer font-semibold text-foreground select-none">
                  新游核验队列（{leads.filter(lead => !lead.published_event_id).length} 条待核验）
                </summary>
                {leads.length > 0 ? (
                  <ul className="mt-2.5 space-y-1.5 border-t border-border/70 pt-2.5 text-xs sm:text-sm">
                    {leads.map((lead) => (
                      <li key={lead.game_id} className="space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                        <a
                          href={lead.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                        >
                          {lead.name}
                          <ExternalLink className="size-3" />
                        </a>
                        <span className="text-muted-foreground">{lead.hint}</span>
                        </div>
                        {lead.published_event_id
                          ? <p className="text-xs">已发布开服提醒 · 日程 {lead.published_event_id}</p>
                          : <LaunchLeadForm name={lead.name} publish={(payload) => publishLead(lead.game_id, payload)} />}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-2 text-xs text-muted-foreground">本轮暂无新游线索。</p>
                )}
              </details>
            )}

            {runs.length === 0 ? (
              <p className="rounded-lg border border-dashed border-border py-8 text-center text-sm text-muted-foreground">
                {normalized || filter !== "all" ? "没有符合筛选条件的采集记录。" : "暂无采集记录。"}
              </p>
            ) : (
              <div
                className="overflow-hidden rounded-xl border border-border bg-card"
                tabIndex={0}
                role="region"
                aria-label="最近采集记录"
              >
                <Table>
                  <TableHeader className="bg-muted/60">
                    <TableRow className="hover:bg-transparent">
                      <TableHead className="px-3.5 text-xs font-semibold text-muted-foreground">采集来源</TableHead>
                      <TableHead className="px-3.5 text-xs font-semibold text-muted-foreground">
                        开始时间（北京时间）
                      </TableHead>
                      <TableHead className="px-3.5 text-xs font-semibold text-muted-foreground">触发方式</TableHead>
                      <TableHead className="px-3.5 text-xs font-semibold text-muted-foreground">状态</TableHead>
                      <TableHead className="px-3.5 text-xs font-semibold text-muted-foreground">结果详情</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {runs.map((run) => (
                      <TableRow key={run.id} className="hover:bg-secondary/35">
                        <TableCell className="px-3.5 py-2.5 whitespace-normal">
                          <div className="flex flex-col gap-0.5">
                            <strong className="text-sm font-semibold text-foreground">
                              {sourceLabel(run.source_key)}
                            </strong>
                            <code className="text-[11px] text-muted-foreground">{run.source_key}</code>
                          </div>
                        </TableCell>
                        <TableCell className="px-3.5 py-2.5">
                          <time className="text-xs text-foreground tabular-nums" dateTime={run.started_at}>
                            {formatter.format(new Date(run.started_at))}
                          </time>
                        </TableCell>
                        <TableCell className="px-3.5 py-2.5">
                          <span className="text-xs text-muted-foreground">
                            {triggers[run.trigger]} · 第 {run.attempt} 次
                          </span>
                        </TableCell>
                        <TableCell className="px-3.5 py-2.5">
                          <StatusPill tone={statusTones[run.status]}>
                            {run.error_code === "bilibili_cooldown"
                              ? "冷却跳过"
                              : run.counts?.skipped_articles?.length ? "部分成功" : statuses[run.status]}
                          </StatusPill>
                        </TableCell>
                        <TableCell className="max-w-[340px] px-3.5 py-2.5 text-xs whitespace-normal">
                          {run.error_message ? (
                            <span className={cn("font-medium", run.status === "skipped"
                              ? "text-muted-foreground" : "text-[var(--status-danger-fg)]")}>{run.error_message}</span>
                          ) : run.counts?.launch_leads ? (
                            <span className="text-muted-foreground">
                              新游线索 {run.counts.launch_leads.length}
                            </span>
                          ) : run.counts ? (
                            <span className="text-muted-foreground tabular-nums">
                              公告 {run.counts.announcements} · 日程 {run.counts.events} · 拒收 {run.counts.rejected}
                            </span>
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                          {run.counts?.components && (
                            <details className="mt-1 text-xs">
                              <summary className="cursor-pointer">子来源详情 · 解析 {run.counts.parsed ?? 0} 条</summary>
                              {Object.entries(run.counts.components).map(([key, state]) => (
                                <div key={key}>{key} · {componentLabels[state] ?? state}</div>
                              ))}
                            </details>
                          )}
                          {Boolean(run.counts?.skipped_articles?.length) && (
                            <details className="mt-1 text-[var(--status-warn-fg)]">
                              <summary className="cursor-pointer">跳过 {run.counts?.skipped_articles?.length} 篇公告</summary>
                              <ul className="mt-1 space-y-1">
                                {run.counts?.skipped_articles?.map((article) => (
                                  <li key={article.url}>
                                    <a className="underline" href={article.url} target="_blank" rel="noreferrer">原公告</a>
                                    {" · "}{article.reason}
                                  </li>
                                ))}
                              </ul>
                            </details>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
            {filter === "all" && oldest && (
              <div className="flex items-center gap-3">
                <Button type="button" variant="outline" size="sm" disabled={historyState === "loading"} onClick={loadOlder}>
                  {historyState === "loading" ? "正在加载…" : "加载更早记录"}
                </Button>
                {historyState === "error" && <span role="status">加载失败，请重试。</span>}
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
