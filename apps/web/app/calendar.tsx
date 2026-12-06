"use client";

import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import zhCn from "@fullcalendar/core/locales/zh-cn";
import { useEffect, useMemo, useRef, useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import AgendaPanel from "./agenda-panel";
import CalendarFilters, {
  KIND_PRIORITY,
  emptyFilters,
  filtersActive,
  gameBadge,
  matchesSchedule,
} from "./calendar-filters";
import type { Filters, Kind } from "./calendar-filters";
import {
  compareSchedulePriority,
  compareTimelineSameDay,
  nextDay,
  timelineDay,
} from "./calendar-types";
import type {
  Relations,
  Schedule,
  ScheduleChange,
  SchedulePreview,
  TimelineItem,
} from "./calendar-types";
import EventDetailSheet from "./event-detail-sheet";
import TimelineList from "./timeline-list";

async function getSchedules(start: string, end: string | null, signal: AbortSignal): Promise<Schedule[]> {
  const query = new URLSearchParams({ start, hide_other_activities: "false" });
  if (end) query.set("end", end);
  const response = await fetch("/backend/events?" + query, { signal });
  if (!response.ok) throw new Error();
  return response.json();
}

export default function Calendar({ initialDate }: { initialDate: string; initialTime?: string }) {
  const calendar = useRef<FullCalendar>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const [filters, setFilters] = useState<Filters>(emptyFilters);
  const [selected, setSelected] = useState<Schedule | null>(null);
  const [visibleRange, setVisibleRange] = useState<{ start: string; end: string } | null>(null);
  const [calendarRows, setCalendarRows] = useState<Schedule[] | null>(null);
  const [calendarError, setCalendarError] = useState(false);
  const [calendarAttempt, setCalendarAttempt] = useState(0);
  const [view, setView] = useState<"month" | "list">("list");
  const [onlyNext30Days, setOnlyNext30Days] = useState(false);
  const [listRows, setListRows] = useState<Schedule[] | null>(null);
  const [listError, setListError] = useState(false);
  const [listAttempt, setListAttempt] = useState(0);
  const [games, setGames] = useState<string[]>([]);
  const [schedulePreviews, setSchedulePreviews] = useState<SchedulePreview[]>([]);
  const [changes, setChanges] = useState<ScheduleChange[]>([]);
  const [historyStatus, setHistoryStatus] = useState("");
  const [relations, setRelations] = useState<Relations | null>(null);
  const [relationsError, setRelationsError] = useState(false);
  const [agenda, setAgenda] = useState<Schedule[] | null>(null);
  const [agendaError, setAgendaError] = useState(false);
  const [agendaAttempt, setAgendaAttempt] = useState(0);
  const [agendaExpanded, setAgendaExpanded] = useState(false);
  const [agendaView, setAgendaView] = useState<"today" | "upcoming">("today");

  useEffect(() => {
    const request = new AbortController();
    fetch("/backend/games", { signal: request.signal })
      .then((response) => {
        if (!response.ok) throw new Error();
        return response.json() as Promise<string[]>;
      })
      .then((catalog) => {
        if (!request.signal.aborted) setGames([...new Set(catalog)].sort());
      })
      .catch(() => {
        /* Keep empty if the directory is unavailable. */
      });
    return () => request.abort();
  }, []);

  useEffect(() => {
    let request: AbortController | undefined;
    let confirmed: string | undefined;
    const refresh = async () => {
      request?.abort();
      const current = new AbortController();
      request = current;
      try {
        const response = await fetch("/backend/schedule-previews", {
          signal: current.signal,
          cache: "no-store",
        });
        if (!response.ok) return;
        const items: SchedulePreview[] = await response.json();
        if (current.signal.aborted) return;
        const next = items
          .filter((item) => item.status === "confirmed")
          .map((item) => [item.id, item.event_id, item.url, item.starts_on, item.starts_at].join("|"))
          .sort()
          .join();
        if (confirmed !== undefined && confirmed !== next) {
          setAgendaAttempt((value) => value + 1);
          setListAttempt((value) => value + 1);
          setCalendarAttempt((value) => value + 1);
        }
        confirmed = next;
        setSchedulePreviews(items);
      } catch {
        // Keep the previous successful view while the request is unavailable.
      }
    };
    const refreshVisible = () => {
      if (!document.hidden) void refresh();
    };
    void refresh();
    const timer = window.setInterval(refreshVisible, 300_000);
    document.addEventListener("visibilitychange", refreshVisible);
    return () => {
      request?.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshVisible);
    };
  }, []);

  const hydrated = useRef(false);
  const listFrom = initialDate;
  const listEnd = onlyNext30Days ? nextDay(initialDate, 31) : null;

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const validKinds = new Set<Kind>(["launch", "version", "livestream", "banner", "activity"]);
    const nextView = params.get("view");
    if (nextView === "month" || nextView === "week") setView("month");
    else if (nextView === "list") setView("list");
    if (params.get("range") === "30d") setOnlyNext30Days(true);
    let hiddenGames: string[] = [];
    try {
      const saved = JSON.parse(window.localStorage.getItem("tracker_hidden_games") || "[]");
      if (Array.isArray(saved)) {
        hiddenGames = saved.filter((item): item is string => typeof item === "string" && Boolean(item));
      }
    } catch {
      // Ignore invalid localStorage state.
    }
    const kinds =
      params
        .get("kinds")
        ?.split(",")
        .filter((item): item is Kind => validKinds.has(item as Kind)) ?? [];
    const loaded: Filters = {
      query: params.get("q") ?? "",
      kinds: kinds.includes("activity") ? ["activity"] : kinds,
      games: params.get("games")?.split(",").filter(Boolean) ?? [],
      from: "",
      to: "",
      hiddenGames,
    };
    if (filtersActive(loaded) || hiddenGames.length > 0) setFilters(loaded);
    hydrated.current = true;
  }, []);

  useEffect(() => {
    if (!hydrated.current) return;
    try {
      if (filters.hiddenGames.length) {
        window.localStorage.setItem("tracker_hidden_games", JSON.stringify(filters.hiddenGames));
      } else {
        window.localStorage.removeItem("tracker_hidden_games");
      }
    } catch {
      // Ignore storage quota or private-mode errors.
    }
    const params = new URLSearchParams();
    if (view !== "list") params.set("view", view);
    if (onlyNext30Days) params.set("range", "30d");
    if (filters.query.trim()) params.set("q", filters.query.trim());
    if (filters.kinds.length) params.set("kinds", filters.kinds.join(","));
    if (filters.games.length) params.set("games", filters.games.join(","));
    const qs = params.toString();
    const target = window.location.pathname + (qs ? "?" + qs : "") + window.location.hash;
    window.history.replaceState(null, "", target);
  }, [filters, view, onlyNext30Days]);

  useEffect(() => {
    const request = new AbortController();
    getSchedules(initialDate, nextDay(initialDate, 8), request.signal)
      .then((data) => {
        if (!request.signal.aborted) {
          setAgenda(data);
          setAgendaError(false);
        }
      })
      .catch(() => {
        if (!request.signal.aborted) setAgendaError(true);
      });
    return () => request.abort();
  }, [initialDate, agendaAttempt]);

  useEffect(() => {
    if (!visibleRange || view === "list") return;
    const request = new AbortController();
    getSchedules(visibleRange.start, visibleRange.end, request.signal)
      .then((data) => {
        if (!request.signal.aborted) {
          setCalendarRows(data);
          setCalendarError(false);
        }
      })
      .catch(() => {
        if (!request.signal.aborted) setCalendarError(true);
      });
    return () => request.abort();
  }, [visibleRange, calendarAttempt, view]);

  useEffect(() => {
    if (view !== "list") return;
    const request = new AbortController();
    getSchedules(listFrom, listEnd, request.signal)
      .then((data) => {
        if (!request.signal.aborted) {
          setListRows(data);
          setListError(false);
        }
      })
      .catch(() => {
        if (!request.signal.aborted) setListError(true);
      });
    return () => request.abort();
  }, [view, listFrom, listEnd, listAttempt]);

  async function selectEvent(item: Schedule) {
    historyRequest.current?.abort();
    const request = new AbortController();
    historyRequest.current = request;
    setSelected(item);
    setChanges([]);
    setRelations(null);
    setRelationsError(false);
    setHistoryStatus("正在加载变更记录…");
    const visibilityQuery = "?hide_other_activities=false";
    if (item.kind === "version" || item.version) {
      void fetch("/backend/events/" + item.id + "/relations" + visibilityQuery, { signal: request.signal })
        .then((response) => {
          if (!response.ok) throw new Error();
          return response.json() as Promise<Relations>;
        })
        .then((data) => {
          if (!request.signal.aborted) setRelations(data);
        })
        .catch(() => {
          if (!request.signal.aborted) setRelationsError(true);
        });
    }
    try {
      const response = await fetch("/backend/events/" + item.id + "/history" + visibilityQuery, {
        signal: request.signal,
      });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (!request.signal.aborted) {
        setChanges(data);
        setHistoryStatus("");
      }
    } catch {
      if (!request.signal.aborted) setHistoryStatus("变更记录暂时无法加载。");
    }
  }

  function closeDetail() {
    historyRequest.current?.abort();
    setSelected(null);
  }

  function changeFilters(next: Filters) {
    setAgendaExpanded(false);
    setFilters(next);
  }

  function showList() {
    setListRows(null);
    setListError(false);
    setView("list");
  }

  const hasFilters = filtersActive(filters);
  const allGames = [...new Set([...games, ...schedulePreviews.map((item) => item.game)])].sort();
  const visiblePreviews = schedulePreviews.filter((item) => {
    if (item.status === "confirmed") return false;
    const day = timelineDay(item, listFrom);
    if (listEnd && (!day || day >= listEnd)) return false;
    const searchable = (item.title + " " + item.game + " " + item.version).normalize("NFKC").toLowerCase();
    return (
      (!filters.kinds.length || filters.kinds.includes(item.kind)) &&
      (!filters.games.length || filters.games.includes(item.game)) &&
      !filters.hiddenGames.includes(item.game) &&
      filters.query
        .normalize("NFKC")
        .toLowerCase()
        .trim()
        .split(/\s+/)
        .every((term) => searchable.includes(term))
    );
  });

  const events = useMemo(
    () =>
      (calendarRows ?? [])
        .filter((item) => matchesSchedule(item, filters))
        .map((item) => ({
          id: String(item.id),
          title: item.title,
          start: item.starts_on,
          allDay: true,
          end: item.ends_on ? nextDay(item.ends_on) : undefined,
          classNames: ["kind-" + item.kind, gameBadge(item.game).tone],
          interactive: true,
          extendedProps: { schedule: item, kindOrder: KIND_PRIORITY[item.kind] },
        })),
    [calendarRows, filters],
  );

  const filteredAgenda = agenda?.filter((item) => matchesSchedule(item, filters));
  const today = filteredAgenda
    ?.filter((item) => item.starts_on <= initialDate && (item.ends_on || item.starts_on) >= initialDate)
    .sort(
      (left, right) =>
        compareSchedulePriority(left, right) ||
        Number(right.starts_on === initialDate) - Number(left.starts_on === initialDate),
    );
  const upcoming = filteredAgenda
    ?.filter((item) => item.starts_on > initialDate)
    .sort(
      (left, right) => left.starts_on.localeCompare(right.starts_on) || compareSchedulePriority(left, right),
    );

  const months = new Map<string, Map<string, TimelineItem[]>>();
  const matchedList =
    listRows &&
    [...listRows.filter((item) => matchesSchedule(item, filters)), ...visiblePreviews].sort((left, right) => {
      const leftDay = timelineDay(left, listFrom) || "9999-12-31";
      const rightDay = timelineDay(right, listFrom) || "9999-12-31";
      const byDay = leftDay.localeCompare(rightDay);
      if (byDay) return byDay;
      return compareTimelineSameDay(left, right);
    });

  for (const item of matchedList ?? []) {
    const day = timelineDay(item, listFrom);
    const month = day.slice(0, 7);
    const days = months.get(month) ?? new Map<string, TimelineItem[]>();
    const items = days.get(day) ?? [];
    items.push(item);
    days.set(day, items);
    months.set(month, days);
  }

  return (
    <div className="space-y-4">
      <CalendarFilters filters={filters} games={allGames} onChange={changeFilters} />

      <AgendaPanel
        initialDate={initialDate}
        today={today}
        upcoming={upcoming}
        agendaView={agendaView}
        agendaExpanded={agendaExpanded}
        agendaError={agendaError}
        hasFilters={hasFilters}
        onChangeView={(nextView) => {
          setAgendaView(nextView);
          setAgendaExpanded(false);
        }}
        onToggleExpanded={() => setAgendaExpanded((value) => !value)}
        onRetry={() => setAgendaAttempt((value) => value + 1)}
        onSelectEvent={(item) => void selectEvent(item)}
      />

      <Card id="calendar" className="gap-4 py-4 shadow-xs" aria-labelledby="calendar-title">
        <CardContent className="space-y-4 px-4 sm:px-5">
          <div className="flex items-center justify-between gap-2">
            <h2 id="calendar-title" className="text-lg font-extrabold tracking-tight text-foreground">
              日程一览
            </h2>
            {view === "list" && matchedList && !listError && (
              <span className="text-xs font-medium text-muted-foreground tabular-nums" role="status">
                {matchedList.length} 项
              </span>
            )}
            {view !== "list" && calendarRows && !calendarError && (
              <span className="text-xs font-medium text-muted-foreground tabular-nums" role="status">
                {events.length} 项
              </span>
            )}
          </div>

          {view === "list" ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 pb-3">
                <div className="flex flex-wrap items-center gap-2.5" aria-label="列表显示范围">
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-foreground">
                    <input
                      type="checkbox"
                      checked={onlyNext30Days}
                      onChange={(event) => {
                        setListRows(null);
                        setListError(false);
                        setOnlyNext30Days(event.target.checked);
                      }}
                      className="size-3.5 accent-[var(--primary)]"
                    />
                    <span>仅未来 30 天</span>
                  </label>
                  <span className="text-xs text-muted-foreground">
                    {onlyNext30Days ? "展示今日起 30 天内日程" : "展示今日起全部未来日程"}
                  </span>
                </div>

                <div className="inline-flex rounded-lg border border-border bg-muted/65 p-0.5" aria-label="视图切换">
                  <button
                    type="button"
                    aria-pressed="true"
                    className="rounded-md bg-card px-3 py-1 text-xs font-semibold text-primary shadow-xs"
                  >
                    列表
                  </button>
                  <button
                    type="button"
                    onClick={() => setView("month")}
                    className="rounded-md px-3 py-1 text-xs font-semibold text-muted-foreground transition hover:text-foreground"
                  >
                    日历
                  </button>
                </div>
              </div>

              {listError ? (
                <p className="py-6 text-sm text-muted-foreground" role="alert">
                  列表暂时无法加载。{" "}
                  <button
                    type="button"
                    onClick={() => setListAttempt((value) => value + 1)}
                    className="font-semibold text-primary underline underline-offset-2"
                  >
                    重试
                  </button>
                </p>
              ) : !matchedList ? (
                <p className="py-6 text-sm text-muted-foreground" role="status">
                  正在加载日程…
                </p>
              ) : !matchedList.length ? (
                <p className="py-6 text-sm text-muted-foreground" role="status">
                  所选日期内没有符合条件的日程。
                </p>
              ) : (
                <TimelineList months={months} onSelectEvent={(item) => void selectEvent(item)} />
              )}
            </>
          ) : (
            <div className="space-y-3">
              {calendarError && (
                <p className="text-sm text-muted-foreground" role="alert">
                  日程暂时无法加载。{" "}
                  <button
                    type="button"
                    onClick={() => setCalendarAttempt((value) => value + 1)}
                    className="font-semibold text-primary underline underline-offset-2"
                  >
                    重试
                  </button>
                </p>
              )}
              {!calendarError && calendarRows === null && (
                <p className="text-sm text-muted-foreground" role="status">
                  正在加载日历…
                </p>
              )}
              {!calendarError && calendarRows && !events.length && (
                <p className="text-sm text-muted-foreground" role="status">
                  {hasFilters ? "当前视图没有符合条件的日程。" : "这一时段暂无日程。"}
                </p>
              )}

              <FullCalendar
                ref={calendar}
                plugins={[dayGridPlugin]}
                locale={zhCn}
                initialDate={initialDate}
                initialView="dayGridMonth"
                timeZone="Asia/Shanghai"
                height="auto"
                dayMaxEvents={3}
                moreLinkText={(count) => "+" + count}
                eventOrder="kindOrder,start,title"
                customButtons={{ scheduleList: { text: "列表", click: showList } }}
                headerToolbar={{ left: "title", center: "prev,next today", right: "scheduleList,dayGridMonth" }}
                views={{ dayGridMonth: { buttonText: "日历" } }}
                eventContent={({ event }) => {
                  const schedule = event.extendedProps.schedule as Schedule;
                  const badge = gameBadge(schedule.game);
                  return (
                    <span className={cn("fc-event-inner", badge.tone)}>
                      <span className={cn("fc-game-tag", badge.tone)}>{badge.short}</span>
                      <span className="fc-event-title">{event.title}</span>
                    </span>
                  );
                }}
                eventClick={({ event, jsEvent }) => {
                  jsEvent.preventDefault();
                  void selectEvent(event.extendedProps.schedule as Schedule);
                }}
                datesSet={({ startStr, endStr }) => {
                  setView("month");
                  const start = startStr.slice(0, 10);
                  const end = endStr.slice(0, 10);
                  if (start !== visibleRange?.start || end !== visibleRange?.end) {
                    setCalendarRows(null);
                    setCalendarError(false);
                    setVisibleRange({ start, end });
                  }
                }}
                events={events}
              />
            </div>
          )}
        </CardContent>
      </Card>

      <EventDetailSheet
        selected={selected}
        initialDate={initialDate}
        relations={relations}
        relationsError={relationsError}
        changes={changes}
        historyStatus={historyStatus}
        onClose={closeDetail}
        onSelectEvent={(item) => void selectEvent(item)}
      />
    </div>
  );
}
