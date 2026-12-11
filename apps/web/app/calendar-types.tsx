"use client";

import Image from "next/image";
import { KIND_PRIORITY, gameBadge, labels } from "./calendar-filters";
import type { Kind } from "./calendar-filters";
import { cn } from "@/lib/utils";

export type Evidence = {
  title: string;
  url: string;
  observed_at: string;
  excerpt: string | null;
};

export type VersionRef = {
  id: number;
  title: string;
  number: string | null;
};

export type PoolType = "role" | "weapon" | "chronicled";

export type Schedule = {
  id: number;
  title: string;
  kind: Kind;
  starts_on: string;
  ends_on: string | null;
  starts_at: string | null;
  ends_at: string | null;
  end_hint?: string;
  game: string;
  source?: string;
  evidence: Evidence;
  active: boolean;
  icon_url?: string | null;
  version?: VersionRef | null;
  version_phase?: string | null;
  banner_phase?: "上半" | "下半" | "同期" | null;
  activity_type?: "banner" | "other" | null;
  pool_type?: PoolType | null;
  is_major_version?: boolean;
  version_ends_on?: string | null;
  version_ends_estimated?: boolean;
};

export type Relations = {
  version: Schedule | null;
  activities: Schedule[];
  phases: Schedule[];
  sources: Evidence[];
};

export type SchedulePreview = {
  id: string;
  game: string;
  version: string;
  phase: string;
  pool?: string;
  pool_type?: PoolType | null;
  kind: "banner" | "version";
  title: string;
  status: "forecast" | "official_preview" | "confirmed";
  estimate: string | null;
  estimated_on: string | null;
  announced_on: string | null;
  source: string;
  url: string;
  event_id: number | null;
  starts_on: string | null;
  starts_at: string | null;
  ends_on?: string | null;
  ends_at?: string | null;
  version_ends_on?: string | null;
  version_ends_estimated?: boolean;
};

export type TimelineItem = Schedule | SchedulePreview;

export function bannerVersionLabel(item: TimelineItem): string | null {
  if (item.kind !== "banner") return null;
  if ("evidence" in item) {
    const phase = item.banner_phase === undefined ? (item.version ? "同期" : null) : item.banner_phase;
    return phase && "版本" + phase;
  }
  if (/^(?:版本)?(?:上半(?:期|场)?|第?[一1]期)$/.test(item.phase)) return "版本上半";
  if (/^(?:版本)?(?:下半(?:期|场)?|第?[二2]期)$/.test(item.phase)) return "版本下半";
  return item.version ? "版本同期" : null;
}

export type ScheduleChange = Omit<Schedule, "game"> & {
  related_sources: (Evidence & { id: number; source: string })[];
};

export const KIND_BADGE_STYLES: Record<Kind, string> = {
  launch: "border-[var(--kind-launch-border)] bg-[var(--kind-launch-bg)] text-[var(--kind-launch-fg)]",
  version: "border-[var(--kind-version-border)] bg-[var(--kind-version-bg)] text-[var(--kind-version-fg)]",
  livestream: "border-[var(--kind-livestream-border)] bg-[var(--kind-livestream-bg)] text-[var(--kind-livestream-fg)]",
  banner: "border-[var(--kind-banner-border)] bg-[var(--kind-banner-bg)] text-[var(--kind-banner-fg)]",
  activity: "border-[var(--kind-activity-border)] bg-[var(--kind-activity-bg)] text-[var(--kind-activity-fg)]",
};

const RERUN_OR_SECONDARY_BANNER_RE =
  /复刻|返场|重构寻访|重构申领|轮换征集|集录祈愿|湖的涟漪|湖的礼遇|自选\s*\d*\s*位?\s*6★|自选池|常驻/;

export function bannerPriorityTier(item: Pick<TimelineItem, "kind" | "title" | "pool_type">): number {
  if (item.kind !== "banner") return 0;
  if (item.pool_type === "chronicled" || RERUN_OR_SECONDARY_BANNER_RE.test(item.title)) {
    return 1;
  }
  return 0;
}

export const weekdayLabel = new Intl.DateTimeFormat("zh-CN", { weekday: "short", timeZone: "UTC" });
export const monthAbbr = new Intl.DateTimeFormat("en", { month: "short", timeZone: "UTC" });

export function nextDay(day: string, days = 1) {
  const value = new Date(day + "T00:00:00Z");
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

export function dateRange(item: Pick<Schedule, "starts_on" | "ends_on" | "starts_at" | "ends_at" | "end_hint">) {
  const start = item.starts_at ? item.starts_on + " " + item.starts_at : item.starts_on;
  if (!item.ends_on) return item.end_hint ? start + " 至 " + item.end_hint : start;
  if (item.ends_on !== item.starts_on) {
    return start + " 至 " + item.ends_on + (item.ends_at ? " " + item.ends_at : "");
  }
  if (!item.ends_at) return start;
  return item.starts_at ? start + " 至 " + item.ends_at : start + " 截至 " + item.ends_at;
}

export function shortDate(day: string) {
  const [, month, date] = day.split("-");
  return Number(month) + "月" + Number(date) + "日";
}

export function daysBetween(from: string, to: string) {
  const a = new Date(from + "T00:00:00Z").getTime();
  const b = new Date(to + "T00:00:00Z").getTime();
  return Math.round((b - a) / 86_400_000);
}

export function detailStatus(
  item: Schedule,
  today: string,
): { label: string; tone: "active" | "upcoming" | "ended" } {
  const effectiveEnd =
    item.kind === "version" && item.version_ends_on ? item.version_ends_on : item.ends_on;
  const end = effectiveEnd || item.starts_on;
  if (!item.end_hint && end < today) return { label: "已结束", tone: "ended" };
  if (item.starts_on > today) {
    const diff = daysBetween(today, item.starts_on);
    return { label: diff === 1 ? "明日开启" : `${diff} 天后开启`, tone: "upcoming" };
  }
  if (effectiveEnd && effectiveEnd > today) {
    const left = daysBetween(today, effectiveEnd);
    return { label: `进行中 · 剩 ${left} 天`, tone: "active" };
  }
  if (effectiveEnd === today) return { label: "今日截止", tone: "active" };
  return { label: item.end_hint ? "进行中" : "今日进行", tone: "active" };
}

export function agendaTiming(item: Schedule, _today?: string) {
  return dateRange(item);
}

export function sourceUrl(value: string) {
  try {
    const url = new URL(value);
    if (url.protocol === "https:" || url.protocol === "http:") return url.href;
  } catch {
    // Missing or malformed sources still allow access to the site details.
  }
  return "";
}

export function monthLabel(month: string) {
  const [year, value] = month.split("-");
  return year + "年" + Number(value) + "月";
}

export function scheduleLabel(item: Schedule) {
  return item.version_phase || labels[item.kind];
}

export function compareSchedulePriority(left: Schedule, right: Schedule) {
  const byKind = KIND_PRIORITY[left.kind] - KIND_PRIORITY[right.kind];
  if (byKind) return byKind;
  if (left.kind === "banner" && right.kind === "banner") {
    const byTier = bannerPriorityTier(left) - bannerPriorityTier(right);
    if (byTier) return byTier;
  }
  return (left.starts_at ?? "").localeCompare(right.starts_at ?? "") || left.id - right.id;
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

export function compareTimelineSameDay(left: TimelineItem, right: TimelineItem) {
  const byKind = KIND_PRIORITY[left.kind] - KIND_PRIORITY[right.kind];
  if (byKind) return byKind;
  if (left.kind === "banner" && right.kind === "banner" && left.game === right.game) {
    const byTier = bannerPriorityTier(left) - bannerPriorityTier(right);
    if (byTier) return byTier;
  }
  if ("evidence" in left && "evidence" in right) return compareSchedulePriority(left, right);
  const byConfirmed = Number("evidence" in right) - Number("evidence" in left);
  if (byConfirmed) return byConfirmed;
  const a = left as SchedulePreview;
  const b = right as SchedulePreview;
  return (
    a.game.localeCompare(b.game, "zh-CN") ||
    phaseRank(a.phase) - phaseRank(b.phase) ||
    poolRank(a.pool) - poolRank(b.pool) ||
    a.id.localeCompare(b.id)
  );
}

export function formatVersionCardTitle(item: TimelineItem): string {
  if (item.kind !== "version" || item.game === "明日方舟") return item.title;
  if ("evidence" in item && !item.is_major_version) return item.title;
  const qualMatch = item.title.match(/\s*[（(](预计|暂定|待定)[）)]\s*$/);
  const qualifier = qualMatch && item.game !== "最终幻想14" ? `（${qualMatch[1]}）` : "";
  const raw = qualMatch ? item.title.slice(0, qualMatch.index).trim() : item.title.trim();
  const ver = raw.match(/(?<![\d.])(\d+\.\d+)/)?.[1] || (!("evidence" in item) ? item.version?.trim() || "" : "");
  const name = raw.match(/[「『【]([^」』】]+)[」』】]/)?.[1]?.trim() || "";
  if (ver && name) return `${ver}版本「${name}」${qualifier}`;
  if (ver) return `${ver}版本${qualifier}`;
  if (name) return `「${name}」版本${qualifier}`;
  return raw + qualifier;
}

export function versionSpanText(item: TimelineItem, { compact = false } = {}): string | null {
  if (item.kind !== "version" || !item.version_ends_on) return null;
  const start = "evidence" in item ? item.starts_on : (item.announced_on || item.estimated_on || item.starts_on);
  if (!start) return null;
  const startText = compact ? start.slice(5) : start;
  const endText = compact ? item.version_ends_on.slice(5) : item.version_ends_on;
  const suffix = item.version_ends_estimated ? "（预计）" : "";
  return `${startText} 至 ${endText}${suffix}`;
}

export function timelineTiming(item: Schedule, _day?: string) {
  const versionSpan = versionSpanText(item);
  if (versionSpan) return versionSpan;
  return dateRange(item);
}

export function previewTiming(item: SchedulePreview): string {
  const versionSpan = versionSpanText(item);
  if (versionSpan) return versionSpan;
  const start = item.announced_on || item.starts_on;
  if (start) {
    return dateRange({
      starts_on: start,
      starts_at: item.starts_at,
      ends_on: item.ends_on ?? null,
      ends_at: item.ends_at ?? null,
    });
  }
  return item.estimate || "日期待公布";
}

export function timelineDay(item: TimelineItem, today: string) {
  if ("evidence" in item) return item.starts_on < today ? today : item.starts_on;
  const day = item.announced_on || item.estimated_on || item.starts_on;
  return day && day >= today ? day : "";
}

export function TimelineIcon({
  game,
  iconUrl,
  className,
}: {
  game: string;
  iconUrl?: string | null;
  className?: string;
}) {
  const badge = gameBadge(game);
  return (
    <span
      className={cn(
        "relative inline-flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-black/5 bg-[var(--game-bg)] text-xs font-extrabold text-[var(--game-accent)] select-none",
        badge.tone,
        className,
      )}
      aria-hidden="true"
    >
      <span>{badge.short.slice(0, 2)}</span>
      {iconUrl ? (
        <img
          src={iconUrl}
          width={40}
          height={40}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          className="absolute inset-0 size-full object-cover"
          onError={(event) => {
            event.currentTarget.hidden = true;
          }}
        />
      ) : (
        badge.tone !== "game-other" &&
        badge.tone !== "game-launch" && (
          <Image
            src={"/game-icons/" + badge.tone.slice(5) + ".webp"}
            width={40}
            height={40}
            alt=""
            unoptimized
            className="absolute inset-0 size-full object-cover"
            onError={(event) => {
              event.currentTarget.hidden = true;
            }}
          />
        )
      )}
    </span>
  );
}
