"use client";

import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import zhCn from "@fullcalendar/core/locales/zh-cn";
import Image from "next/image";
import { useEffect, useMemo, useRef, useState } from "react";
import CalendarFilters, { KIND_PRIORITY, emptyFilters, filtersActive, gameBadge, labels, matchesSchedule } from "./calendar-filters";
import type { Filters, Kind, Timing } from "./calendar-filters";
type Evidence = { title: string; url: string; observed_at: string; excerpt: string | null };
type VersionRef = { id: number; title: string; number: string | null };
type Schedule = {
  id: number; title: string; kind: Kind; starts_on: string; ends_on: string | null;
  starts_at: string | null; ends_at: string | null;
  game: string; source?: string; evidence: Evidence; active: boolean;
  icon_url?: string | null;
  version?: VersionRef | null; version_phase?: string | null;
  activity_type?: "banner" | "other" | null;
};
type Relations = { version: Schedule | null; activities: Schedule[]; phases: Schedule[]; sources: Evidence[] };
type SchedulePreview = {
  id: string; game: string; version: string; phase: string; pool?: string; kind: "banner" | "version"; title: string;
  status: "forecast" | "official_preview" | "confirmed"; estimate: string | null;
  estimated_on: string | null; announced_on: string | null;
  source: string; url: string; event_id: number | null; starts_on: string | null; starts_at: string | null;
};
type TimelineItem = Schedule | SchedulePreview;
type ScheduleChange = Omit<Schedule, "game"> & {
  related_sources: (Evidence & { id: number; source: string })[];
};

function nextDay(day: string, days = 1) {
  const value = new Date(day + "T00:00:00Z");
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

function dateRange(item: Pick<Schedule, "starts_on" | "ends_on" | "starts_at" | "ends_at">) {
  const start = item.starts_at ? item.starts_on + " " + item.starts_at : item.starts_on;
  if (!item.ends_on) return start;
  if (item.ends_on !== item.starts_on) {
    return start + " 至 " + item.ends_on + (item.ends_at ? " " + item.ends_at : "");
  }
  if (!item.ends_at) return start;
  return item.starts_at ? start + "–" + item.ends_at : start + " 截至 " + item.ends_at;
}

function shortDate(day: string) {
  const [, month, date] = day.split("-");
  return Number(month) + "月" + Number(date) + "日";
}

function daysBetween(from: string, to: string) {
  const a = new Date(from + "T00:00:00Z").getTime();
  const b = new Date(to + "T00:00:00Z").getTime();
  return Math.round((b - a) / 86_400_000);
}

function detailStatus(item: Schedule, today: string): { label: string; tone: "active" | "upcoming" | "ended" } {
  const end = item.ends_on || item.starts_on;
  if (end < today) return { label: "已结束", tone: "ended" };
  if (item.starts_on > today) {
    const diff = daysBetween(today, item.starts_on);
    return { label: diff === 1 ? "明日开启" : `${diff} 天后开启`, tone: "upcoming" };
  }
  if (item.ends_on && item.ends_on > today) {
    const left = daysBetween(today, item.ends_on);
    return { label: `进行中 · 剩 ${left} 天`, tone: "active" };
  }
  if (item.ends_on === today) return { label: "今日截止", tone: "active" };
  return { label: "今日进行", tone: "active" };
}

function agendaTiming(item: Schedule, today: string) {
  if (item.starts_on === today && item.ends_on === today && item.starts_at && item.ends_at) {
    return item.starts_at + "–" + item.ends_at;
  }
  if (item.starts_on === today && item.starts_at) return item.starts_at + " 开始";
  if (item.ends_on === today) return (item.ends_at || "今日") + " 截止";
  if (item.starts_on < today) return item.ends_on ? "持续至 " + shortDate(item.ends_on) : "进行中";
  return shortDate(item.starts_on) + (item.starts_at ? " " + item.starts_at : "");
}

function displayTitle(title: string) {
  return title.replace(/^\[(?:明日方舟|活动预告)\]/, "");
}

function sourceUrl(value: string) {
  try {
    const url = new URL(value);
    if (url.protocol === "https:" || url.protocol === "http:") return url.href;
  } catch {
    // Missing or malformed sources still allow access to the site details.
  }
  return "";
}

async function getSchedules(start: string, end: string | null, signal: AbortSignal): Promise<Schedule[]> {
  const query = new URLSearchParams({ start, hide_other_activities: "false" });
  if (end) query.set("end", end);
  const response = await fetch("/backend/events?" + query, { signal });
  if (!response.ok) throw new Error();
  return response.json();
}

function monthLabel(month: string) {
  const [year, value] = month.split("-");
  return year + "年" + Number(value) + "月";
}

function scheduleLabel(item: Schedule) {
  return item.version_phase || labels[item.kind];
}

function compareSchedulePriority(left: Schedule, right: Schedule) {
  return (KIND_PRIORITY[left.kind] - KIND_PRIORITY[right.kind])
    || (left.starts_at ?? "").localeCompare(right.starts_at ?? "")
    || left.id - right.id;
}

function phaseRank(phase: string) {
  if (phase === "上半" || phase === "第一期") return 0;
  if (phase === "下半" || phase === "第二期") return 1;
  return 2;
}

function poolRank(pool?: string) {
  if (pool === "role") return 0;
  if (pool === "weapon") return 1;
  return 2;
}

function compareTimelineSameDay(left: TimelineItem, right: TimelineItem) {
  const byKind = KIND_PRIORITY[left.kind] - KIND_PRIORITY[right.kind];
  if (byKind) return byKind;
  if ("evidence" in left && "evidence" in right) return compareSchedulePriority(left, right);
  const byConfirmed = Number("evidence" in right) - Number("evidence" in left);
  if (byConfirmed) return byConfirmed;
  const a = left as SchedulePreview;
  const b = right as SchedulePreview;
  return a.game.localeCompare(b.game, "zh-CN")
    || (phaseRank(a.phase) - phaseRank(b.phase))
    || (poolRank(a.pool) - poolRank(b.pool))
    || a.id.localeCompare(b.id);
}

const weekdayLabel = new Intl.DateTimeFormat("zh-CN", { weekday: "short", timeZone: "UTC" });
const monthAbbr = new Intl.DateTimeFormat("en", { month: "short", timeZone: "UTC" });

function timelineTiming(item: Schedule, day: string) {
  if (item.starts_on < day) return dateRange(item);
  const start = item.starts_at || "";
  if (item.ends_on && item.ends_on !== day) {
    return [start, "至 " + shortDate(item.ends_on), item.ends_at].filter(Boolean).join(" ");
  }
  if (item.ends_at) return start ? start + "–" + item.ends_at : item.ends_at + " 截止";
  return start;
}

function timelineDay(item: TimelineItem, today: string) {
  if ("evidence" in item) return item.starts_on < today ? today : item.starts_on;
  const day = item.announced_on || item.estimated_on;
  return day && day >= today ? day : "";
}

function TimelineIcon({ game, iconUrl }: { game: string; iconUrl?: string | null }) {
  const badge = gameBadge(game);
  return <span className="timeline-game-icon" aria-hidden="true">
    {badge.short.slice(0, 2)}
    {iconUrl ? <img src={iconUrl} width={40} height={40} alt="" loading="lazy"
      referrerPolicy="no-referrer" onError={event => { event.currentTarget.hidden = true; }} /> :
      badge.tone !== "game-other" && badge.tone !== "game-launch" && <Image
        src={"/game-icons/" + badge.tone.slice(5) + ".webp"} width={40} height={40} alt="" unoptimized
        onError={event => { event.currentTarget.hidden = true; }} />}
  </span>;
}

export default function Calendar({ initialDate, initialTime }: { initialDate: string; initialTime: string }) {
  const calendar = useRef<FullCalendar>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const detailHeading = useRef<HTMLHeadingElement>(null);
  const drawer = useRef<HTMLDialogElement>(null);
  const lastTrigger = useRef<HTMLElement | null>(null);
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
  const [now, setNow] = useState(initialDate + "T" + initialTime);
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
      .then(response => {
        if (!response.ok) throw new Error();
        return response.json() as Promise<string[]>;
      })
      .then(catalog => {
        if (!request.signal.aborted) setGames([...new Set(catalog)].sort());
      })
      .catch(() => { /* Keep empty if the directory is unavailable. */ });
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
        const response = await fetch("/backend/schedule-previews", { signal: current.signal, cache: "no-store" });
        if (!response.ok) return;
        const items: SchedulePreview[] = await response.json();
        if (current.signal.aborted) return;
        const next = items.filter(item => item.status === "confirmed")
          .map(item => [item.id, item.event_id, item.url, item.starts_on, item.starts_at].join("|")).sort().join();
        if (confirmed !== undefined && confirmed !== next) {
          setAgendaAttempt(value => value + 1);
          setListAttempt(value => value + 1);
          setCalendarAttempt(value => value + 1);
        }
        confirmed = next;
        setSchedulePreviews(items);
      } catch {
        // Keep the previous successful view while the request is unavailable.
      }
    };
    const refreshVisible = () => { if (!document.hidden) void refresh(); };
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
    const validTimings = new Set<Timing>(["", "upcoming", "active", "ended"]);
    const nextView = params.get("view");
    if (nextView === "month" || nextView === "week") setView("month");
    else if (nextView === "list") setView("list");
    if (params.get("range") === "30d") setOnlyNext30Days(true);
    const timing = (params.get("timing") ?? "") as Timing;
    let hiddenGames: string[] = [];
    try {
      const saved = JSON.parse(window.localStorage.getItem("tracker_hidden_games") || "[]");
      if (Array.isArray(saved)) hiddenGames = saved.filter((item): item is string => typeof item === "string" && Boolean(item));
    } catch {
      // Ignore invalid localStorage state.
    }
    const kinds = params.get("kinds")?.split(",").filter((item): item is Kind => validKinds.has(item as Kind)) ?? [];
    const loaded: Filters = {
      query: params.get("q") ?? "",
      kinds: kinds.includes("activity") ? ["activity"] : kinds,
      games: (params.get("games")?.split(",").filter(Boolean) ?? []),
      timing: validTimings.has(timing) ? timing : "",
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
    if (filters.timing) params.set("timing", filters.timing);
    const qs = params.toString();
    const target = window.location.pathname + (qs ? "?" + qs : "") + window.location.hash;
    window.history.replaceState(null, "", target);
  }, [filters, view, onlyNext30Days]);

  useEffect(() => {
    const formatter = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    });
    const clock = window.setInterval(() => setNow(formatter.format(new Date()).replace(" ", "T")), 30000);
    return () => window.clearInterval(clock);
  }, []);

  useEffect(() => {
    const request = new AbortController();
    getSchedules(initialDate, nextDay(initialDate, 8), request.signal)
      .then(data => {
        if (!request.signal.aborted) {
          setAgenda(data); setAgendaError(false);
        }
      })
      .catch(() => { if (!request.signal.aborted) setAgendaError(true); });
    return () => request.abort();
  }, [initialDate, agendaAttempt]);

  useEffect(() => {
    if (!visibleRange || view === "list") return;
    const request = new AbortController();
    getSchedules(visibleRange.start, visibleRange.end, request.signal)
      .then(data => {
        if (!request.signal.aborted) {
          setCalendarRows(data); setCalendarError(false);
        }
      })
      .catch(() => { if (!request.signal.aborted) setCalendarError(true); });
    return () => request.abort();
  }, [visibleRange, calendarAttempt, view]);

  useEffect(() => {
    if (view !== "list") return;
    const request = new AbortController();
    getSchedules(listFrom, listEnd, request.signal).then(data => {
      if (!request.signal.aborted) {
        setListRows(data);
        setListError(false);
      }
    }).catch(() => { if (!request.signal.aborted) setListError(true); });
    return () => request.abort();
  }, [view, listFrom, listEnd, listAttempt]);

  useEffect(() => {
    if (!selected) return;
    if (drawer.current && !drawer.current.open) drawer.current.showModal();
    detailHeading.current?.focus({ preventScroll: true });
  }, [selected]);

  async function selectEvent(item: Schedule) {
    if (!drawer.current?.open) {
      lastTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    }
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
        .then(response => {
          if (!response.ok) throw new Error();
          return response.json() as Promise<Relations>;
        })
        .then(data => { if (!request.signal.aborted) setRelations(data); })
        .catch(() => { if (!request.signal.aborted) setRelationsError(true); });
    }
    try {
      const response = await fetch("/backend/events/" + item.id + "/history" + visibilityQuery, { signal: request.signal });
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
    drawer.current?.close();
    setSelected(null);
    const trigger = lastTrigger.current;
    requestAnimationFrame(() => {
      const restored = trigger?.dataset.agendaId
        ? document.querySelector<HTMLElement>('[data-agenda-id="' + trigger.dataset.agendaId + '"]')
        : trigger;
      restored?.focus({ preventScroll: true });
    });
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
  const allGames = [...new Set([...games, ...schedulePreviews.map(item => item.game)])].sort();
  const visiblePreviews = schedulePreviews.filter(item => {
    if (item.status === "confirmed") return false;
    const day = timelineDay(item, listFrom);
    if (listEnd && (!day || day >= listEnd)) return false;
    const searchable = (item.title + " " + item.game + " " + item.version).normalize("NFKC").toLowerCase();
    return (!filters.kinds.length || filters.kinds.includes(item.kind))
      && (!filters.timing || filters.timing === "upcoming")
      && (!filters.games.length || filters.games.includes(item.game))
      && !filters.hiddenGames.includes(item.game)
      && filters.query.normalize("NFKC").toLowerCase().trim().split(/\s+/).every(term => searchable.includes(term));
  });
  const events = useMemo(() => (calendarRows ?? []).filter(item => matchesSchedule(item, filters, now))
    .map(item => ({
      id: String(item.id), title: displayTitle(item.title), start: item.starts_on, allDay: true,
      end: item.ends_on ? nextDay(item.ends_on) : undefined,
      classNames: ["kind-" + item.kind, gameBadge(item.game).tone],
      interactive: true, extendedProps: { schedule: item, kindOrder: KIND_PRIORITY[item.kind] },
    })), [calendarRows, filters, now]);
  const filteredAgenda = agenda?.filter(item => matchesSchedule(item, filters, now));
  const today = filteredAgenda?.filter(item => item.starts_on <= initialDate && (item.ends_on || item.starts_on) >= initialDate)
    .sort((left, right) => compareSchedulePriority(left, right)
      || Number(right.starts_on === initialDate) - Number(left.starts_on === initialDate));
  const upcoming = filteredAgenda?.filter(item => item.starts_on > initialDate)
    .sort((left, right) => left.starts_on.localeCompare(right.starts_on) || compareSchedulePriority(left, right));
  const displayed = agendaView === "today" ? today : upcoming;
  const months = new Map<string, Map<string, TimelineItem[]>>();
  const matchedList = listRows && [
    ...listRows.filter(item => matchesSchedule(item, filters, now)),
    ...visiblePreviews,
  ]
    .sort((left, right) => {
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

  function agendaList(items: Schedule[]) {
    return <ul className="agenda-list">{items.map(item => {
      const badge = gameBadge(item.game);
      return <li key={item.id}>
        <button type="button" className="agenda-entry" data-agenda-id={item.id} onClick={() => void selectEvent(item)}>
          <span className="agenda-meta">{agendaTiming(item, initialDate)}</span>
          <strong>{displayTitle(item.title)}</strong>
          <span className="agenda-tags">
            <span className={"game-chip " + badge.tone}><i className="game-dot" aria-hidden="true" />{badge.short}</span>
          <span className={"agenda-kind kind-" + item.kind}>{scheduleLabel(item)}</span>
          </span>
        </button>
      </li>;
    })}</ul>;
  }

  return <div className="calendar-workspace">
    <CalendarFilters filters={filters} games={allGames} onChange={changeFilters} />
    <section className="agenda-section" aria-label="近期日程">
      <div className="agenda-heading">
        <div className="agenda-tabs" aria-label="日程范围">
          <button type="button" aria-pressed={agendaView === "today"} onClick={() => {
            setAgendaView("today"); setAgendaExpanded(false);
          }}>今日{today && <span>{today.length}</span>}</button>
          <button type="button" aria-pressed={agendaView === "upcoming"} onClick={() => {
            setAgendaView("upcoming"); setAgendaExpanded(false);
          }}>未来 7 天{upcoming && <span>{upcoming.length}</span>}</button>
        </div>
        {!agendaError && displayed && displayed.length > 3 && <button className="agenda-expand" type="button"
          aria-expanded={agendaExpanded} onClick={() => setAgendaExpanded(value => !value)}>
          {agendaExpanded ? "收起" : "显示全部 " + displayed.length + " 项"}
        </button>}
      </div>
      {agendaError ? <p className="agenda-empty" role="status">近期日程暂时无法加载。 <button onClick={() => setAgendaAttempt(value => value + 1)}>重试</button></p> :
        !displayed ? <p className="agenda-empty" role="status">正在加载日程…</p> :
        displayed.length ? agendaList(agendaExpanded ? displayed : displayed.slice(0, 3)) :
        <p className="agenda-empty">{hasFilters ? "这一时段没有符合条件的日程。" :
          agendaView === "today" ? "今天暂无日程。" : "未来 7 天暂无已公布的新增日程。"}</p>}
    </section>
    <section className={"calendar-panel" + (view === "list" ? " calendar-panel-timeline" : "")}
      id="calendar" aria-labelledby="calendar-title">
      <div className="calendar-panel-head">
      <h2 id="calendar-title">日程一览</h2>
      {view === "list" && matchedList && !listError && <span className="calendar-count" role="status">{matchedList.length} 项</span>}
      {view !== "list" && calendarRows && !calendarError && <span className="calendar-count" role="status">{events.length} 项</span>}
      </div>
      {view === "list" ? <>
        <div className="schedule-list-toolbar">
          <div className="schedule-list-range" aria-label="列表显示范围">
            <label className="list-range-toggle">
              <input type="checkbox" checked={onlyNext30Days} onChange={event => {
                setListRows(null);
                setListError(false);
                setOnlyNext30Days(event.target.checked);
              }} />
              仅未来 30 天
            </label>
            <span className="list-range-hint">{onlyNext30Days ? "展示今日起 30 天内日程" : "展示今日起全部未来日程"}</span>
          </div>
          <div className="schedule-list-views" aria-label="视图切换">
            <button type="button" aria-pressed="true">列表</button>
            <button type="button" onClick={() => setView("month")}>日历</button>
          </div>
        </div>
        {listError ? <p className="calendar-message" role="alert">列表暂时无法加载。 <button onClick={() => setListAttempt(value => value + 1)}>重试</button></p> :
          !matchedList ? <p className="calendar-message" role="status">正在加载日程…</p> :
          !matchedList.length ? <p className="calendar-message" role="status">所选日期内没有符合条件的日程。</p> :
          <div className="schedule-months">{[...months].map(([month, days]) => <section key={month} aria-label={month ? monthLabel(month) : "日期待公布"}>
            {month && <h3 className="timeline-month">
              <span>{Number(month.slice(5))}月</span>
              <small>{monthAbbr.format(new Date(month + "-01T00:00:00Z"))} · {month.slice(0, 4)}</small>
            </h3>}
            <ol className="timeline-days">{[...days].map(([day, items]) => {
              const weekday = day && weekdayLabel.format(new Date(day + "T00:00:00Z"));
              return <li className="timeline-day" key={day}>
                {day ? <time className="timeline-date" dateTime={day} aria-label={shortDate(day) + " " + weekday}>
                  <strong>{day.slice(-2)}</strong><span>{weekday}</span>
                </time> : <span className="timeline-date"><span>日期待公布</span></span>}
                <ul className="timeline-cards">{items.map(item => {
                  const badge = gameBadge(item.game);
                  if (!("evidence" in item)) {
                    const href = sourceUrl(item.url);
                    return <li key={item.id} className={"timeline-card timeline-preview " + badge.tone}>
                      <a className="timeline-card-main" href={href || undefined} target="_blank" rel="noopener noreferrer">
                        <TimelineIcon game={item.game} />
                        <span className="timeline-card-copy">
                          <span className="timeline-card-meta">
                            <span>{item.game} {item.version}{item.phase && " · " + item.phase}</span>
                            <span className={"timeline-kind" + (item.kind === "banner" ? " timeline-kind-banner" : "")}>
                              {labels[item.kind]}
                            </span>
                            <span className={item.status === "forecast" ? "timeline-kind timeline-forecast" : "timeline-kind"}>
                              {item.status === "forecast" ? "预测" : "官方预告"}
                            </span>
                          </span>
                          <strong>{item.title}</strong>
                          <span className="timeline-event-time">
                            {item.announced_on ? shortDate(item.announced_on) : item.estimate || "日期待公布"} · {item.source}
                          </span>
                        </span>
                      </a>
                    </li>;
                  }
                  const href = sourceUrl(item.evidence.url);
                  const timing = timelineTiming(item, day);
                  return <li key={item.id} className={"timeline-card " + badge.tone}>
                    <button className="timeline-card-main" type="button" onClick={() => void selectEvent(item)}>
                      <TimelineIcon game={item.game} iconUrl={item.icon_url} />
                      <span className="timeline-card-copy">
                        <span className="timeline-card-meta">
                          <span>{item.game}</span>
                          <span className={"timeline-kind" + (
                            item.kind === "launch" ? " timeline-kind-launch"
                              : item.kind === "livestream" ? " timeline-kind-livestream"
                                : item.kind === "banner" ? " timeline-kind-banner" : ""
                          )}>
                            {scheduleLabel(item)}
                          </span>
                          {(item.kind === "activity" || item.kind === "banner") && item.version && <span className="timeline-version" title={item.version.title}>
                            {item.version.number ? item.version.number + " 版本同期" : "版本同期"}
                          </span>}
                        </span>
                        <strong>{displayTitle(item.title)}</strong>
                        {timing && <span className="timeline-event-time">{timing}</span>}
                      </span>
                    </button>
                    {href && <a className="timeline-source" href={href} target="_blank" rel="noopener noreferrer"
                      title="打开官方公告" aria-label={"打开官方公告：" + item.title}>↗</a>}
                  </li>;
                })}</ul>
              </li>;
            })}</ol>
          </section>)}</div>}
      </> : <>
      {calendarError && <p className="calendar-message" role="alert">日程暂时无法加载。 <button onClick={() => setCalendarAttempt(value => value + 1)}>重试</button></p>}
      {!calendarError && calendarRows === null && <p className="calendar-message" role="status">正在加载日历…</p>}
      {!calendarError && calendarRows && !events.length && <p className="calendar-message" role="status">
        {hasFilters ? "当前视图没有符合条件的日程。" : "这一时段暂无日程。"}
      </p>}
      <FullCalendar ref={calendar} plugins={[dayGridPlugin]} locale={zhCn}
        initialDate={initialDate} initialView="dayGridMonth" timeZone="Asia/Shanghai" height="auto"
        dayMaxEvents={3} moreLinkText={count => "+" + count}
        eventOrder="kindOrder,start,title"
        customButtons={{ scheduleList: { text: "列表", click: showList } }}
        headerToolbar={{ left: "title", center: "prev,next today", right: "scheduleList,dayGridMonth" }}
        views={{ dayGridMonth: { buttonText: "日历" } }}
        eventContent={({ event }) => {
          const schedule = event.extendedProps.schedule as Schedule;
          const badge = gameBadge(schedule.game);
          return <span className="fc-event-inner">
            <span className={"fc-game-tag " + badge.tone}>{badge.short}</span>
            <span className="fc-event-title">{event.title}</span>
          </span>;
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
      </>}
    </section>
    <dialog className="calendar-dialog" ref={drawer} aria-labelledby="detail-title"
      onCancel={event => { event.preventDefault(); closeDetail(); }}
      onClick={event => { if (event.target === event.currentTarget) closeDetail(); }}>
    {selected && (() => {
      const status = detailStatus(selected, initialDate);
      const badge = gameBadge(selected.game);
      const officialHref = sourceUrl(selected.evidence.url);
      return <section className={"details " + badge.tone}>
        <header className="detail-header">
          <div className="detail-header-top">
            <div className="detail-identity">
              <TimelineIcon game={selected.game} iconUrl={selected.icon_url} />
              <div className="detail-identity-meta">
                <div className="detail-badges">
                  <span className={"game-chip " + badge.tone}>
                    <i className="game-dot" aria-hidden="true" />{selected.game}
                  </span>
                  <span className={"agenda-kind kind-" + selected.kind}>{scheduleLabel(selected)}</span>
                  <span className={"detail-status-pill is-" + status.tone}>{status.label}</span>
                </div>
                {selected.source && <span className="detail-source-name">{selected.source}</span>}
              </div>
            </div>
            <button type="button" className="detail-close" onClick={closeDetail} aria-label="关闭日程详情">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
                <path d="M18 6L6 18M6 6l12 12" />
              </svg>
            </button>
          </div>
          <h2 id="detail-title" ref={detailHeading} tabIndex={-1}>{displayTitle(selected.title)}</h2>
        </header>

        <div className="detail-body">
          <div className="detail-schedule-card">
            <div className="detail-schedule-grid">
              <div>
                <span className="detail-field-label">{selected.ends_on ? "开始时间（北京时间）" : "日程日期（北京时间）"}</span>
                <strong className="detail-field-value">
                  {selected.starts_on}{selected.starts_at ? " " + selected.starts_at : ""}
                </strong>
              </div>
              {selected.ends_on && <div>
                <span className="detail-field-label">结束时间</span>
                <strong className="detail-field-value">
                  {selected.ends_on}{selected.ends_at ? " " + selected.ends_at : ""}
                </strong>
              </div>}
            </div>
            {selected.evidence.excerpt && <div className="detail-excerpt-box">
              <span className="detail-field-label">官方原文摘录</span>
              <blockquote className="detail-excerpt">{selected.evidence.excerpt}</blockquote>
            </div>}
          </div>

          {relationsError && <p className="detail-note" role="status">关联日程暂时无法加载。</p>}

          {relations?.version && <section className="detail-section">
            <h3>所属版本</h3>
            <button type="button" className="detail-related-event"
              onClick={() => relations.version && void selectEvent(relations.version)}>
              <span className="detail-related-copy">
                <strong>{displayTitle(relations.version.title)}</strong>
                <span>{dateRange(relations.version)}</span>
              </span>
              <span className="detail-related-arrow" aria-hidden="true">›</span>
            </button>
          </section>}

          {relations && relations.phases.length > 0 && <section className="detail-section">
            <h3>版本阶段</h3>
            <ul className="detail-related-list">{relations.phases.map(phase => <li key={phase.id}>
              <button type="button" className="detail-related-event" onClick={() => void selectEvent(phase)}>
                <span className="detail-related-copy">
                  <strong>{displayTitle(phase.title)}</strong>
                  <span>{dateRange(phase)}</span>
                </span>
                <span className="detail-related-arrow" aria-hidden="true">›</span>
              </button>
            </li>)}</ul>
          </section>}

          {relations && relations.activities.length > 0 && <section className="detail-section">
            <h3>同期活动与卡池（{relations.activities.length}）</h3>
            <ul className="detail-related-list">{relations.activities.map(activity => <li key={activity.id}>
              <button type="button" className="detail-related-event" onClick={() => void selectEvent(activity)}>
                <span className="detail-related-copy">
                  <strong>{displayTitle(activity.title)}</strong>
                  <span>{dateRange(activity)}</span>
                </span>
                <span className="detail-related-arrow" aria-hidden="true">›</span>
              </button>
            </li>)}</ul>
          </section>}

          {relations && relations.sources.length > 0 && <section className="detail-section">
            <h3>同版本公告</h3>
            <ul className="detail-links-list">{relations.sources.map(source => <li key={source.url}>
              <a href={sourceUrl(source.url)} target="_blank" rel="noopener noreferrer">
                <span>{source.title}</span>
                <span aria-hidden="true">↗</span>
              </a>
            </li>)}</ul>
          </section>}

          <section className="detail-section">
            <h3>变更记录</h3>
            {historyStatus && <p className="detail-note" role="status">{historyStatus}</p>}
            {changes.length > 0 && <ol className="detail-history-list">{changes.map((change) => <li key={change.id} className="detail-history-item">
              <div className="detail-history-top">
                <strong className="detail-history-range">{change.active ? dateRange(change) : "已撤下"}</strong>
                <time dateTime={change.evidence.observed_at}>
                  {new Intl.DateTimeFormat("zh-CN", {dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Shanghai"}).format(new Date(change.evidence.observed_at))}
                </time>
              </div>
              <a className="detail-history-link" href={change.evidence.url} target="_blank" rel="noopener noreferrer">
                {change.evidence.title} ↗
              </a>
              {change.evidence.excerpt && <details className="detail-history-details">
                <summary>查看该版证据</summary>
                <p>{change.evidence.excerpt}</p>
              </details>}
              {change.related_sources?.length > 0 && <ul className="detail-history-related" aria-label="关联公告">
                {change.related_sources.map((source) => <li key={source.id}>
                  <a href={source.url} target="_blank" rel="noopener noreferrer">{source.title} ↗</a>
                  {source.excerpt && <details className="detail-history-details"><summary>查看关联证据</summary><p>{source.excerpt}</p></details>}
                </li>)}
              </ul>}
            </li>)}</ol>}
          </section>
        </div>

        <footer className="detail-footer">
          {officialHref ? <a className="detail-source-btn" href={officialHref} target="_blank" rel="noopener noreferrer">
            查看官方公告 ↗
          </a> : <span />}
          <button type="button" className="detail-dismiss-btn" onClick={closeDetail}>关闭</button>
        </footer>
      </section>;
    })()}
    </dialog>
  </div>;
}
