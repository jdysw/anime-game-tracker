import type { Schedule, SchedulePreview } from "./calendar-types";

export type CalendarSeed = {
  games?: string[];
  previews?: SchedulePreview[];
  list?: Schedule[];
  agenda?: Schedule[];
};

export async function calendarSeed(day: string): Promise<CalendarSeed> {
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
  const events = "/events?start=" + day + "&hide_other_activities=false&include_ongoing_versions=true";
  const agendaEnd = new Date(day + "T00:00:00Z");
  agendaEnd.setUTCDate(agendaEnd.getUTCDate() + 8);
  const agendaEndIso = agendaEnd.toISOString().slice(0, 10);
  const [games, previews, list] = await Promise.all([
    read<string>("/games", 600),
    read<SchedulePreview>("/schedule-previews?as_of=" + day),
    read<Schedule>(events + "&all_future=true"),
  ]);
  const agenda = list ? list.filter((item) => item.starts_on < agendaEndIso) : undefined;
  return { games, previews, agenda, list };
}
