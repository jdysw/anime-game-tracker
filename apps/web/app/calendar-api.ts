import type { Schedule, SchedulePreview } from "./calendar-types";
import type { ScheduleDetail } from "./calendar-sync";

export async function getSchedules(start: string, end: string | null, signal: AbortSignal): Promise<Schedule[]> {
  const query = new URLSearchParams({
    start,
    hide_other_activities: "false",
    include_ongoing_versions: "true",
  });
  if (end) query.set("end", end);
  else query.set("all_future", "true");
  const response = await fetch("/backend/events?" + query, { signal, cache: "no-store" });
  if (!response.ok) throw new Error();
  return response.json();
}

export async function getPreviews(signal: AbortSignal): Promise<SchedulePreview[]> {
  const response = await fetch("/backend/schedule-previews", { signal, cache: "no-store" });
  if (!response.ok) throw new Error();
  return response.json();
}

export async function getGames(signal: AbortSignal): Promise<string[]> {
  const response = await fetch("/backend/games", { signal, cache: "no-store" });
  if (!response.ok) throw new Error();
  return response.json();
}

export async function getDetail(id: number, signal: AbortSignal): Promise<ScheduleDetail> {
  const response = await fetch("/backend/events/" + id + "/detail", { signal, cache: "no-store" });
  if (!response.ok) throw new Error();
  const data: ScheduleDetail = await response.json();
  if (data?.status === "unavailable") return data;
  if (data?.status !== "available" || data.schedule?.id !== id || !Array.isArray(data.changes) || !data.relations) {
    throw new Error();
  }
  return data;
}
