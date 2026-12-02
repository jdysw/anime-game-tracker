"use client";

import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import listPlugin from "@fullcalendar/list";
import zhCn from "@fullcalendar/core/locales/zh-cn";
import { useCallback, useEffect, useRef, useState } from "react";
import type { EventInput } from "@fullcalendar/core";

const labels = { launch: "开服", version: "版本更新", activity: "限时活动" };
type Kind = keyof typeof labels;
type Evidence = { title: string; url: string; observed_at: string; excerpt: string | null };
type Schedule = {
  id: number; title: string; kind: Kind; starts_on: string; ends_on: string | null;
  starts_at: string | null; ends_at: string | null;
  game: string; evidence: Evidence; active: boolean;
};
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

function calendarEvents(items: Schedule[], month: boolean, start: string, end: string): EventInput[] {
  return items.flatMap((item): EventInput[] => {
    const shared = {
      title: displayTitle(item.title), allDay: true, interactive: true,
      classNames: ["kind-" + item.kind], extendedProps: { schedule: item },
    };
    if (!month) return [{ ...shared, id: String(item.id), start: item.starts_on,
      end: item.ends_on ? nextDay(item.ends_on) : undefined }];

    const milestones = [{ day: item.starts_on, marker: "start" }];
    if (item.ends_on && item.ends_on !== item.starts_on) {
      milestones.push({ day: item.ends_on, marker: "end" });
    }
    return milestones.filter(({ day }) => day >= start && day < end).map(({ day, marker }) => ({
      ...shared, id: item.id + "-" + marker, start: day,
      classNames: [...shared.classNames, "calendar-milestone", "milestone-" + marker],
      extendedProps: { schedule: item, marker, rank: item.kind !== "activity" ? 0 :
        item.title.includes("SideStory") ? 1 : 2 },
    }));
  });
}

export default function Calendar({ initialDate }: { initialDate: string }) {
  const calendar = useRef<FullCalendar>(null);
  const eventRequest = useRef<AbortController | null>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const detailHeading = useRef<HTMLHeadingElement>(null);
  const drawer = useRef<HTMLDialogElement>(null);
  const lastTrigger = useRef<HTMLElement | null>(null);
  const [kind, setKind] = useState<Kind | "">("");
  const [selected, setSelected] = useState<Schedule | null>(null);
  const [status, setStatus] = useState<"empty" | "error" | "">("");
  const [changes, setChanges] = useState<ScheduleChange[]>([]);
  const [historyStatus, setHistoryStatus] = useState("");
  const [agenda, setAgenda] = useState<Schedule[] | null>(null);
  const [agendaError, setAgendaError] = useState(false);
  const [agendaAttempt, setAgendaAttempt] = useState(0);
  const [agendaExpanded, setAgendaExpanded] = useState(false);
  const [agendaView, setAgendaView] = useState<"today" | "upcoming">("today");
  const [calendarView, setCalendarView] = useState("dayGridMonth");
  const [compact, setCompact] = useState(false);
  const monthView = calendarView === "dayGridMonth";

  useEffect(() => {
    const layout = window.matchMedia("(max-width: 600px)");
    function update() { setCompact(layout.matches); }
    update();
    layout.addEventListener("change", update);
    return () => layout.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    const request = new AbortController();
    const query = new URLSearchParams({ start: initialDate, end: nextDay(initialDate, 8) });
    fetch("/backend/events?" + query, { signal: request.signal })
      .then(response => {
        if (!response.ok) throw new Error();
        return response.json();
      })
      .then(data => { if (!request.signal.aborted) { setAgenda(data); setAgendaError(false); } })
      .catch(() => { if (!request.signal.aborted) setAgendaError(true); });
    return () => request.abort();
  }, [initialDate, agendaAttempt]);

  useEffect(() => {
    if (!selected) return;
    if (drawer.current && !drawer.current.open) drawer.current.showModal();
    detailHeading.current?.focus({ preventScroll: true });
  }, [selected]);

  async function selectEvent(item: Schedule) {
    lastTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    historyRequest.current?.abort();
    const request = new AbortController();
    historyRequest.current = request;
    setSelected(item);
    setChanges([]);
    setHistoryStatus("正在加载变更记录…");
    try {
      const response = await fetch("/backend/events/" + item.id + "/history", { signal: request.signal });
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

  const loadEvents = useCallback(async ({ startStr, endStr }: { startStr: string; endStr: string }) => {
    eventRequest.current?.abort();
    const request = new AbortController();
    eventRequest.current = request;
    const start = startStr.slice(0, 10);
    const end = endStr.slice(0, 10);
    const query = new URLSearchParams({ start, end });
    if (kind) query.set("kind", kind);
    try {
      const response = await fetch("/backend/events?" + query, { signal: request.signal });
      if (!response.ok) throw new Error();
      const results: Schedule[] = await response.json();
      const events = calendarEvents(results, monthView, start, end);
      if (!request.signal.aborted) setStatus(events.length ? "" : "empty");
      return events;
    } catch {
      if (!request.signal.aborted) setStatus("error");
      return [];
    }
  }, [kind, monthView]);

  const today = agenda?.filter(item => item.starts_on <= initialDate && (item.ends_on || item.starts_on) >= initialDate)
    .sort((left, right) => Number(right.starts_on === initialDate) - Number(left.starts_on === initialDate)
      || (left.starts_at ?? "").localeCompare(right.starts_at ?? ""));
  const upcoming = agenda?.filter(item => item.starts_on > initialDate);
  const displayed = agendaView === "today" ? today : upcoming;

  function agendaList(items: Schedule[]) {
    return <ul className="agenda-list">{items.map(item => <li key={item.id}>
      <button type="button" className="agenda-entry" data-agenda-id={item.id} onClick={() => void selectEvent(item)}>
        <span className="agenda-meta">{agendaTiming(item, initialDate)}</span>
        <strong>{displayTitle(item.title)}</strong>
        <span className={"agenda-kind kind-" + item.kind}>{labels[item.kind]}</span>
      </button>
    </li>)}</ul>;
  }

  return <div className="calendar-workspace">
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
        <p className="agenda-empty">{agendaView === "today" ? "今天暂无日程。" : "未来 7 天暂无已公布的新增日程。"}</p>}
    </section>
    <section className="calendar-panel" id="calendar" aria-labelledby="calendar-title">
      <div className="calendar-panel-head">
      <h2 id="calendar-title">日程一览</h2>
      <div className="filters" aria-label="按事件类型筛选">
        <button aria-pressed={!kind} onClick={() => setKind("")}>全部</button>
        {(Object.keys(labels) as Kind[]).map((value) =>
          <button key={value} className={"kind-" + value} aria-pressed={kind === value}
            onClick={() => setKind(value)}>{labels[value]}</button>
        )}
      </div>
      </div>
      {status === "error" && <p className="calendar-message" role="alert">日程暂时无法加载。 <button onClick={() => calendar.current?.getApi().refetchEvents()}>重试</button></p>}
      {status === "empty" && <p className="calendar-message" role="status">
        {monthView ? "这一时段没有开始或截止的日程。" : "这一时段暂无日程。"}
      </p>}
      {monthView && <p className="calendar-caption">月历标出开始和截止日期，周视图可查看活动持续时段。</p>}
      <FullCalendar ref={calendar} plugins={[dayGridPlugin, listPlugin]} locale={zhCn}
        initialDate={initialDate} initialView="dayGridMonth" timeZone="Asia/Shanghai" height="auto"
        dayMaxEvents={monthView ? (compact ? 0 : 2) : 3}
        moreLinkText={count => monthView && compact ? count + " 项" : "+" + count}
        eventOrder={monthView ? "rank,title" : "start,-duration,allDay,title"}
        eventDidMount={({ el, event }) => { el.title = event.title; }}
        datesSet={({ view }) => setCalendarView(view.type)}
        eventContent={({ event }) => event.extendedProps.marker ? <span className="milestone-line">
          <span>{event.extendedProps.marker === "end" ? "截止" : "开始"}</span>
          <strong>{event.title}</strong>
        </span> : true}
        headerToolbar={{ left: "title", center: "prev,next today", right: "dayGridMonth,dayGridWeek,listMonth" }}
        views={{ dayGridMonth: {buttonText: "月"}, dayGridWeek: {buttonText: "周"}, listMonth: {buttonText: "列表"} }}
        eventClick={({ event }) => void selectEvent(event.extendedProps.schedule as Schedule)}
        events={loadEvents}
      />
    </section>
    <dialog className="calendar-dialog" ref={drawer} aria-labelledby="detail-title"
      onCancel={event => { event.preventDefault(); closeDetail(); }}
      onClick={event => { if (event.target === event.currentTarget) closeDetail(); }}>
    {selected && <section className="details">
      <div className="detail-head">
        <span className={"agenda-kind kind-" + selected.kind}>{labels[selected.kind]}</span>
        <button type="button" className="detail-close" onClick={closeDetail} aria-label="关闭日程详情">×</button>
      </div>
      <h2 id="detail-title" ref={detailHeading} tabIndex={-1}>{selected.title}</h2>
      <p className="detail-date">{dateRange(selected)}</p>
      <p className="detail-game">{selected.game}</p>
      <a className="detail-source" href={selected.evidence.url} rel="noreferrer">查看来源公告 ↗</a>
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
