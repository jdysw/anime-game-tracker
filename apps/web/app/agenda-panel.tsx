"use client";

import { ChevronDown, ChevronUp } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { gameBadge } from "./calendar-filters";
import { KIND_BADGE_STYLES, agendaTiming, bannerVersionLabel, scheduleLabel } from "./calendar-types";
import type { Schedule } from "./calendar-types";

export default function AgendaPanel({
  initialDate,
  today,
  upcoming,
  agendaView,
  agendaExpanded,
  agendaError,
  hasFilters,
  onChangeView,
  onToggleExpanded,
  onRetry,
  onSelectEvent,
}: {
  initialDate: string;
  today: Schedule[] | undefined;
  upcoming: Schedule[] | undefined;
  agendaView: "today" | "upcoming";
  agendaExpanded: boolean;
  agendaError: boolean;
  hasFilters: boolean;
  onChangeView: (view: "today" | "upcoming") => void;
  onToggleExpanded: () => void;
  onRetry: () => void;
  onSelectEvent: (item: Schedule) => void;
}) {
  const displayed = agendaView === "today" ? today : upcoming;

  return (
    <Card className="gap-3 py-4 shadow-xs" aria-label="近期日程">
      <CardContent className="space-y-3 px-4 sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex rounded-lg border border-border bg-muted/65 p-0.5" aria-label="日程范围">
            <button
              type="button"
              aria-pressed={agendaView === "today"}
              onClick={() => onChangeView("today")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-semibold transition",
                agendaView === "today"
                  ? "bg-card text-primary shadow-xs"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <span>今日</span>
              {today && (
                <span className="rounded-full bg-secondary px-1.5 text-[11px] font-bold text-primary tabular-nums">
                  {today.length}
                </span>
              )}
            </button>
            <button
              type="button"
              aria-pressed={agendaView === "upcoming"}
              onClick={() => onChangeView("upcoming")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-semibold transition",
                agendaView === "upcoming"
                  ? "bg-card text-primary shadow-xs"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <span>未来 7 天</span>
              {upcoming && (
                <span className="rounded-full bg-secondary px-1.5 text-[11px] font-bold text-primary tabular-nums">
                  {upcoming.length}
                </span>
              )}
            </button>
          </div>

          {!agendaError && displayed && displayed.length > 3 && (
            <button
              type="button"
              aria-expanded={agendaExpanded}
              onClick={onToggleExpanded}
              className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
            >
              <span>{agendaExpanded ? "收起" : "显示全部 " + displayed.length + " 项"}</span>
              {agendaExpanded ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
            </button>
          )}
        </div>

        {agendaError ? (
          <p className="text-sm text-muted-foreground" role="status">
            近期日程暂时无法加载。{" "}
            <button type="button" onClick={onRetry} className="font-semibold text-primary underline underline-offset-2">
              重试
            </button>
          </p>
        ) : !displayed ? (
          <p className="text-sm text-muted-foreground" role="status">
            正在加载日程…
          </p>
        ) : displayed.length ? (
          <ul className="grid grid-cols-1 gap-2 md:grid-cols-3">
            {(agendaExpanded ? displayed : displayed.slice(0, 3)).map((item) => {
              const badge = gameBadge(item.game);
                const versionLabel = bannerVersionLabel(item);
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    data-agenda-id={item.id}
                    onClick={() => onSelectEvent(item)}
                    className="flex h-full w-full flex-col justify-between gap-2 rounded-lg border border-border/80 bg-background/60 px-3 py-2.5 text-left transition hover:border-primary/40 hover:bg-secondary/45"
                  >
                    <div className="space-y-1">
                      <span className="block text-[11px] font-medium text-muted-foreground tabular-nums">
                        {agendaTiming(item, initialDate)}
                      </span>
                      <strong className="line-clamp-2 block text-xs leading-snug font-semibold text-foreground sm:text-[13px]">
                        {item.title}
                      </strong>
                    </div>
                    <span className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={cn(
                          "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-semibold bg-[var(--game-bg)] text-[var(--game-accent)]",
                          badge.tone,
                        )}
                      >
                        <i className="inline-block size-1.5 rounded-full bg-[var(--game-accent)]" aria-hidden="true" />
                        {badge.short}
                      </span>
                      <Badge
                        variant="outline"
                        className={cn("rounded px-1.5 py-0 text-[10px] font-semibold", KIND_BADGE_STYLES[item.kind])}
                      >
                        {scheduleLabel(item)}
                      </Badge>
                        {versionLabel && (
                          <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                            {versionLabel}
                          </span>
                        )}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">
            {hasFilters
              ? "这一时段没有符合条件的日程。"
              : agendaView === "today"
                ? "今天暂无日程。"
                : "未来 7 天暂无已公布的新增日程。"}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
