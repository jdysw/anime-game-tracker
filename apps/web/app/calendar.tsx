"use client";

import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import zhCn from "@fullcalendar/core/locales/zh-cn";
import Image from "next/image";
import { useEffect, useMemo, useRef, useState } from "react";
import CalendarFilters, { emptyFilters, filtersActive, gameBadge, labels, matchesSchedule } from "./calendar-filters";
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

async function getSchedules(start: string, end: string, hideOtherActivities: boolean, signal: AbortSignal): Promise<Schedule[]> {
  const query = new URLSearchParams({ start, end });
  if (!hideOtherActivities) query.set("hide_other_activities", "false");
  const response = await fetch("/backend/events?" + query, { signal });
  if (!response.ok) throw new Error();
  return response.json();
}

async function getListSchedules(from: string, to: string, hideOtherActivities: boolean, signal: AbortSignal) {
  const rows = new Map<number, Schedule>();
  const until = nextDay(to);
  for (let cursor = from; cursor < until;) {
    const chunk = nextDay(cursor, 100);
    const end = chunk < until ? chunk : until;
    for (const item of await getSchedules(cursor, end, hideOtherActivities, signal)) rows.set(item.id, item);
    cursor = end;
  }
  return [...rows.values()];
}

function monthLabel(month: string) {
  const [year, value] = month.split("-");
  return year + "年" + Number(value) + "月";
}

function scheduleLabel(item: Schedule) {
  return item.version_phase || (item.activity_type === "banner" ? "卡池" : labels[item.kind]);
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
  const [view, setView] = useState<"month" | "week" | "list">("list");
  const [listRows, setListRows] = useState<Schedule[] | null>(null);
  const [listError, setListError] = useState(false);
  const [listAttempt, setListAttempt] = useState(0);
  const [games, setGames] = useState<string[]>([]);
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
        if (!request.signal.aborted) setGames(known => [...new Set([...known, ...catalog])].sort());
      })
      .catch(() => { /* Keep options discovered from the visible schedules if the directory is unavailable. */ });
    return () => request.abort();
  }, []);
  const hydrated = useRef(false);
  const { hideOtherActivities } = filters;
  const listFrom = filters.from || (filters.to && filters.to < initialDate ? nextDay(filters.to, -30) : initialDate);
  const listTo = filters.to || nextDay(listFrom, 30);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const validKinds = new Set<Kind>(["launch", "version", "activity", "livestream"]);
    const validTimings = new Set<Timing>(["", "upcoming", "active", "ended"]);
    const nextView = params.get("view");
    if (nextView === "month" || nextView === "week" || nextView === "list") setView(nextView);
    const timing = (params.get("timing") ?? "") as Timing;
    let hiddenGames: string[] = [];
    try {
      const saved = JSON.parse(window.localStorage.getItem("tracker_hidden_games") || "[]");
      if (Array.isArray(saved)) hiddenGames = saved.filter((item): item is string => typeof item === "string" && Boolean(item));
    } catch {
      // Ignore invalid localStorage state.
    }
    const loaded: Filters = {
      query: params.get("q") ?? "",
      kinds: (params.get("kinds")?.split(",").filter((item): item is Kind => validKinds.has(item as Kind)) ?? []),
      games: (params.get("games")?.split(",").filter(Boolean) ?? []),
      timing: validTimings.has(timing) ? timing : "",
      from: params.get("from") ?? "",
      to: params.get("to") ?? "",
      hideOtherActivities: params.get("hide_other_activities") !== "false",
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
    if (filters.query.trim()) params.set("q", filters.query.trim());
    if (filters.kinds.length) params.set("kinds", filters.kinds.join(","));
    if (filters.games.length) params.set("games", filters.games.join(","));
    if (filters.timing) params.set("timing", filters.timing);
    if (filters.from) params.set("from", filters.from);
    if (filters.to) params.set("to", filters.to);
    if (!filters.hideOtherActivities) params.set("hide_other_activities", "false");
    const qs = params.toString();
    const target = window.location.pathname + (qs ? "?" + qs : "") + window.location.hash;
    window.history.replaceState(null, "", target);
  }, [filters, view]);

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
    getSchedules(initialDate, nextDay(initialDate, 8), hideOtherActivities, request.signal)
      .then(data => {
        if (!request.signal.aborted) {
          setAgenda(data); setAgendaError(false);
          setGames(known => [...new Set([...known, ...data
            .filter(item => item.source !== "TapTap 国服新游日历" && item.game !== "新游开服")
            .map(item => item.game)])].sort());
        }
      })
      .catch(() => { if (!request.signal.aborted) setAgendaError(true); });
    return () => request.abort();
  }, [initialDate, agendaAttempt, hideOtherActivities]);

  useEffect(() => {
    if (!visibleRange || view === "list") return;
    const request = new AbortController();
    getSchedules(visibleRange.start, visibleRange.end, hideOtherActivities, request.signal)
      .then(data => {
        if (!request.signal.aborted) {
          setCalendarRows(data); setCalendarError(false);
          setGames(known => [...new Set([...known, ...data
            .filter(item => item.source !== "TapTap 国服新游日历" && item.game !== "新游开服")
            .map(item => item.game)])].sort());
        }
      })
      .catch(() => { if (!request.signal.aborted) setCalendarError(true); });
    return () => request.abort();
  }, [visibleRange, calendarAttempt, view, hideOtherActivities]);

  useEffect(() => {
    if (view !== "list") return;
    const request = new AbortController();
    getListSchedules(listFrom, listTo, hideOtherActivities, request.signal).then(data => {
      if (!request.signal.aborted) {
        setListRows(data);
        setListError(false);
        setGames(known => [...new Set([...known, ...data.map(item => item.game)])].sort());
      }
    }).catch(() => { if (!request.signal.aborted) setListError(true); });
    return () => request.abort();
  }, [view, listFrom, listTo, listAttempt, hideOtherActivities]);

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
    const visibilityQuery = hideOtherActivities ? "" : "?hide_other_activities=false";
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
    const requested = next.from !== filters.from ? next.from : next.to !== filters.to ? next.to : "";
    if (requested && visibleRange && (requested < visibleRange.start || requested >= visibleRange.end)) {
      calendar.current?.getApi().gotoDate(requested);
    }
    setAgendaExpanded(false);
    const visibilityChanged = next.hideOtherActivities !== hideOtherActivities;
    if (next.from !== filters.from || next.to !== filters.to || visibilityChanged) {
      setListRows(null);
      setListError(false);
    }
    if (visibilityChanged) {
      setAgenda(null);
      setAgendaError(false);
      setCalendarRows(null);
      setCalendarError(false);
    }
    setFilters(next);
  }

  function showList() {
    setListRows(null);
    setListError(false);
    setView("list");
  }

  const hasFilters = filtersActive(filters);
  const events = useMemo(() => (calendarRows ?? []).filter(item => matchesSchedule(item, filters, now))
    .map(item => ({
      id: String(item.id), title: displayTitle(item.title), start: item.starts_on, allDay: true,
      end: item.ends_on ? nextDay(item.ends_on) : undefined,
      classNames: ["kind-" + item.kind, gameBadge(item.game).tone],
      interactive: true, extendedProps: { schedule: item },
    })), [calendarRows, filters, now]);
  const filteredAgenda = agenda?.filter(item => matchesSchedule(item, filters, now));
  const today = filteredAgenda?.filter(item => item.starts_on <= initialDate && (item.ends_on || item.starts_on) >= initialDate)
    .sort((left, right) => Number(right.starts_on === initialDate) - Number(left.starts_on === initialDate)
      || (left.starts_at ?? "").localeCompare(right.starts_at ?? ""));
  const upcoming = filteredAgenda?.filter(item => item.starts_on > initialDate);
  const displayed = agendaView === "today" ? today : upcoming;
  const months = new Map<string, Map<string, Schedule[]>>();
  const matchedList = listRows?.filter(item => matchesSchedule(item, filters, now))
    .sort((left, right) => left.starts_on.localeCompare(right.starts_on)
      || (left.starts_at ?? "").localeCompare(right.starts_at ?? "") || left.id - right.id);
  for (const item of matchedList ?? []) {
    const day = item.starts_on < listFrom ? listFrom : item.starts_on;
    const month = day.slice(0, 7);
    const days = months.get(month) ?? new Map<string, Schedule[]>();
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
    <CalendarFilters filters={filters} games={games} onChange={changeFilters} />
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
            <label>从 <input type="date" aria-label="列表开始日期" max={listTo} value={listFrom}
              onChange={event => {
                const from = event.target.value;
                if (from && from <= listTo) changeFilters({ ...filters, from, to: listTo });
              }} /></label>
            <label>至 <input type="date" aria-label="列表结束日期" min={listFrom} value={listTo}
              onChange={event => {
                const to = event.target.value;
                if (to && to >= listFrom) changeFilters({ ...filters, from: listFrom, to });
              }} /></label>
            <button type="button" onClick={() => changeFilters({ ...filters, from: "", to: "" })}>未来 30 天</button>
          </div>
          <div className="schedule-list-views" aria-label="日历视图">
            <button type="button" onClick={() => setView("month")}>月</button>
            <button type="button" onClick={() => setView("week")}>周</button>
            <button type="button" aria-pressed="true">列表</button>
          </div>
        </div>
        {listError ? <p className="calendar-message" role="alert">列表暂时无法加载。 <button onClick={() => setListAttempt(value => value + 1)}>重试</button></p> :
          !matchedList ? <p className="calendar-message" role="status">正在加载日程…</p> :
          !matchedList.length ? <p className="calendar-message" role="status">所选日期内没有符合条件的日程。</p> :
          <div className="schedule-months">{[...months].map(([month, days]) => <section key={month} aria-label={monthLabel(month)}>
            <h3 className="timeline-month">
              <span>{Number(month.slice(5))}月</span>
              <small>{monthAbbr.format(new Date(month + "-01T00:00:00Z"))} · {month.slice(0, 4)}</small>
            </h3>
            <ol className="timeline-days">{[...days].map(([day, items]) => {
              const weekday = weekdayLabel.format(new Date(day + "T00:00:00Z"));
              return <li className="timeline-day" key={day}>
                <time className="timeline-date" dateTime={day} aria-label={shortDate(day) + " " + weekday}>
                  <strong>{day.slice(-2)}</strong><span>{weekday}</span>
                </time>
                <ul className="timeline-cards">{items.map(item => {
                  const href = sourceUrl(item.evidence.url);
                  const badge = gameBadge(item.game);
                  const timing = timelineTiming(item, day);
                  return <li key={item.id} className={"timeline-card " + badge.tone}>
                    <button className="timeline-card-main" type="button" onClick={() => void selectEvent(item)}>
                      <span className="timeline-game-icon" aria-hidden="true">
                        {badge.short.slice(0, 2)}
                        {item.icon_url ? <img src={item.icon_url} width={40} height={40} alt="" loading="lazy"
                          referrerPolicy="no-referrer" onError={event => { event.currentTarget.hidden = true; }} /> :
                          badge.tone !== "game-other" && badge.tone !== "game-launch" && <Image
                            src={"/game-icons/" + badge.tone.slice(5) + ".webp"}
                            width={40} height={40} alt="" unoptimized
                            onError={event => { event.currentTarget.hidden = true; }} />}
                      </span>
                      <span className="timeline-card-copy">
                        <span className="timeline-card-meta">
                          <span>{item.game}</span>
                          <span className={"timeline-kind" + (item.kind === "launch" ? " timeline-kind-launch" : item.kind === "livestream" ? " timeline-kind-livestream" : "")}>
                            {scheduleLabel(item)}
                          </span>
                          {item.kind === "activity" && item.version && <span className="timeline-version" title={item.version.title}>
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
        initialDate={filters.from || initialDate} initialView={view === "week" ? "dayGridWeek" : "dayGridMonth"} timeZone="Asia/Shanghai" height="auto"
        dayMaxEvents={3} moreLinkText={count => "+" + count}
        customButtons={{ scheduleList: { text: "列表", click: showList } }}
        headerToolbar={{ left: "title", center: "prev,next today", right: "dayGridMonth,dayGridWeek,scheduleList" }}
        views={{ dayGridMonth: {buttonText: "月"}, dayGridWeek: {buttonText: "周"} }}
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
        datesSet={({ startStr, endStr, view: calendarView }) => {
          setView(calendarView.type === "dayGridWeek" ? "week" : "month");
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
    {selected && <section className="details">
      <div className="detail-head">
        <div className="detail-badges">
          <span className={"game-chip " + gameBadge(selected.game).tone}>
            <i className="game-dot" aria-hidden="true" />{selected.game}
          </span>
          <span className={"agenda-kind kind-" + selected.kind}>{scheduleLabel(selected)}</span>
        </div>
        <button type="button" className="detail-close" onClick={closeDetail} aria-label="关闭日程详情">×</button>
      </div>
      <h2 id="detail-title" ref={detailHeading} tabIndex={-1}>{selected.title}</h2>
      <p className="detail-date">{dateRange(selected)}</p>
      {selected.evidence.excerpt && <blockquote className="detail-excerpt">{selected.evidence.excerpt}</blockquote>}
      {sourceUrl(selected.evidence.url) && <a className="detail-source" href={sourceUrl(selected.evidence.url)} target="_blank" rel="noopener noreferrer">查看官方公告 ↗</a>}
      {relationsError && <p role="status">关联日程暂时无法加载。</p>}
      {relations?.version && <section className="detail-relations">
        <h3>所属版本</h3>
        <button type="button" className="detail-related-event"
          onClick={() => relations.version && void selectEvent(relations.version)}>
          <strong>{displayTitle(relations.version.title)}</strong>
          <span>{dateRange(relations.version)}</span>
        </button>
      </section>}
      {relations && relations.phases.length > 0 && <section className="detail-relations">
        <h3>版本阶段</h3>
        <ul>{relations.phases.map(phase => <li key={phase.id}>
          <button type="button" className="detail-related-event" onClick={() => void selectEvent(phase)}>
            <strong>{displayTitle(phase.title)}</strong><span>{dateRange(phase)}</span>
          </button>
        </li>)}</ul>
      </section>}
      {relations && relations.activities.length > 0 && <section className="detail-relations">
        <h3>{hideOtherActivities ? "同期卡池" : "同期活动"}</h3>
        <ul>{relations.activities.map(activity => <li key={activity.id}>
          <button type="button" className="detail-related-event" onClick={() => void selectEvent(activity)}>
            <strong>{displayTitle(activity.title)}</strong><span>{dateRange(activity)}</span>
          </button>
        </li>)}</ul>
      </section>}
      {relations && relations.sources.length > 0 && <section className="detail-relations">
        <h3>同版本公告</h3>
        <ul>{relations.sources.map(source => <li key={source.url}>
          <a href={sourceUrl(source.url)} target="_blank" rel="noopener noreferrer">{source.title} ↗</a>
        </li>)}</ul>
      </section>}
      <h3>变更记录</h3>
      {historyStatus && <p role="status">{historyStatus}</p>}
      <ol>{changes.map((change) => <li key={change.id}>
        {change.active ? dateRange(change) : "已撤下"}
        {" · "}<a href={change.evidence.url} rel="noreferrer">{change.evidence.title}</a>
        {" · "}<time dateTime={change.evidence.observed_at}>
          {new Intl.DateTimeFormat("zh-CN", {dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Shanghai"}).format(new Date(change.evidence.observed_at))}
        </time>
        {change.evidence.excerpt && <details><summary>查看该版证据</summary><p>{change.evidence.excerpt}</p></details>}
        {change.related_sources?.length > 0 && <ul aria-label="关联公告">
          {change.related_sources.map((source) => <li key={source.id}>
            <a href={source.url} rel="noreferrer">{source.title}</a>
            {source.excerpt && <details><summary>查看关联证据</summary><p>{source.excerpt}</p></details>}
          </li>)}
        </ul>}
      </li>)}</ol>
    </section>}
    </dialog>
  </div>;
}
