"use client";

import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { gameBadge } from "./calendar-filters";
import {
  TimelineIcon,
  formatVersionCardTitle,
  monthAbbr,
  monthLabel,
  shortDate,
  versionSpanText,
  weekdayLabel,
} from "./calendar-types";
import type { Schedule, SchedulePreview, TimelineItem } from "./calendar-types";
import { TimelineCard, TimelineGroupCard, isGroupableKind } from "./schedule-card-spec";
import { KindPill } from "./ui-primitives";

const CURRENT_VERSIONS_STORAGE_KEY = "xingli-current-versions-collapsed";

function isCurrentVersionItem(item: TimelineItem, day: string, today?: string): item is Schedule {
  if (!today || day !== today || !("evidence" in item)) return false;
  if (item.kind !== "version" || !item.is_major_version) return false;
  return item.starts_on <= day && Boolean(item.version_ends_on && item.version_ends_on >= day);
}

function compactVersionChipLabel(item: Schedule): string {
  const short = gameBadge(item.game).short;
  const num = item.title.match(/(?<![\d.])(\d+\.\d+)/)?.[1];
  if (num) return `${short} ${num}`;
  const quoted = item.title.match(/「([^」]+)」/)?.[1];
  if (quoted) return `${short} ${quoted.slice(0, 6)}`;
  return `${short} ${item.title.slice(0, 6)}`;
}

function CurrentVersionsPanel({
  items,
  today,
  collapsed,
  onToggleCollapsed,
  onSelectEvent,
}: {
  items: Schedule[];
  today: string;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  onSelectEvent: (item: Schedule) => void;
}) {
  return (
    <li className="md:col-span-2 rounded-xl border border-border/75 bg-card/85 px-3 py-2.5 shadow-2xs">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-1.5">
          <KindPill kind="version" />
          <span className="text-xs font-bold text-foreground">当前版本</span>
          <span className="text-[11px] font-medium text-muted-foreground tabular-nums">
            {items.length} 款
          </span>
        </div>

        {collapsed && (
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
            {items.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectEvent(item)}
                title={`${formatVersionCardTitle(item)}（${versionSpanText(item) ?? item.starts_on}）`}
                className="inline-flex items-center gap-1 rounded-full border border-border/60 bg-muted/45 px-2 py-0.5 text-[11px] font-medium text-foreground transition hover:border-border hover:bg-muted"
              >
                <span>{compactVersionChipLabel(item)}</span>
              </button>
            ))}
          </div>
        )}

        <button
          type="button"
          onClick={onToggleCollapsed}
          aria-expanded={!collapsed}
          className="ml-auto inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-semibold text-muted-foreground transition hover:bg-muted hover:text-foreground"
        >
          <span>{collapsed ? "展开" : "收起"}</span>
          {collapsed ? <ChevronDown className="size-3.5" aria-hidden="true" /> : <ChevronUp className="size-3.5" aria-hidden="true" />}
        </button>
      </div>

      {!collapsed && (
        <div className="mt-2 grid grid-cols-1 gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((item) => {
            const span = versionSpanText(item, { compact: true }) ?? item.starts_on;
            const startsToday = item.starts_on === today;
            const displayTitle = formatVersionCardTitle(item);
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectEvent(item)}
                title={displayTitle}
                className="flex min-w-0 items-center gap-2 rounded-lg border border-border/50 bg-muted/25 px-2.5 py-1.5 text-left transition hover:border-border hover:bg-muted/55 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <TimelineIcon game={item.game} iconUrl={item.icon_url} className="size-6 shrink-0 rounded-md" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-1.5">
                    {item.game === "明日方舟" && (
                      <span className="shrink-0 text-[11px] font-semibold text-muted-foreground">
                        {gameBadge(item.game).short}
                      </span>
                    )}
                    <span className="truncate text-xs font-bold text-foreground">{displayTitle}</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground tabular-nums">
                    <span className="truncate">{span}</span>
                    {startsToday && (
                      <span className="shrink-0 rounded-full bg-primary/10 px-1.5 py-px text-[10px] font-semibold text-primary">
                        今日上线
                      </span>
                    )}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </li>
  );
}

function groupDailyItems(items: TimelineItem[]): TimelineItem[][] {
  const groups: TimelineItem[][] = [];
  const byKindAndGame = new Map<string, TimelineItem[]>();

  for (const item of items) {
    if (isGroupableKind(item.kind)) {
      const key = `${item.kind}:${item.game}`;
      const existing = byKindAndGame.get(key);
      if (existing) {
        existing.push(item);
        continue;
      }
      const next = [item];
      groups.push(next);
      byKindAndGame.set(key, next);
      continue;
    }
    groups.push([item]);
  }

  // Within any contiguous run of the same groupable kind (banner or activity),
  // pack multi-item groups (full-width) before single-item cards (2-column).
  const packed: TimelineItem[][] = [];
  let cursor = 0;
  while (cursor < groups.length) {
    const kind = groups[cursor][0].kind;
    if (!isGroupableKind(kind)) {
      packed.push(groups[cursor]);
      cursor += 1;
      continue;
    }
    let end = cursor;
    while (end < groups.length && groups[end][0].kind === kind) end += 1;
    const slice = groups.slice(cursor, end);
    packed.push(...slice.filter((g) => g.length > 1), ...slice.filter((g) => g.length === 1));
    cursor = end;
  }
  return packed;
}

function isSingleCellGroup(group: TimelineItem[]): boolean {
  return group.length === 1 && isGroupableKind(group[0].kind);
}

function shouldSpanFullWidth(groups: TimelineItem[][], index: number): boolean {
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
  today,
  onSelectEvent,
  onSelectPreview,
}: {
  months: Map<string, Map<string, TimelineItem[]>>;
  today?: string;
  onSelectEvent: (item: Schedule) => void;
  onSelectPreview: (item: SchedulePreview) => void;
}) {
  const [versionsCollapsed, setVersionsCollapsed] = useState(false);

  useEffect(() => {
    try {
      setVersionsCollapsed(window.localStorage.getItem(CURRENT_VERSIONS_STORAGE_KEY) === "1");
    } catch {
      // Ignore storage access failures.
    }
  }, []);

  const toggleVersionsCollapsed = () => {
    setVersionsCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(CURRENT_VERSIONS_STORAGE_KEY, next ? "1" : "0");
      } catch {
        // Ignore storage access failures.
      }
      return next;
    });
  };

  return (
    <div className="space-y-7">
      {[...months].map(([month, days]) => (
        <section key={month} aria-label={month ? monthLabel(month) : "日期待公布"} className="space-y-3">
          {month && (
            <h3 className="flex items-baseline gap-2 border-b border-border/50 pb-2">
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
              const currentVersions: Schedule[] = [];
              const remainingItems: TimelineItem[] = [];
              for (const item of items) {
                if (isCurrentVersionItem(item, day, today)) {
                  currentVersions.push(item);
                } else {
                  remainingItems.push(item);
                }
              }
              currentVersions.sort((a, b) => a.game.localeCompare(b.game, "zh-CN"));
              const groups = groupDailyItems(remainingItems);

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
                    {currentVersions.length > 0 && today && (
                      <CurrentVersionsPanel
                        items={currentVersions}
                        today={today}
                        collapsed={versionsCollapsed}
                        onToggleCollapsed={toggleVersionsCollapsed}
                        onSelectEvent={onSelectEvent}
                      />
                    )}
                    {groups.map((group, index) => {
                      if (group.length === 1) {
                        const item = group[0];
                        return (
                          <TimelineCard
                            key={item.id}
                            item={item}
                            day={day}
                            variant="standalone"
                            spanFullWidth={shouldSpanFullWidth(groups, index)}
                            onSelectEvent={onSelectEvent}
                            onSelectPreview={onSelectPreview}
                          />
                        );
                      }

                      const leader = group[0];
                      return (
                        <TimelineGroupCard
                          key={`${leader.kind}-${leader.game}`}
                          group={group}
                          day={day}
                          onSelectEvent={onSelectEvent}
                          onSelectPreview={onSelectPreview}
                        />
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
