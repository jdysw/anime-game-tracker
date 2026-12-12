import type { Schedule } from "./calendar-types";

export function dateRange(item: Pick<Schedule, "starts_on" | "ends_on" | "starts_at" | "ends_at" | "end_hint">) {
  const start = item.starts_at ? item.starts_on + " " + item.starts_at : item.starts_on;
  if (!item.ends_on) return item.end_hint ? start + " 至 " + item.end_hint : start;
  if (item.ends_on !== item.starts_on) {
    return start + " 至 " + item.ends_on + (item.ends_at ? " " + item.ends_at : "");
  }
  if (!item.ends_at) return start;
  return item.starts_at ? start + " 至 " + item.ends_at : start + " 截至 " + item.ends_at;
}
