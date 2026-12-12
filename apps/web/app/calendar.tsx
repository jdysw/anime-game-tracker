"use client";

import dynamic from "next/dynamic";
import type { CalendarSeed } from "./calendar-seed";
import { toast } from "sonner";
import { CalendarPlus } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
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
  POLL_INTERVAL_MS,
  VISIBILITY_THROTTLE_MS,
  LIST_RANGE_DAYS,
  calendarDay,
  timeUntilCalendarDayChanges,
  createCalendarSyncController,
  reconcileTimelinePreviews,
} from "./calendar-sync";
import type { CalendarViewScope, ScheduleDetail, SyncBatchResult } from "./calendar-sync";
import {
  bannerVersionLabel,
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

const MonthCalendar = dynamic(() => import("./month-calendar"), { ssr: false });

async function getSchedules(start: string, end: string | null, signal: AbortSignal): Promise<Schedule[]> {
  const query = new URLSearchParams({
    start,
    hide_other_activities: "false",
    include_ongoing_versions: "true",
  });
  if (end) query.set("end", end);
  const response = await fetch("/backend/events?" + query, { signal, cache: "no-store" });
  if (!response.ok) throw new Error();
  return response.json();
}

async function getPreviews(signal: AbortSignal): Promise<SchedulePreview[]> {
  const response = await fetch("/backend/schedule-previews", { signal, cache: "no-store" });
  if (!response.ok) throw new Error();
  return response.json();
}

async function getGames(signal: AbortSignal): Promise<string[]> {
  const response = await fetch("/backend/games", { signal, cache: "no-store" });
  if (!response.ok) throw new Error();
  return response.json();
}

async function getDetail(id: number, signal: AbortSignal): Promise<ScheduleDetail> {
  const response = await fetch("/backend/events/" + id + "/detail", { signal, cache: "no-store" });
  if (!response.ok) throw new Error();
  const data: ScheduleDetail = await response.json();
  if (data?.status === "unavailable") return data;
  if (data?.status !== "available" || data.schedule?.id !== id || !Array.isArray(data.changes) || !data.relations) {
    throw new Error();
  }
  return data;
}

const calendarDateLabel = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "long", day: "numeric", weekday: "short",
});

export function CalendarDateLabel({ initialDate }: { initialDate: string }) {
  const [day, setDay] = useState(initialDate);
  useEffect(() => {
    const refresh = () => setDay(calendarDay());
    refresh();
    const timer = window.setTimeout(refresh, timeUntilCalendarDayChanges());
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [day]);
  return <time dateTime={day}>{calendarDateLabel.format(new Date(day + "T00:00:00+08:00"))}</time>;
}

export default function Calendar({ initialDate: serverDate, seed }: { initialDate: string; seed?: CalendarSeed }) {
  const selectedId = useRef<number | null>(null);
  const [savedFilters, setFilters] = useState<Filters>(emptyFilters);
  const [selected, setSelected] = useState<Schedule | null>(null);
  const [selectedPreview, setSelectedPreview] = useState<SchedulePreview | null>(null);
  const [visibleRange, setVisibleRange] = useState<{ start: string; end: string } | null>(null);
  const [calendarRows, setCalendarRows] = useState<Schedule[] | null>(null);
  const [calendarError, setCalendarError] = useState(false);
  const [view, setView] = useState<"month" | "list">("list");
  const [onlyNext30Days, setOnlyNext30Days] = useState(false);
  const [subscribePreviews, setSubscribePreviews] = useState(false);
  const [initialDate, setCalendarDay] = useState(serverDate);
  const [listRows, setListRows] = useState<Schedule[] | null>(seed?.list ?? null);
  const [listError, setListError] = useState(false);
  const [listSyncHealthy, setListSyncHealthy] = useState(true);
  const [games, setGames] = useState<string[]>(seed?.games ?? []);
  const [schedulePreviews, setSchedulePreviews] = useState<SchedulePreview[]>(seed?.previews ?? []);
  const [changes, setChanges] = useState<ScheduleChange[]>([]);
  const [historyStatus, setHistoryStatus] = useState("");
  const [relations, setRelations] = useState<Relations | null>(null);
  const [agenda, setAgenda] = useState<Schedule[] | null>(seed?.agenda ?? null);
  const [agendaError, setAgendaError] = useState(false);
  const [agendaExpanded, setAgendaExpanded] = useState(false);
  const [agendaView, setAgendaView] = useState<"today" | "upcoming">("today");

  const hydrated = useRef(false);
  const [page, setPage] = useState(0);
  const listFrom = nextDay(initialDate, page * LIST_RANGE_DAYS);
  function changePage(target: number) {
    listRowsRef.current = null;
    setListRows(null);
    setListError(false);
    setPage(target);
  }
  const listEnd = nextDay(listFrom, onlyNext30Days ? 30 : LIST_RANGE_DAYS);
  const scope: CalendarViewScope = useMemo(
    () =>
      view === "list"
        ? { view: "list", listFrom, listEnd }
        : { view: "month", visibleRange },
    [view, listFrom, listEnd, visibleRange],
  );
  const scopeRef = useRef<CalendarViewScope>(scope);
  scopeRef.current = scope;

  const agendaRef = useRef<Schedule[] | null>(seed?.agenda ?? null);
  const listRowsRef = useRef<Schedule[] | null>(seed?.list ?? null);
  const calendarRowsRef = useRef<Schedule[] | null>(null);
  const previewsRef = useRef<SchedulePreview[]>([]);
  const previousPreviewsRef = useRef<SchedulePreview[]>([]);
  const skipInitialListScopeKeyRef = useRef<string | null>(null);
  const syncControllerRef = useRef<ReturnType<typeof createCalendarSyncController> | null>(null);

  const refreshDetail = useCallback(async () => {
    const id = selectedId.current;
    if (id === null) return;
    const result = await syncControllerRef.current?.refreshDetail(id);
    if (!result || selectedId.current !== id) return;
    if (!result.ok) {
      setHistoryStatus("日程详情暂时无法刷新。");
      return;
    }
    if (result.data.status === "unavailable") {
      selectedId.current = null;
      setSelected(null);
      toast.info("该日程已撤下或停止公开。");
      return;
    }
    setSelected(result.data.schedule);
    setChanges(result.data.changes);
    setRelations(result.data.relations);
    setHistoryStatus("");
  }, []);

  const applySyncResult = useCallback((result: SyncBatchResult | null) => {
    if (!result) return;

    if (result.games?.ok) {
      setGames([...new Set(result.games.data)].sort());
    }

    if (result.previews?.ok) {
      previousPreviewsRef.current = previewsRef.current;
      previewsRef.current = result.previews.data;
      setSchedulePreviews(result.previews.data);
    }

    if (result.agenda) {
      if (result.agenda.ok) {
        agendaRef.current = result.agenda.data;
        setAgenda(result.agenda.data);
        setAgendaError(false);
      } else if (agendaRef.current === null) {
        setAgendaError(true);
      }
    }

    if (result.list) {
      if (result.list.ok) {
        listRowsRef.current = result.list.data;
        setListRows(result.list.data);
        setListError(false);
        setListSyncHealthy(true);
      } else {
        setListSyncHealthy(false);
        if (listRowsRef.current === null) {
          setListError(true);
        }
      }
    }

    if (result.calendar) {
      if (result.calendar.ok) {
        calendarRowsRef.current = result.calendar.data;
        setCalendarRows(result.calendar.data);
        setCalendarError(false);
      } else if (calendarRowsRef.current === null) {
        setCalendarError(true);
      }
    }

    if (result.agenda || result.list || result.calendar || result.previews) {
      void refreshDetail();
    }
  }, [refreshDetail]);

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
      if (savedFilters.hiddenGames.length) {
        window.localStorage.setItem("tracker_hidden_games", JSON.stringify(savedFilters.hiddenGames));
      } else {
        window.localStorage.removeItem("tracker_hidden_games");
      }
    } catch {
      // Ignore storage quota or private-mode errors.
    }
    const params = new URLSearchParams();
    if (view !== "list") params.set("view", view);
    if (onlyNext30Days) params.set("range", "30d");
    if (savedFilters.query.trim()) params.set("q", savedFilters.query.trim());
    if (savedFilters.kinds.length) params.set("kinds", savedFilters.kinds.join(","));
    if (savedFilters.games.length) params.set("games", savedFilters.games.join(","));
    const qs = params.toString();
    const target = window.location.pathname + (qs ? "?" + qs : "") + window.location.hash;
    window.history.replaceState(null, "", target);
  }, [savedFilters, view, onlyNext30Days]);

  useEffect(() => {
    const controller = createCalendarSyncController({
      fetchPreviews: getPreviews,
      fetchSchedules: getSchedules,
      fetchGames: getGames,
      fetchDetail: getDetail,
      visibilityThrottleMs: VISIBILITY_THROTTLE_MS,
    });
    syncControllerRef.current = controller;

    const currentScope = scopeRef.current;
    if (currentScope.view === "list") {
      skipInitialListScopeKeyRef.current = `${currentScope.listFrom}|${currentScope.listEnd ?? ""}`;
    } else {
      skipInitialListScopeKeyRef.current = null;
    }

    const run = async (reason: "initial" | "poll" | "visibility") => {
      const day = calendarDay();
      if (day !== initialDate) {
        listRowsRef.current = null;
        setListRows(null);
        agendaRef.current = null;
        setAgenda(null);
        setCalendarDay(day);
        return;
      }
      const result = await controller.sync({
        reason,
        targets: reason === "initial" && seed && initialDate === serverDate ? {
          previews: !seed.previews, games: !seed.games, agenda: !seed.agenda,
          list: currentScope.view === "list" && (!seed.list || listFrom !== serverDate || onlyNext30Days),
          calendar: currentScope.view === "month",
        } : undefined,
        initialDate,
        scope: scopeRef.current,
      });
      applySyncResult(result);
    };

    void run("initial");

    const onInterval = () => {
      if (!document.hidden) {
        void run("poll");
      }
    };
    const onVisibility = () => {
      if (!document.hidden) {
        void run("visibility");
      }
    };

    const timer = window.setInterval(onInterval, POLL_INTERVAL_MS);
    const midnightTimer = window.setTimeout(() => void run("poll"), timeUntilCalendarDayChanges());
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      controller.dispose();
      if (syncControllerRef.current === controller) {
        syncControllerRef.current = null;
      }
      window.clearInterval(timer);
      window.clearTimeout(midnightTimer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [initialDate, applySyncResult]);

  useEffect(() => {
    if (view !== "list") return;
    const scopeKey = `${listFrom}|${listEnd ?? ""}`;
    if (skipInitialListScopeKeyRef.current === scopeKey) {
      skipInitialListScopeKeyRef.current = null;
      return;
    }
    const controller = syncControllerRef.current;
    if (!controller) return;
    void controller
      .sync({
        reason: "scope",
        initialDate,
        scope: { view: "list", listFrom, listEnd },
      })
      .then((result) => applySyncResult(result));
  }, [view, listFrom, listEnd, initialDate, applySyncResult]);

  useEffect(() => {
    if (view !== "month" || !visibleRange) return;
    const controller = syncControllerRef.current;
    if (!controller) return;
    void controller
      .sync({
        reason: "scope",
        initialDate,
        scope: { view: "month", visibleRange },
      })
      .then((result) => applySyncResult(result));
  }, [view, visibleRange, initialDate, applySyncResult]);

  function selectEvent(item: Schedule) {
    selectedId.current = item.id;
    setSelectedPreview(null);
    setSelected(item);
    setChanges([]);
    setRelations(null);
    setHistoryStatus("正在加载日程详情…");
    void refreshDetail();
  }

  function selectPreview(item: SchedulePreview) {
    selectedId.current = null;
    syncControllerRef.current?.cancelDetail();
    setSelected(null);
    setChanges([]);
    setRelations(null);
    setHistoryStatus("");
    setSelectedPreview(item);
  }

  function closeDetail() {
    selectedId.current = null;
    syncControllerRef.current?.cancelDetail();
    setSelected(null);
    setSelectedPreview(null);
  }

  function changeFilters(next: Filters) {
    setAgendaExpanded(false);
    setFilters(next);
  }

  function showList() {
    listRowsRef.current = null;
    setListRows(null);
    setListError(false);
    setView("list");
  }

  function retryChannels(targets: Partial<Record<"previews" | "agenda" | "list" | "calendar", boolean>>) {
    const controller = syncControllerRef.current;
    if (!controller) return;
    void controller
      .sync({
        reason: "manual",
        initialDate,
        scope: scopeRef.current,
        targets,
      })
      .then((result) => applySyncResult(result));
  }

  const allGames = useMemo(() => {
    const trackedScheduleGames = [...(agenda ?? []), ...(listRows ?? []), ...(calendarRows ?? [])]
      .filter(({ kind }) => kind === "banner" || kind === "activity" || kind === "version")
      .map(({ game }) => game);
    return [...new Set([
      ...games,
      ...schedulePreviews.map((item) => item.game),
      ...trackedScheduleGames,
    ])].sort();
  }, [games, schedulePreviews, agenda, listRows, calendarRows]);
  const filters = useMemo(() => ({
    ...savedFilters,
    games: savedFilters.games.filter((game) => allGames.includes(game)),
    hiddenGames: savedFilters.hiddenGames.filter((game) => allGames.includes(game)),
  }), [savedFilters, allGames]);
  const hasFilters = filtersActive(filters);
  const subscriptionParams = new URLSearchParams();
  for (const game of filters.games) subscriptionParams.append("game", game);
  for (const kind of filters.kinds) subscriptionParams.append("kind", kind);
  if (subscribePreviews) subscriptionParams.set("include_previews", "true");
  const subscriptionPath = "/backend/calendar.ics" + (subscriptionParams.size ? "?" + subscriptionParams : "");
  const visiblePreviews = reconcileTimelinePreviews(
    schedulePreviews,
    listRows,
    previousPreviewsRef.current,
    listSyncHealthy,
  ).filter((item) => {
    const day = timelineDay(item, listFrom);
    if (day ? day < listFrom || day >= listEnd
      : item.status !== "official_preview" || item.source !== "星穹铁道国服版本专题") return false;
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
    ?.filter((item) => item.starts_on <= initialDate && (item.end_hint || (item.ends_on || item.starts_on) >= initialDate))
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
        onRetry={() => retryChannels({ agenda: true })}
        onSelectEvent={(item) => void selectEvent(item)}
      />

      <Card id="calendar" className="gap-4 py-4 shadow-xs" aria-labelledby="calendar-title">
        <CardContent className="space-y-4 px-4 sm:px-5">
          <div className="flex flex-wrap items-center gap-2">
            <h2 id="calendar-title" className="text-lg font-extrabold tracking-tight text-foreground">
              日程一览
            </h2>
            <Popover>
              <PopoverTrigger asChild>
                <Button className="order-last ml-auto" variant="outline" size="sm" type="button">
                  <CalendarPlus aria-hidden="true" /> 订阅日历
                </Button>
              </PopoverTrigger>
              <PopoverContent align="end" sideOffset={8} collisionPadding={12} aria-label="订阅选项"
                className="max-w-[calc(100vw-1.5rem)] space-y-3 text-sm">
                <label><input type="checkbox" checked={subscribePreviews}
                  onChange={event => setSubscribePreviews(event.target.checked)} /> 包含预告与预测</label>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" type="button" onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(new URL(subscriptionPath, window.location.origin).href);
                      toast.success("已复制订阅地址");
                    } catch {
                      toast.error("无法复制，可下载 ICS 文件");
                    }
                  }}>复制订阅地址</Button>
                  <Button size="sm" variant="outline" asChild><a href={subscriptionPath} download>下载 ICS</a></Button>
                </div>
              </PopoverContent>
            </Popover>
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
                        listRowsRef.current = null;
                        setListRows(null);
                        setListError(false);
                        setPage(0);
                        setOnlyNext30Days(event.target.checked);
                      }}
                      className="size-3.5 accent-[var(--primary)]"
                    />
                    <span>仅未来 30 天</span>
                  </label>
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

              {!onlyNext30Days && (
                <nav aria-label="日程翻页" className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <Button variant="outline" size="sm" disabled={!page} onClick={() => changePage(page - 1)}>上一页</Button>
                  <span>{listFrom} 至 {nextDay(listEnd, -1)}</span>
                  <Button variant="outline" size="sm" onClick={() => changePage(page + 1)}>后 100 天</Button>
                </nav>
              )}
              {listError ? (
                <p className="py-6 text-sm text-muted-foreground" role="alert">
                  列表暂时无法加载。{" "}
                  <button
                    type="button"
                    onClick={() => retryChannels({ list: true, previews: true })}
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
                <TimelineList
                  months={months}
                  today={initialDate}
                  onSelectEvent={(item) => void selectEvent(item)}
                  onSelectPreview={selectPreview}
                />
              )}
            </>
          ) : (
            <div className="space-y-3">
              {calendarError && (
                <p className="text-sm text-muted-foreground" role="alert">
                  日程暂时无法加载。{" "}
                  <button
                    type="button"
                    onClick={() => retryChannels({ calendar: true })}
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

              <MonthCalendar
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
                  const versionLabel = bannerVersionLabel(schedule);
                  return (
                    <span className={cn("fc-event-inner", badge.tone)}>
                      <span className={cn("fc-game-tag", badge.tone)}>{badge.short}</span>
                      <span className="fc-event-title">
                        {event.title}{versionLabel && " · " + versionLabel}
                      </span>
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
                    calendarRowsRef.current = null;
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
        selectedPreview={selectedPreview}
        initialDate={initialDate}
        relations={relations}
        changes={changes}
        historyStatus={historyStatus}
        onClose={closeDetail}
        onSelectEvent={(item) => void selectEvent(item)}
      />
    </div>
  );
}
