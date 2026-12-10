"use client";

import { monthAbbr, monthLabel, shortDate, weekdayLabel } from "./calendar-types";
import type { Schedule, SchedulePreview, TimelineItem } from "./calendar-types";
import { TimelineCard, TimelineGroupCard, isGroupableKind } from "./schedule-card-spec";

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
  onSelectEvent,
  onSelectPreview,
}: {
  months: Map<string, Map<string, TimelineItem[]>>;
  onSelectEvent: (item: Schedule) => void;
  onSelectPreview: (item: SchedulePreview) => void;
}) {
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
              const groups = groupDailyItems(items);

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
