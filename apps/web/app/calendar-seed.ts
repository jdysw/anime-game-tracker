import type { Schedule, SchedulePreview } from "./calendar-types";

export type CalendarSeed = {
  games?: string[];
  previews?: SchedulePreview[];
  list?: Schedule[];
  agenda?: Schedule[];
};

export async function calendarSeed(day: string, days: number): Promise<CalendarSeed> {
  const base = (process.env.TRACKER_API_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
  async function read<T>(path: string, ttl = 60): Promise<T[] | undefined> {
    try {
      const response = await fetch(base + path, {
        next: { revalidate: ttl },
        signal: AbortSignal.timeout(1800),
      });
      if (!response.ok) return;
      const data = await response.json();
      return Array.isArray(data) ? data : undefined;
    } catch {
      // The client retries only missing channels on hydration.
      return undefined;
    }
  }
  function events(length: number) {
    const end = new Date(day + "T00:00:00Z");
    end.setUTCDate(end.getUTCDate() + length);
    return read<Schedule>("/events?start=" + day + "&end=" + end.toISOString().slice(0, 10)
      + "&hide_other_activities=false&include_ongoing_versions=true");
  }
  const [games, previews, agenda, list] = await Promise.all([
    read<string>("/games", 600), read<SchedulePreview>("/schedule-previews?as_of=" + day),
    events(8), events(days),
  ]);
  return { games, previews, agenda, list };
}
