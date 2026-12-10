"use client";

import { ChevronRight, ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { cn } from "@/lib/utils";
import { gameBadge, labels } from "./calendar-filters";
import {
  KIND_BADGE_STYLES,
  TimelineIcon,
  bannerVersionLabel,
  dateRange,
  detailStatus,
  scheduleLabel,
  sourceUrl,
} from "./calendar-types";
import type { Relations, Schedule, ScheduleChange, SchedulePreview } from "./calendar-types";

const statusBadgeStyles = {
  active: "border-[#c4dfc7] bg-[var(--status-ok-bg)] text-[var(--status-ok-fg)]",
  upcoming: "border-[#bdddf2] bg-[var(--kind-banner-bg)] text-[var(--kind-banner-fg)]",
  ended: "border-border bg-muted text-muted-foreground",
};

const historyDateFormatter = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Asia/Shanghai",
});

export default function EventDetailSheet({
  selected,
  selectedPreview = null,
  initialDate,
  relations,
  changes,
  historyStatus,
  onClose,
  onSelectEvent,
}: {
  selected: Schedule | null;
  selectedPreview?: SchedulePreview | null;
  initialDate: string;
  relations: Relations | null;
  changes: ScheduleChange[];
  historyStatus: string;
  onClose: () => void;
  onSelectEvent: (item: Schedule) => void;
}) {
  const status = selected ? detailStatus(selected, initialDate) : null;
  const badge = selected ? gameBadge(selected.game) : selectedPreview ? gameBadge(selectedPreview.game) : null;
  const officialHref = selected ? sourceUrl(selected.evidence.url) : selectedPreview ? sourceUrl(selectedPreview.url) : "";
  const versionLabel = selected ? bannerVersionLabel(selected) : selectedPreview ? bannerVersionLabel(selectedPreview) : null;

  return (
    <Sheet
      open={Boolean(selected || selectedPreview)}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <SheetContent
        side="right"
        showCloseButton={true}
        className="flex w-full flex-col gap-0 bg-card p-0 sm:max-w-[472px]"
        aria-label="日程详情"
      >
        {selected && status && badge ? (
          <>
            <SheetHeader className={cn("gap-3 border-b border-border bg-card px-5 py-4 pr-12", badge.tone)}>
              <div className="flex items-start gap-3">
                <TimelineIcon game={selected.game} iconUrl={selected.icon_url} />
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex items-center gap-1 rounded bg-[var(--game-bg)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--game-accent)]">
                      <i className="inline-block size-1.5 rounded-full bg-[var(--game-accent)]" aria-hidden="true" />
                      {selected.game}
                    </span>
                    <Badge
                      variant="outline"
                      className={cn("rounded px-1.5 py-0 text-[10px] font-bold", KIND_BADGE_STYLES[selected.kind])}
                    >
                      {scheduleLabel(selected)}
                    </Badge>
                    {versionLabel && (
                      <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                        {versionLabel}
                      </span>
                    )}
                    <Badge
                      variant="outline"
                      className={cn("rounded px-1.5 py-0 text-[10px] font-semibold", statusBadgeStyles[status.tone])}
                    >
                      {status.label}
                    </Badge>
                  </div>
                  {selected.source && (
                    <SheetDescription className="text-xs text-muted-foreground">
                      {selected.source}
                    </SheetDescription>
                  )}
                </div>
              </div>
              <SheetTitle className="text-lg leading-snug font-bold text-foreground">{selected.title}</SheetTitle>
            </SheetHeader>

            <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
              <div className="space-y-3 rounded-xl border border-border bg-background/70 p-3.5">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <span className="block text-[11px] font-medium text-muted-foreground">
                      {selected.ends_on || selected.end_hint ? "开始时间（北京时间）" : "日程日期（北京时间）"}
                    </span>
                    <strong className="mt-0.5 block text-sm font-bold text-foreground tabular-nums">
                      {selected.starts_on}
                      {selected.starts_at ? " " + selected.starts_at : ""}
                    </strong>
                  </div>
                  {(selected.ends_on || selected.end_hint) && (
                    <div>
                      <span className="block text-[11px] font-medium text-muted-foreground">结束时间</span>
                      <strong className="mt-0.5 block text-sm font-bold text-foreground tabular-nums">
                        {selected.ends_on || selected.end_hint}
                        {selected.ends_at ? " " + selected.ends_at : ""}
                      </strong>
                    </div>
                  )}
                </div>

                {selected.evidence.excerpt && (
                  <div className="space-y-1.5 pt-1">
                    <span className="block text-[11px] font-medium text-muted-foreground">官方原文摘录</span>
                    <blockquote className="rounded-r-md border-l-3 border-[#5b9374] bg-secondary/75 px-3 py-2 text-xs leading-relaxed break-words whitespace-pre-wrap text-foreground">
                      {selected.evidence.excerpt}
                    </blockquote>
                  </div>
                )}
              </div>


              {relations?.version && (
                <section className="space-y-2">
                  <h3 className="text-xs font-bold tracking-wide text-muted-foreground">所属版本</h3>
                  <button
                    type="button"
                    onClick={() => relations.version && onSelectEvent(relations.version)}
                    className="flex w-full items-center justify-between gap-2 rounded-lg border border-border bg-background/70 px-3 py-2.5 text-left transition hover:border-primary/40 hover:bg-secondary/45"
                  >
                    <span className="min-w-0 flex-1 space-y-0.5">
                      <strong className="block truncate text-xs font-semibold text-foreground sm:text-sm">
                        {relations.version.title}
                      </strong>
                      <span className="block text-[11px] text-muted-foreground tabular-nums">
                        {dateRange(relations.version)}
                      </span>
                    </span>
                    <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                  </button>
                </section>
              )}

              {relations && relations.phases.length > 0 && (
                <section className="space-y-2">
                  <h3 className="text-xs font-bold tracking-wide text-muted-foreground">版本阶段</h3>
                  <ul className="space-y-1.5">
                    {relations.phases.map((phase) => (
                      <li key={phase.id}>
                        <button
                          type="button"
                          onClick={() => onSelectEvent(phase)}
                          className="flex w-full items-center justify-between gap-2 rounded-lg border border-border bg-background/70 px-3 py-2 text-left transition hover:border-primary/40 hover:bg-secondary/45"
                        >
                          <span className="min-w-0 flex-1 space-y-0.5">
                            <strong className="block truncate text-xs font-semibold text-foreground sm:text-sm">
                              {phase.title}
                            </strong>
                            <span className="block text-[11px] text-muted-foreground tabular-nums">
                              {dateRange(phase)}
                            </span>
                          </span>
                          <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {relations && relations.activities.length > 0 && (
                <section className="space-y-2">
                  <h3 className="text-xs font-bold tracking-wide text-muted-foreground">
                    同期活动与卡池（{relations.activities.length}）
                  </h3>
                  <ul className="space-y-1.5">
                    {relations.activities.map((activity) => (
                      <li key={activity.id}>
                        <button
                          type="button"
                          onClick={() => onSelectEvent(activity)}
                          className="flex w-full items-center justify-between gap-2 rounded-lg border border-border bg-background/70 px-3 py-2 text-left transition hover:border-primary/40 hover:bg-secondary/45"
                        >
                          <span className="min-w-0 flex-1 space-y-0.5">
                            <strong className="block truncate text-xs font-semibold text-foreground sm:text-sm">
                              {activity.title}
                            </strong>
                            <span className="block text-[11px] text-muted-foreground tabular-nums">
                              {dateRange(activity)}
                            </span>
                          </span>
                          <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {relations && relations.sources.length > 0 && (
                <section className="space-y-2">
                  <h3 className="text-xs font-bold tracking-wide text-muted-foreground">同版本公告</h3>
                  <ul className="space-y-1.5">
                    {relations.sources.map((source) => (
                      <li key={source.url}>
                        <a
                          href={sourceUrl(source.url)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="flex items-center justify-between gap-2 rounded-lg border border-border bg-background/70 px-3 py-2 text-xs font-medium text-primary transition hover:border-primary/40 hover:bg-secondary/45"
                        >
                          <span className="truncate">{source.title}</span>
                          <ExternalLink className="size-3.5 shrink-0" aria-hidden="true" />
                        </a>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section className="space-y-2">
                <h3 className="text-xs font-bold tracking-wide text-muted-foreground">变更记录</h3>
                {historyStatus && (
                  <p className="text-xs text-muted-foreground" role="status">
                    {historyStatus}
                  </p>
                )}
                {changes.length > 0 && (
                  <ol className="space-y-2.5">
                    {changes.map((change) => (
                      <li
                        key={change.id}
                        className="space-y-1.5 rounded-lg border border-border bg-background/60 p-3 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-1.5">
                          <strong className="font-semibold text-foreground tabular-nums">
                            {change.active ? dateRange(change) : "已撤下"}
                          </strong>
                          <time
                            className="text-[11px] text-muted-foreground tabular-nums"
                            dateTime={change.evidence.observed_at}
                          >
                            {historyDateFormatter.format(new Date(change.evidence.observed_at))}
                          </time>
                        </div>
                        <a
                          href={change.evidence.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                        >
                          <span>{change.evidence.title}</span>
                          <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
                        </a>
                        {change.evidence.excerpt && (
                          <details className="rounded border border-border/70 bg-card px-2.5 py-1.5">
                            <summary className="cursor-pointer text-[11px] font-semibold text-muted-foreground select-none">
                              查看该版证据
                            </summary>
                            <p className="mt-1.5 leading-relaxed whitespace-pre-line text-foreground/90">
                              {change.evidence.excerpt}
                            </p>
                          </details>
                        )}
                        {change.related_sources?.length > 0 && (
                          <ul className="space-y-1 border-t border-border/60 pt-1.5" aria-label="关联公告">
                            {change.related_sources.map((source) => (
                              <li key={source.id} className="space-y-1">
                                <a
                                  href={source.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
                                >
                                  <span>{source.title}</span>
                                  <ExternalLink className="size-2.5 shrink-0" aria-hidden="true" />
                                </a>
                                {source.excerpt && (
                                  <details className="rounded border border-border/70 bg-card px-2 py-1">
                                    <summary className="cursor-pointer text-[11px] text-muted-foreground select-none">
                                      查看关联证据
                                    </summary>
                                    <p className="mt-1 leading-relaxed whitespace-pre-line text-foreground/90">
                                      {source.excerpt}
                                    </p>
                                  </details>
                                )}
                              </li>
                            ))}
                          </ul>
                        )}
                      </li>
                    ))}
                  </ol>
                )}
              </section>
            </div>

            <SheetFooter className="flex-row items-center justify-between gap-2 border-t border-border bg-card px-5 py-3">
              {officialHref ? (
                <Button size="sm" asChild>
                  <a href={officialHref} target="_blank" rel="noopener noreferrer">
                    查看官方公告
                    <ExternalLink className="size-3.5" />
                  </a>
                </Button>
              ) : (
                <span />
              )}
              <Button type="button" variant="outline" size="sm" onClick={onClose}>
                关闭
              </Button>
            </SheetFooter>
          </>
        ) : selectedPreview && badge ? (
          <>
            <SheetHeader className={cn("gap-3 border-b border-border bg-card px-5 py-4 pr-12", badge.tone)}>
              <div className="flex items-start gap-3">
                <TimelineIcon game={selectedPreview.game} />
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex items-center gap-1 rounded bg-[var(--game-bg)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--game-accent)]">
                      <i className="inline-block size-1.5 rounded-full bg-[var(--game-accent)]" aria-hidden="true" />
                      {selectedPreview.game} {selectedPreview.version}
                    </span>
                    <Badge
                      variant="outline"
                      className={cn("rounded px-1.5 py-0 text-[10px] font-bold", KIND_BADGE_STYLES[selectedPreview.kind])}
                    >
                      {labels[selectedPreview.kind]}
                    </Badge>
                    {versionLabel && (
                      <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                        {versionLabel}
                      </span>
                    )}
                    <Badge
                      variant="outline"
                      className={cn(
                        "rounded px-1.5 py-0 text-[10px] font-semibold",
                        selectedPreview.status === "forecast"
                          ? "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]"
                          : "border-border bg-secondary text-primary",
                      )}
                    >
                      {selectedPreview.status === "forecast" ? "预测" : "官方预告"}
                    </Badge>
                  </div>
                  <SheetDescription className="text-xs text-muted-foreground">
                    {selectedPreview.source}
                  </SheetDescription>
                </div>
              </div>
              <SheetTitle className="text-lg leading-snug font-bold text-foreground">{selectedPreview.title}</SheetTitle>
            </SheetHeader>

            <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
              <div className="space-y-3 rounded-xl border border-border bg-background/70 p-3.5">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <span className="block text-[11px] font-medium text-muted-foreground">
                      {selectedPreview.ends_on ? "开始时间（北京时间）" : "日程日期（北京时间）"}
                    </span>
                    <strong className="mt-0.5 block text-sm font-bold text-foreground tabular-nums">
                      {selectedPreview.announced_on ||
                        selectedPreview.starts_on ||
                        selectedPreview.estimated_on ||
                        selectedPreview.estimate ||
                        "日期待公布"}
                      {selectedPreview.starts_at ? " " + selectedPreview.starts_at : ""}
                    </strong>
                  </div>
                  {selectedPreview.ends_on && (
                    <div>
                      <span className="block text-[11px] font-medium text-muted-foreground">结束时间</span>
                      <strong className="mt-0.5 block text-sm font-bold text-foreground tabular-nums">
                        {selectedPreview.ends_on}
                        {selectedPreview.ends_at ? " " + selectedPreview.ends_at : ""}
                      </strong>
                    </div>
                  )}
                </div>

                {selectedPreview.estimate && (
                  <p className="text-xs text-muted-foreground">{selectedPreview.estimate}</p>
                )}

                <p className="rounded-r-md border-l-3 border-[#5b9374] bg-secondary/75 px-3 py-2 text-xs leading-relaxed text-foreground">
                  {selectedPreview.status === "forecast"
                    ? "当前为社区预测信息，待官方公告发布并经核验后将自动关联更新。"
                    : "当前为官方前瞻/预告信息，正式公告或更新说明发布后将自动关联完整档期。"}
                </p>
              </div>
            </div>

            <SheetFooter className="flex-row items-center justify-between gap-2 border-t border-border bg-card px-5 py-3">
              {officialHref ? (
                <Button size="sm" asChild>
                  <a href={officialHref} target="_blank" rel="noopener noreferrer">
                    {selectedPreview.status === "forecast" ? "查看来源" : "查看官方公告"}
                    <ExternalLink className="size-3.5" />
                  </a>
                </Button>
              ) : (
                <span />
              )}
              <Button type="button" variant="outline" size="sm" onClick={onClose}>
                关闭
              </Button>
            </SheetFooter>
          </>
        ) : (
          <SheetHeader className="sr-only">
            <SheetTitle>日程详情</SheetTitle>
            <SheetDescription>查看所选日程的时间与官方原文证据</SheetDescription>
          </SheetHeader>
        )}
      </SheetContent>
    </Sheet>
  );
}
