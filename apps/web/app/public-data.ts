import { cache } from "react";
import { notFound } from "next/navigation";
import type { ScheduleDetail } from "./calendar-sync";

const origin = (process.env.TRACKER_API_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

export const gamePath = (name: string) => "/?games=" + encodeURIComponent(name);

async function read<T>(path: string): Promise<T> {
  const response = await fetch(origin + path, { next: { revalidate: 60 }, signal: AbortSignal.timeout(6000) });
  if (!response.ok) throw new Error("日程服务暂时不可用");
  return response.json();
}

export const readEvent = cache(async (id: string) => {
  if (!/^[1-9]\d{0,14}$/.test(id)) notFound();
  const detail = await read<ScheduleDetail>("/events/" + id + "/detail");
  if (detail.status !== "available" || detail.schedule.id !== Number(id)) notFound();
  return detail.schedule;
});
