"use client";

import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { gameBadge, labels } from "./calendar-filters";
import {
  KIND_BADGE_STYLES,
  TimelineIcon,
  bannerVersionLabel,
  monthAbbr,
  monthLabel,
  scheduleLabel,
  shortDate,
  sourceUrl,
  timelineTiming,
  weekdayLabel,
} from "./calendar-types";
import type { Schedule, TimelineItem } from "./calendar-types";

function isTwoColumnKind(kind: TimelineItem["kind"]) {
  return kind === "banner" || kind === "activity";
}

function groupDailyBanners(items: TimelineItem[]) {
  const groups: TimelineItem[][] = [];
  const bannersByGame = new Map<string, TimelineItem[]>();
  for (const item of items) {
    const group = item.kind === "banner" ? bannersByGame.get(item.game) : undefined;
    if (group) {
      group.push(item);
      continue;
    }
    const next = [item];
    groups.push(next);
    if (item.kind === "banner") bannersByGame.set(item.game, next);
  }

  // Within any contiguous run of banner groups, put multi-banner groups (full-width)
  // before single-banner groups so single-banner games pair cleanly 2-by-2.
  const packed: TimelineItem[][] = [];
  let cursor = 0;
  while (cursor < groups.length) {
    if (groups[cursor][0].kind !== "banner") {
      packed.push(groups[cursor]);
      cursor += 1;
      continue;
    }
    let end = cursor;
    while (end < groups.length && groups[end][0].kind === "banner") end += 1;
    const slice = groups.slice(cursor, end);
    packed.push(...slice.filter((g) => g.length > 1), ...slice.filter((g) => g.length === 1));
    cursor = end;
  }
  return packed;
}

function isSingleCellGroup(group: TimelineItem[]) {
  return group.length === 1 && isTwoColumnKind(group[0].kind);
}

function shouldSpanFullWidth(groups: TimelineItem[][], index: number) {
  if (!isSingleCellGroup(groups[index])) return true;
  let start = index;
  while (start > 0 && isSingleCellGroup(groups[start - 1])) start -= 1;
  let end = index;
  while (end < groups.length - 1 && isSingleCellGroup(groups[end + 1])) end += 1;
  const runLength = end - start + 1;
  return index === end && runLength % 2 === 1;
}

export default function TimelineList({
  months,
  onSelectEvent,
}: {
  months: Map<string, Map<string, TimelineItem[]>>;
  onSelectEvent: (item: Schedule) => void;
}) {
  return (
    <div className="space-y-7">
      {[...months].map(([month, days]) => (
        <section key={month} aria-label={month ? monthLabel(month) : "日期待公布"} className="space-y-3">
          {month && (
            <h3 className="flex items-baseline gap-2 border-b border-border pb-2">
              <span className="text-lg font-extrabold tracking-tight text-foreground">
                {Number(month.slice(5))}月
              </span>
              <small className="text-xs font-medium text-muted-foreground tabular-nums">
                {monthAbbr.format(new Date(month + "-01T00:00:00Z"))} · {month.slice(0, 4)}
              </small>
            </h3>
          )}

          <ol className="space-y-3">
            {[...days].map(([day, items]) => {
              const weekday = day && weekdayLabel.format(new Date(day + "T00:00:00Z"));
              const groups = groupDailyBanners(items);

              const renderStandaloneCard = (item: TimelineItem, span: boolean) => {
                const badge = gameBadge(item.game);
                const versionLabel = bannerVersionLabel(item);

                if (!("evidence" in item)) {
                  const href = sourceUrl(item.url);
                  return (
                    <li
                      key={item.id}
                      className={cn(
                        "flex items-center justify-between gap-2 rounded-xl border border-dashed border-border bg-background/70 transition hover:border-primary/40 hover:bg-secondary/35",
                        span && "md:col-span-2",
                        badge.tone,
                      )}
                    >
                      <a
                        href={href || undefined}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="flex min-w-0 flex-1 items-center gap-3 px-3.5 py-2.5 text-inherit no-underline"
                      >
                        <TimelineIcon game={item.game} />
                        <span className="min-w-0 flex-1 space-y-1">
                          <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                            <span className="font-medium text-foreground/85">
                              {item.game} {item.version}
                              {item.kind !== "banner" && item.phase && " · " + item.phase}
                            </span>
                            {versionLabel && (
                              <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium">
                                {versionLabel}
                              </span>
                            )}
                            <Badge
                              variant="outline"
                              className={cn(
                                "rounded px-1.5 py-0 text-[10px] font-bold",
                                KIND_BADGE_STYLES[item.kind],
                              )}
                            >
                              {labels[item.kind]}
                            </Badge>
                            <Badge
                              variant="outline"
                              className={cn(
                                "rounded px-1.5 py-0 text-[10px] font-semibold",
                                item.status === "forecast"
                                  ? "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]"
                                  : "border-border bg-secondary text-primary",
                              )}
                            >
                              {item.status === "forecast" ? "预测" : "官方预告"}
                            </Badge>
                          </span>
                          <strong className="block break-words text-sm leading-snug font-bold text-foreground">
                            {item.title}
                          </strong>
                          <span className="block text-xs text-muted-foreground tabular-nums">
                            {item.announced_on ? shortDate(item.announced_on) : item.estimate || "日期待公布"} ·{" "}
                            {item.source}
                          </span>
                        </span>
                      </a>
                    </li>
                  );
                }

                const href = sourceUrl(item.evidence.url);
                const timing = timelineTiming(item, day);

                return (
                  <li
                    key={item.id}
                    className={cn(
                      "flex items-center gap-1 rounded-xl border border-border bg-background/60 pr-2 transition hover:border-primary/40 hover:bg-secondary/35",
                      span && "md:col-span-2",
                      badge.tone,
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => onSelectEvent(item)}
                      className="flex min-w-0 flex-1 items-center gap-3 px-3.5 py-2.5 text-left"
                    >
                      <TimelineIcon game={item.game} iconUrl={item.icon_url} />
                      <span className="min-w-0 flex-1 space-y-1">
                        <span className="flex flex-wrap items-center gap-1.5 text-xs">
                          <span className="font-semibold text-[var(--game-accent)]">{item.game}</span>
                          <Badge
                            variant="outline"
                            className={cn("rounded px-1.5 py-0 text-[10px] font-bold", KIND_BADGE_STYLES[item.kind])}
                          >
                            {scheduleLabel(item)}
                          </Badge>
                          {(versionLabel || (item.kind === "activity" && item.version)) && (
                            <span
                              title={item.version?.title}
                              className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                            >
                              {versionLabel ?? (item.version?.number ? item.version.number + " 版本同期" : "版本同期")}
                            </span>
                          )}
                        </span>
                        <strong className="block break-words text-sm leading-snug font-bold text-foreground">
                          {item.title}
                        </strong>
                        {timing && <span className="block text-xs text-muted-foreground tabular-nums">{timing}</span>}
                      </span>
                    </button>

                    {href && (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        title="打开官方公告"
                        aria-label={"打开官方公告：" + item.title}
                        className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-secondary hover:text-primary"
                      >
                        <ExternalLink className="size-3.5" />
                      </a>
                    )}
                  </li>
                );
              };

              const renderCompactBannerCard = (item: TimelineItem) => {
                const versionLabel = bannerVersionLabel(item);

                if (!("evidence" in item)) {
                  const href = sourceUrl(item.url);
                  return (
                    <li
                      key={item.id}
                      className="flex items-center justify-between gap-2 rounded-lg border border-dashed border-border bg-card/90 transition hover:border-primary/40 hover:bg-secondary/35 md:last:odd:col-span-2"
                    >
                      <a
                        href={href || undefined}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="flex min-w-0 flex-1 flex-col gap-1 px-3 py-2.5 text-inherit no-underline"
                      >
                        <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                          {(versionLabel || item.version) && (
                            <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-foreground/80">
                              {versionLabel ?? `${item.version}${item.phase ? " · " + item.phase : ""}`}
                            </span>
                          )}
                          <Badge
                            variant="outline"
                            className={cn(
                              "rounded px-1.5 py-0 text-[10px] font-semibold",
                              item.status === "forecast"
                                ? "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]"
                                : "border-border bg-secondary text-primary",
                            )}
                          >
                            {item.status === "forecast" ? "预测" : "官方预告"}
                          </Badge>
                        </span>
                        <strong className="block break-words text-sm leading-snug font-bold text-foreground">
                          {item.title}
                        </strong>
                        <span className="block text-xs text-muted-foreground tabular-nums">
                          {item.announced_on ? shortDate(item.announced_on) : item.estimate || "日期待公布"} ·{" "}
                          {item.source}
                        </span>
                      </a>
                    </li>
                  );
                }

                const href = sourceUrl(item.evidence.url);
                const timing = timelineTiming(item, day);
                const phaseTag = versionLabel ?? (item.version_phase || null);

                return (
                  <li
                    key={item.id}
                    className="flex items-center gap-1 rounded-lg border border-border/90 bg-card/90 pr-1.5 transition hover:border-primary/40 hover:bg-secondary/35 md:last:odd:col-span-2"
                  >
                    <button
                      type="button"
                      onClick={() => onSelectEvent(item)}
                      className="flex min-w-0 flex-1 flex-col gap-1 px-3 py-2.5 text-left"
                    >
                      {phaseTag && (
                        <span className="flex flex-wrap items-center gap-1.5 text-xs">
                          <span
                            title={item.version?.title}
                            className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                          >
                            {phaseTag}
                          </span>
                        </span>
                      )}
                      <strong className="block break-words text-sm leading-snug font-bold text-foreground">
                        {item.title}
                      </strong>
                      {timing && <span className="block text-xs text-muted-foreground tabular-nums">{timing}</span>}
                    </button>

                    {href && (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        title="打开官方公告"
                        aria-label={"打开官方公告：" + item.title}
                        className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-secondary hover:text-primary"
                      >
                        <ExternalLink className="size-3.5" />
                      </a>
                    )}
                  </li>
                );
              };

              return (
                <li
                  key={day}
                  className="grid grid-cols-1 gap-2.5 sm:grid-cols-[72px_minmax(0,1fr)] sm:gap-4"
                >
                  {day ? (
                    <time
                      dateTime={day}
                      aria-label={shortDate(day) + " " + weekday}
                      className="flex items-baseline gap-2 pt-1 text-foreground sm:flex-col sm:items-center sm:gap-0.5 sm:text-center"
                    >
                      <strong className="text-xl leading-none font-extrabold tracking-tight tabular-nums">
                        {day.slice(-2)}
                      </strong>
                      <span className="text-xs font-medium text-muted-foreground">{weekday}</span>
                    </time>
                  ) : (
                    <span className="pt-1 text-xs font-semibold text-muted-foreground sm:text-center">
                      日期待公布
                    </span>
                  )}

                  <ul className="grid grid-cols-1 gap-2 md:grid-cols-2">
                    {groups.map((group, index) => {
                      const fullWidth = shouldSpanFullWidth(groups, index);
                      if (group.length === 1) return renderStandaloneCard(group[0], fullWidth);

                      const leader = group[0];
                      const badge = gameBadge(leader.game);
                      const groupIconUrl = group.find(
                        (item): item is Schedule => "evidence" in item && Boolean(item.icon_url),
                      )?.icon_url;

                      return (
                        <li
                          key={"banners-" + leader.game}
                          className={cn(
                            "overflow-hidden rounded-xl border border-border bg-muted/25 md:col-span-2",
                            badge.tone,
                          )}
                        >
                          <div className="flex items-center justify-between gap-2 border-b border-border/70 bg-card/85 px-3.5 py-2">
                            <div className="flex items-center gap-2">
                              <TimelineIcon
                                game={leader.game}
                                iconUrl={groupIconUrl}
                                className="size-7 rounded-md text-[10px]"
                              />
                              <strong className="text-sm font-bold text-[var(--game-accent)]">
                                {leader.game}
                              </strong>
                              <Badge
                                variant="outline"
                                className={cn("rounded px-1.5 py-0 text-[10px] font-bold", KIND_BADGE_STYLES.banner)}
                              >
                                {labels.banner}
                              </Badge>
                            </div>
                            <span className="text-xs font-medium text-muted-foreground tabular-nums">
                              {group.length} 个卡池
                            </span>
                          </div>
                          <ul aria-label={leader.game + "卡池"} className="grid grid-cols-1 gap-2 p-2.5 md:grid-cols-2">
                            {group.map((item) => renderCompactBannerCard(item))}
                          </ul>
                        </li>
                      );
                    })}
                  </ul>
                </li>
              );
            })}
          </ol>
        </section>
      ))}
    </div>
  );
}
