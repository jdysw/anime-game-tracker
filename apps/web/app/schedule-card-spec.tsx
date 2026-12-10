"use client";

import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { gameBadge, labels } from "./calendar-filters";
import type { Kind } from "./calendar-filters";
import {
  KIND_BADGE_STYLES,
  TimelineIcon,
  bannerVersionLabel,
  previewTiming,
  scheduleLabel,
  sourceUrl,
  timelineTiming,
} from "./calendar-types";
import type { Schedule, SchedulePreview, TimelineItem } from "./calendar-types";

export const GROUP_COUNT_NOUN: Record<"banner" | "activity", string> = {
  banner: "个卡池",
  activity: "个活动",
};

export function isGroupableKind(kind: Kind): boolean {
  return kind === "banner" || kind === "activity";
}

const WEAPON_BANNER_RE =
  /神铸赋形|武库申领|重构申领|羁点观测|限时独白|武器(?:活动)?(?:祈愿|唤取|跃迁|频段|申领)|光锥(?:活动)?跃迁|音擎频段|流光定影|弧盘研募|武器池/;

export function isWeaponBanner(item: TimelineItem): boolean {
  if (!("evidence" in item) && item.pool === "weapon") return true;
  return WEAPON_BANNER_RE.test(item.title);
}

export function bannerPoolBadge(item: TimelineItem): { label: string; className: string } {
  if (isWeaponBanner(item)) {
    return { label: "武器池", className: "bg-[#e8eef7] text-[#3f5878]" };
  }
  if (/集录祈愿/.test(item.title)) {
    return { label: "集录池", className: "bg-[#f4ece0] text-[#7c582b]" };
  }
  return { label: "角色池", className: "bg-primary/10 text-primary" };
}

function bannerFamily(title: string): string | null {
  if (/重构寻访|重构申领/.test(title)) return "reconstruction";
  if (/特许寻访|武库申领/.test(title)) return "chartered";
  if (/弦定观测|羁点观测/.test(title)) return "promilia";
  if (/限时剧目|限时独白/.test(title)) return "silverpalace";
  return null;
}

function quotedPoolName(title: string): string | null {
  const m = title.match(/「([^」]+)」/);
  return m ? m[1] : null;
}

function sameScheduleWindow(a: TimelineItem, b: TimelineItem): boolean {
  if ("evidence" in a && "evidence" in b) {
    return a.starts_on === b.starts_on && a.ends_on === b.ends_on;
  }
  if (!("evidence" in a) && !("evidence" in b)) {
    return Boolean(a.version && a.version === b.version && a.phase === b.phase);
  }
  return false;
}

function sameStartDay(a: TimelineItem, b: TimelineItem): boolean {
  const startA = "evidence" in a ? a.starts_on : a.announced_on || a.estimated_on || a.starts_on;
  const startB = "evidence" in b ? b.starts_on : b.announced_on || b.estimated_on || b.starts_on;
  return Boolean(startA && startB && startA === startB);
}

function pairMatchScore(role: TimelineItem, weapon: TimelineItem): number {
  if ("evidence" in role && "evidence" in weapon) {
    const pool = quotedPoolName(role.title);
    if (pool && weapon.evidence.excerpt?.includes(`「${pool}」`)) return 4;
  }
  const famRole = bannerFamily(role.title);
  const famWeapon = bannerFamily(weapon.title);
  const sameWin = sameScheduleWindow(role, weapon);
  if (famRole && famRole === famWeapon && sameWin) return 3;
  if (sameWin) return 2;
  if (famRole && famRole === famWeapon && sameStartDay(role, weapon)) return 2;
  if (sameStartDay(role, weapon)) return 1;
  return 1;
}

export function orderPairedBanners(group: TimelineItem[]): TimelineItem[] {
  const roles = group.filter((item) => !isWeaponBanner(item));
  const weapons = group.filter((item) => isWeaponBanner(item));
  if (roles.length === 0 || weapons.length === 0) return group;

  const usedRoles = new Set<number>();
  const paired: TimelineItem[] = [];
  const unmatchedWeapons: TimelineItem[] = [];

  for (const weapon of weapons) {
    let bestIdx = -1;
    let bestScore = -1;
    for (let i = 0; i < roles.length; i += 1) {
      if (usedRoles.has(i)) continue;
      const score = pairMatchScore(roles[i], weapon);
      if (score > bestScore) {
        bestScore = score;
        bestIdx = i;
      }
    }
    if (bestIdx >= 0) {
      usedRoles.add(bestIdx);
      paired.push(roles[bestIdx], weapon);
    } else {
      unmatchedWeapons.push(weapon);
    }
  }

  const unmatchedRoles = roles.filter((_, idx) => !usedRoles.has(idx));
  const leftovers = group.filter((item) => unmatchedRoles.includes(item) || unmatchedWeapons.includes(item));
  return [...paired, ...leftovers];
}

export function itemVersionNumber(item: TimelineItem): string | null {
  if ("evidence" in item) return item.version?.number?.trim() || null;
  return item.version?.trim() || null;
}

export function itemPhaseLabel(item: TimelineItem): string | null {
  if (item.kind === "banner") {
    return bannerVersionLabel(item) ?? ("evidence" in item ? item.version_phase || null : null);
  }
  if (item.kind === "activity") {
    return "evidence" in item && item.version ? "版本同期" : null;
  }
  return null;
}

export function itemPreviewStatus(item: TimelineItem): "forecast" | "official_preview" | null {
  if ("evidence" in item) return null;
  return item.status === "forecast" ? "forecast" : "official_preview";
}

export function itemTimingCopy(item: TimelineItem, day: string): string {
  if (!("evidence" in item)) {
    return `${previewTiming(item)} · ${item.source}`;
  }
  const base = timelineTiming(item, day);
  if (!item.starts_at && !item.ends_on && !item.end_hint && item.kind === "banner" && item.evidence.excerpt?.includes("版本更新后")) {
    return `${base} · 版本更新后开启`;
  }
  return base;
}

export function itemHref(item: TimelineItem): string {
  return sourceUrl("evidence" in item ? item.evidence.url : item.url);
}

export function uniformValue<T>(values: (T | null)[]): T | null {
  if (values.length === 0 || values.some((value) => value === null)) return null;
  const first = values[0] as T;
  return values.every((value) => value === first) ? first : null;
}

function PreviewStatusBadge({ status }: { status: "forecast" | "official_preview" }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "rounded px-1.5 py-0 text-[10px] font-semibold",
        status === "forecast"
          ? "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]"
          : "border-border bg-secondary text-primary",
      )}
    >
      {status === "forecast" ? "预测" : "官方预告"}
    </Badge>
  );
}

export function ScheduleBadgeStrip({
  item,
  showKind = true,
  showPreviewStatus = true,
  surface = "card",
}: {
  item: TimelineItem;
  showKind?: boolean;
  showPreviewStatus?: boolean;
  surface?: "card" | "compact";
}) {
  const kindLabel = "evidence" in item ? scheduleLabel(item) : labels[item.kind];
  const poolBadge = item.kind === "banner" ? bannerPoolBadge(item) : null;
  const phaseTag = itemPhaseLabel(item);
  const previewStatus = showPreviewStatus ? itemPreviewStatus(item) : null;

  if (!showKind && !poolBadge && !phaseTag && !previewStatus) return null;

  return (
    <>
      {showKind && (
        <Badge
          variant="outline"
          className={cn("rounded px-1.5 py-0 text-[10px] font-bold", KIND_BADGE_STYLES[item.kind])}
        >
          {kindLabel}
        </Badge>
      )}
      {poolBadge && (
        <span className={cn("rounded px-1.5 py-0.5 text-[10px] font-semibold", poolBadge.className)}>
          {poolBadge.label}
        </span>
      )}
      {phaseTag && (
        <span
          title={"evidence" in item ? item.version?.title : undefined}
          className={cn(
            "rounded px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground",
            surface === "compact" ? "bg-background/85" : "bg-muted",
          )}
        >
          {phaseTag}
        </span>
      )}
      {previewStatus && <PreviewStatusBadge status={previewStatus} />}
    </>
  );
}

export function TimelineCard({
  item,
  day,
  variant,
  spanFullWidth = false,
  showPreviewStatus = true,
  onSelectEvent,
  onSelectPreview,
}: {
  item: TimelineItem;
  day: string;
  variant: "standalone" | "compact";
  spanFullWidth?: boolean;
  showPreviewStatus?: boolean;
  onSelectEvent: (item: Schedule) => void;
  onSelectPreview: (item: SchedulePreview) => void;
}) {
  const isPreview = !("evidence" in item);
  const href = itemHref(item);
  const timing = itemTimingCopy(item, day);
  const linkTitle = isPreview && item.status === "forecast" ? "查看来源" : "打开官方公告";
  const handleSelect = () => {
    if ("evidence" in item) onSelectEvent(item);
    else onSelectPreview(item);
  };

  if (variant === "compact") {
    const badges = (
      <ScheduleBadgeStrip
        item={item}
        showKind={false}
        showPreviewStatus={showPreviewStatus}
        surface="compact"
      />
    );
    const hasCompactBadges =
      item.kind === "banner" || Boolean(itemPhaseLabel(item)) || Boolean(showPreviewStatus && itemPreviewStatus(item));

    return (
      <li
        className={cn(
          "flex items-center gap-1 rounded-lg pr-1.5 transition md:last:odd:col-span-2",
          isPreview ? "bg-muted/35 hover:bg-secondary/50" : "bg-muted/45 hover:bg-secondary/55",
        )}
      >
        <button
          type="button"
          onClick={handleSelect}
          className="flex min-w-0 flex-1 flex-col gap-1 px-3 py-2.5 text-left"
        >
          {hasCompactBadges && <span className="flex flex-wrap items-center gap-1.5">{badges}</span>}
          <strong className="block break-words text-sm leading-snug font-bold text-foreground">{item.title}</strong>
          <span className="block text-xs text-muted-foreground tabular-nums">{timing}</span>
        </button>

        {href && (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            title={linkTitle}
            aria-label={linkTitle + "：" + item.title}
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-card/80 hover:text-primary"
          >
            <ExternalLink className="size-3.5" />
          </a>
        )}
      </li>
    );
  }

  const badge = gameBadge(item.game);
  const versionNum = item.kind !== "version" ? itemVersionNumber(item) : null;
  const previewPhase = isPreview && item.kind !== "banner" ? item.phase : null;

  return (
    <li
      className={cn(
        "flex items-center gap-1 rounded-xl border bg-card pr-2 transition hover:border-primary/35 hover:bg-secondary/30",
        isPreview ? "border-dashed border-border/75" : "border-border/75",
        spanFullWidth && "md:col-span-2",
        badge.tone,
      )}
    >
      <button
        type="button"
        onClick={handleSelect}
        className="flex min-w-0 flex-1 items-center gap-3 px-3.5 py-2.5 text-left"
      >
        <TimelineIcon game={item.game} iconUrl={"evidence" in item ? item.icon_url : undefined} />
        <span className="min-w-0 flex-1 space-y-1">
          <span className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="font-semibold text-[var(--game-accent)]">
              {item.game}
              {versionNum ? ` ${versionNum}` : ""}
              {previewPhase ? ` · ${previewPhase}` : ""}
            </span>
            <ScheduleBadgeStrip item={item} showKind={true} showPreviewStatus={true} surface="card" />
          </span>
          <strong className="block break-words text-sm leading-snug font-bold text-foreground">{item.title}</strong>
          {timing && <span className="block text-xs text-muted-foreground tabular-nums">{timing}</span>}
        </span>
      </button>

      {href && (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          title={linkTitle}
          aria-label={linkTitle + "：" + item.title}
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-secondary hover:text-primary"
        >
          <ExternalLink className="size-3.5" />
        </a>
      )}
    </li>
  );
}

export function TimelineGroupCard({
  group,
  day,
  onSelectEvent,
  onSelectPreview,
}: {
  group: TimelineItem[];
  day: string;
  onSelectEvent: (item: Schedule) => void;
  onSelectPreview: (item: SchedulePreview) => void;
}) {
  const leader = group[0];
  const groupKind = leader.kind as "banner" | "activity";
  const badge = gameBadge(leader.game);
  const groupIconUrl = group.find(
    (item): item is Schedule => "evidence" in item && Boolean(item.icon_url),
  )?.icon_url;
  const versionSet = new Set(group.map(itemVersionNumber).filter((value): value is string => Boolean(value)));
  const sharedVersion = versionSet.size === 1 ? [...versionSet][0] : null;
  const sharedPreviewStatus = uniformValue(group.map(itemPreviewStatus));
  const ordered = groupKind === "banner" ? orderPairedBanners(group) : group;

  return (
    <li
      className={cn(
        "rounded-xl border bg-card md:col-span-2",
        sharedPreviewStatus ? "border-dashed border-border/75" : "border-border/75",
        badge.tone,
      )}
    >
      <div className="flex items-center justify-between gap-2 px-3.5 pt-3 pb-1.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <TimelineIcon game={leader.game} iconUrl={groupIconUrl} className="size-6 rounded-md text-[10px]" />
          <strong className="text-sm font-bold text-[var(--game-accent)]">{leader.game}</strong>
          {sharedVersion && (
            <span className="text-xs font-semibold text-muted-foreground tabular-nums">{sharedVersion}</span>
          )}
          <Badge
            variant="outline"
            className={cn("rounded px-1.5 py-0 text-[10px] font-bold", KIND_BADGE_STYLES[groupKind])}
          >
            {labels[groupKind]}
          </Badge>
          {sharedPreviewStatus && <PreviewStatusBadge status={sharedPreviewStatus} />}
        </div>
        <span className="shrink-0 text-xs font-medium text-muted-foreground tabular-nums">
          {group.length} {GROUP_COUNT_NOUN[groupKind]}
        </span>
      </div>
      <ul aria-label={leader.game + labels[groupKind]} className="grid grid-cols-1 gap-2 px-2.5 pb-2.5 md:grid-cols-2">
        {ordered.map((item) => (
          <TimelineCard
            key={item.id}
            item={item}
            day={day}
            variant="compact"
            showPreviewStatus={!sharedPreviewStatus}
            onSelectEvent={onSelectEvent}
            onSelectPreview={onSelectPreview}
          />
        ))}
      </ul>
    </li>
  );
}
