"use client";

import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import listPlugin from "@fullcalendar/list";
import zhCn from "@fullcalendar/core/locales/zh-cn";
import { useCallback, useRef, useState } from "react";

const labels = { launch: "开服", version: "版本", activity: "活动" };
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

function nextDay(day: string) {
  const value = new Date(day + "T00:00:00Z");
  value.setUTCDate(value.getUTCDate() + 1);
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

export default function Calendar({ initialDate }: { initialDate: string }) {
  const calendar = useRef<FullCalendar>(null);
  const eventRequest = useRef<AbortController | null>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const [kind, setKind] = useState<Kind | "">("");
  const [selected, setSelected] = useState<Schedule | null>(null);
  const [status, setStatus] = useState<"empty" | "error" | "">("");
  const [changes, setChanges] = useState<ScheduleChange[]>([]);
  const [historyStatus, setHistoryStatus] = useState("");

  async function selectEvent(item: Schedule) {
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

  const loadEvents = useCallback(async ({ startStr, endStr }: { startStr: string; endStr: string }) => {
    eventRequest.current?.abort();
    const request = new AbortController();
    eventRequest.current = request;
    const query = new URLSearchParams({ start: startStr.slice(0, 10), end: endStr.slice(0, 10) });
    if (kind) query.set("kind", kind);
    try {
      const response = await fetch("/backend/events?" + query, { signal: request.signal });
      if (!response.ok) throw new Error();
      const results: Schedule[] = await response.json();
      if (!request.signal.aborted) setStatus(results.length ? "" : "empty");
      return results.map((item) => ({
        id: String(item.id), title: item.title, start: item.starts_on, allDay: true,
        end: item.ends_on ? nextDay(item.ends_on) : undefined,
        classNames: ["kind-" + item.kind], interactive: true, extendedProps: { schedule: item },
      }));
    } catch {
      if (!request.signal.aborted) setStatus("error");
      return [];
    }
  }, [kind]);

  return <>
    <div className="calendar-panel">
      <div className="filters" aria-label="按事件类型筛选">
        <button aria-pressed={!kind} onClick={() => setKind("")}>全部</button>
        {(Object.keys(labels) as Kind[]).map((value) =>
          <button key={value} aria-pressed={kind === value} onClick={() => setKind(value)}>{labels[value]}</button>
        )}
      </div>
      {status === "error" && <p role="alert">日程暂时无法加载。 <button onClick={() => calendar.current?.getApi().refetchEvents()}>重试</button></p>}
      {status === "empty" && <p role="status">这一时段暂无日程。</p>}
      <FullCalendar ref={calendar} plugins={[dayGridPlugin, listPlugin]} locale={zhCn}
        initialDate={initialDate} initialView="dayGridMonth" timeZone="Asia/Shanghai" height="auto"
        headerToolbar={{ left: "prev,next today", center: "title", right: "dayGridMonth,dayGridWeek,listMonth" }}
        views={{ dayGridMonth: {buttonText: "月"}, dayGridWeek: {buttonText: "周"}, listMonth: {buttonText: "列表"} }}
        eventClick={({ event }) => void selectEvent(event.extendedProps.schedule as Schedule)}
        events={loadEvents}
      />
    </div>
    {selected && <section className="details" aria-label="日程详情" aria-live="polite">
      <p>{selected.game} / {labels[selected.kind]}</p>
      <h2>{selected.title}</h2>
      <p>{dateRange(selected)}</p>
      <a href={selected.evidence.url} rel="noreferrer">来源公告</a>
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
  </>;
}
