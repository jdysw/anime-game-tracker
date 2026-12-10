"use client";

import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { gameBadge, labels } from "./calendar-filters";
import {
  KIND_BADGE_STYLES,
  TimelineIcon,
  bannerVersionLabel,
  monthAbbr,
  monthLabel,
  previewTiming,
  scheduleLabel,
  shortDate,
  sourceUrl,
  timelineTiming,
  weekdayLabel,
} from "./calendar-types";
import type { Schedule, SchedulePreview, TimelineItem } from "./calendar-types";

function isTwoColumnKind(kind: TimelineItem["kind"]) {
  return kind === "banner" || kind === "activity";
}

function itemVersionNumber(item: TimelineItem): string | null {
  if ("evidence" in item) return item.version?.number?.trim() || null;
  return item.version?.trim() || null;
}

function itemPhaseLabel(item: TimelineItem): string | null {
  return bannerVersionLabel(item) ?? ("evidence" in item ? item.version_phase || null : null);
}

function itemPreviewStatus(item: TimelineItem): "forecast" | "official_preview" | null {
  if ("evidence" in item) return null;
  return item.status === "forecast" ? "forecast" : "official_preview";
}

function uniformValue<T>(values: (T | null)[]): T | null {
  if (values.length === 0 || values.some((value) => value === null)) return null;
  const first = values[0] as T;
  return values.every((value) => value === first) ? first : null;
}

const WEAPON_BANNER_RE =
  /神铸赋形|武库申领|重构申领|羁点观测|限时独白|武器(?:活动)?(?:祈愿|唤取|跃迁|频段|申领)|音擎频段|流光定影|弧盘研募|武器池/;

function isWeaponBanner(item: TimelineItem): boolean {
  if (!("evidence" in item) && item.pool === "weapon") return true;
  return WEAPON_BANNER_RE.test(item.title);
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

function bannerPoolBadge(item: TimelineItem): { label: string; className: string } {
  if (isWeaponBanner(item)) {
    return { label: "武器池", className: "bg-[#e8eef7] text-[#3f5878]" };
  }
  if (/集录祈愿/.test(item.title)) {
    return { label: "集录池", className: "bg-[#f4ece0] text-[#7c582b]" };
  }
  return { label: "角色池", className: "bg-primary/10 text-primary" };
}

function orderPairedBanners(group: TimelineItem[]): TimelineItem[] {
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

function groupDailyBanners(items: TimelineItem[]) {
  const groups: TimelineItem[][] = [];
  const bannersByGame = new Map<string, TimelineItem[]>();
  for (const item of items) {
    const group = item.kind === "banner" ? bannersByGame.get(item.game) : undefined;
    if (group) {
      group.push(item);
      continue;
    }
    const next = [item];
    groups.push(next);
    if (item.kind === "banner") bannersByGame.set(item.game, next);
  }

  // Within any contiguous run of banner groups, put multi-banner groups (full-width)
  // before single-banner groups so single-banner games pair cleanly 2-by-2.
  const packed: TimelineItem[][] = [];
  let cursor = 0;
  while (cursor < groups.length) {
    if (groups[cursor][0].kind !== "banner") {
      packed.push(groups[cursor]);
      cursor += 1;
      continue;
    }
    let end = cursor;
    while (end < groups.length && groups[end][0].kind === "banner") end += 1;
    const slice = groups.slice(cursor, end);
    packed.push(...slice.filter((g) => g.length > 1), ...slice.filter((g) => g.length === 1));
    cursor = end;
  }
  return packed;
}

function isSingleCellGroup(group: TimelineItem[]) {
  return group.length === 1 && isTwoColumnKind(group[0].kind);
}

function shouldSpanFullWidth(groups: TimelineItem[][], index: number) {
  if (!isSingleCellGroup(groups[index])) return true;
  let start = index;
  while (start > 0 && isSingleCellGroup(groups[start - 1])) start -= 1;
  let end = index;
  while (end < groups.length - 1 && isSingleCellGroup(groups[end + 1])) end += 1;
  const runLength = end - start + 1;
  return index === end && runLength % 2 === 1;
}

export default function TimelineList({
  months,
  onSelectEvent,
  onSelectPreview,
}: {
  months: Map<string, Map<string, TimelineItem[]>>;
  onSelectEvent: (item: Schedule) => void;
  onSelectPreview: (item: SchedulePreview) => void;
}) {
  return (
    <div className="space-y-7">
      {[...months].map(([month, days]) => (
        <section key={month} aria-label={month ? monthLabel(month) : "日期待公布"} className="space-y-3">
          {month && (
            <h3 className="flex items-baseline gap-2 border-b border-border/50 pb-2">
              <span className="text-lg font-extrabold tracking-tight text-foreground">
                {Number(month.slice(5))}月
              </span>
              <small className="text-xs font-medium text-muted-foreground tabular-nums">
                {monthAbbr.format(new Date(month + "-01T00:00:00Z"))} · {month.slice(0, 4)}
              </small>
            </h3>
          )}

          <ol className="space-y-3">
            {[...days].map(([day, items]) => {
              const weekday = day && weekdayLabel.format(new Date(day + "T00:00:00Z"));
              const groups = groupDailyBanners(items);

              const renderStandaloneCard = (item: TimelineItem, span: boolean) => {
                const badge = gameBadge(item.game);
                const versionLabel = bannerVersionLabel(item);

                if (!("evidence" in item)) {
                  const href = sourceUrl(item.url);
                  const dateCopy = previewTiming(item);
                  return (
                    <li
                      key={item.id}
                      className={cn(
                        "flex items-center gap-1 rounded-xl border border-dashed border-border/75 bg-card pr-2 transition hover:border-primary/35 hover:bg-secondary/30",
                        span && "md:col-span-2",
                        badge.tone,
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => onSelectPreview(item)}
                        className="flex min-w-0 flex-1 items-center gap-3 px-3.5 py-2.5 text-left"
                      >
                        <TimelineIcon game={item.game} />
                        <span className="min-w-0 flex-1 space-y-1">
                          <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                            <span className="font-semibold text-[var(--game-accent)]">
                              {item.game} {item.version}
                              {item.kind !== "banner" && item.phase && " · " + item.phase}
                            </span>
                            <Badge
                              variant="outline"
                              className={cn(
                                "rounded px-1.5 py-0 text-[10px] font-bold",
                                KIND_BADGE_STYLES[item.kind],
                              )}
                            >
                              {labels[item.kind]}
                            </Badge>
                            {item.kind === "banner" && (() => {
                              const poolBadge = bannerPoolBadge(item);
                              return (
                                <span className={cn("rounded px-1.5 py-0.5 text-[10px] font-semibold", poolBadge.className)}>
                                  {poolBadge.label}
                                </span>
                              );
                            })()}
                            {versionLabel && (
                              <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium">
                                {versionLabel}
                              </span>
                            )}
                            <Badge
                              variant="outline"
                              className={cn(
                                "rounded px-1.5 py-0 text-[10px] font-semibold",
                                item.status === "forecast"
                                  ? "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]"
                                  : "border-border bg-secondary text-primary",
                              )}
                            >
                              {item.status === "forecast" ? "预测" : "官方预告"}
                            </Badge>
                          </span>
                          <strong className="block break-words text-sm leading-snug font-bold text-foreground">
                            {item.title}
                          </strong>
                          <span className="block text-xs text-muted-foreground tabular-nums">
                            {dateCopy} · {item.source}
                          </span>
                        </span>
                      </button>

                      {href && (
                        <a
                          href={href}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={item.status === "forecast" ? "查看来源" : "打开官方公告"}
                          aria-label={(item.status === "forecast" ? "查看来源：" : "打开官方公告：") + item.title}
                          className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-secondary hover:text-primary"
                        >
                          <ExternalLink className="size-3.5" />
                        </a>
                      )}
                    </li>
                  );
                }

                const href = sourceUrl(item.evidence.url);
                const timing = timelineTiming(item, day);

                return (
                  <li
                    key={item.id}
                    className={cn(
                      "flex items-center gap-1 rounded-xl border border-border/75 bg-card pr-2 transition hover:border-primary/35 hover:bg-secondary/30",
                      span && "md:col-span-2",
                      badge.tone,
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => onSelectEvent(item)}
                      className="flex min-w-0 flex-1 items-center gap-3 px-3.5 py-2.5 text-left"
                    >
                      <TimelineIcon game={item.game} iconUrl={item.icon_url} />
                      <span className="min-w-0 flex-1 space-y-1">
                        <span className="flex flex-wrap items-center gap-1.5 text-xs">
                          <span className="font-semibold text-[var(--game-accent)]">
                            {item.game}
                            {item.kind !== "version" && item.version?.number ? ` ${item.version.number}` : ""}
                          </span>
                          <Badge
                            variant="outline"
                            className={cn("rounded px-1.5 py-0 text-[10px] font-bold", KIND_BADGE_STYLES[item.kind])}
                          >
                            {scheduleLabel(item)}
                          </Badge>
                          {item.kind === "banner" && (() => {
                            const poolBadge = bannerPoolBadge(item);
                            return (
                              <span className={cn("rounded px-1.5 py-0.5 text-[10px] font-semibold", poolBadge.className)}>
                                {poolBadge.label}
                              </span>
                            );
                          })()}
                          {(versionLabel || (item.kind === "activity" && item.version)) && (
                            <span
                              title={item.version?.title}
                              className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                            >
                              {versionLabel ?? (item.version?.number ? item.version.number + " 版本同期" : "版本同期")}
                            </span>
                          )}
                        </span>
                        <strong className="block break-words text-sm leading-snug font-bold text-foreground">
                          {item.title}
                        </strong>
                        {timing && <span className="block text-xs text-muted-foreground tabular-nums">{timing}</span>}
                      </span>
                    </button>

                    {href && (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        title="打开官方公告"
                        aria-label={"打开官方公告：" + item.title}
                        className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-secondary hover:text-primary"
                      >
                        <ExternalLink className="size-3.5" />
                      </a>
                    )}
                  </li>
                );
              };

              const renderCompactBannerCard = (
                item: TimelineItem,
                options: {
                  showPreviewStatus: boolean;
                },
              ) => {
                const { showPreviewStatus } = options;
                const poolBadge = bannerPoolBadge(item);
                const phaseTag = itemPhaseLabel(item);
                const previewStatus = showPreviewStatus ? itemPreviewStatus(item) : null;

                const badgeRow = (
                  <span className="flex flex-wrap items-center gap-1.5">
                    <span className={cn("rounded px-1.5 py-0.5 text-[10px] font-semibold", poolBadge.className)}>
                      {poolBadge.label}
                    </span>
                    {phaseTag && (
                      <span
                        title={"evidence" in item ? item.version?.title : undefined}
                        className="rounded bg-background/85 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                      >
                        {phaseTag}
                      </span>
                    )}
                    {previewStatus && (
                      <Badge
                        variant="outline"
                        className={cn(
                          "rounded px-1.5 py-0 text-[10px] font-semibold",
                          previewStatus === "forecast"
                            ? "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]"
                            : "border-border bg-secondary text-primary",
                        )}
                      >
                        {previewStatus === "forecast" ? "预测" : "官方预告"}
                      </Badge>
                    )}
                  </span>
                );

                if (!("evidence" in item)) {
                  const href = sourceUrl(item.url);
                  const dateCopy = previewTiming(item);
                  return (
                    <li
                      key={item.id}
                      className="flex items-center gap-1 rounded-lg bg-muted/35 pr-1.5 transition hover:bg-secondary/50 md:last:odd:col-span-2"
                    >
                      <button
                        type="button"
                        onClick={() => onSelectPreview(item)}
                        className="flex min-w-0 flex-1 flex-col gap-1 px-3 py-2.5 text-left"
                      >
                        {badgeRow}
                        <strong className="block break-words text-sm leading-snug font-bold text-foreground">
                          {item.title}
                        </strong>
                        <span className="block text-xs text-muted-foreground tabular-nums">
                          {dateCopy} · {item.source}
                        </span>
                      </button>

                      {href && (
                        <a
                          href={href}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={item.status === "forecast" ? "查看来源" : "打开官方公告"}
                          aria-label={(item.status === "forecast" ? "查看来源：" : "打开官方公告：") + item.title}
                          className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-card/80 hover:text-primary"
                        >
                          <ExternalLink className="size-3.5" />
                        </a>
                      )}
                    </li>
                  );
                }

                const href = sourceUrl(item.evidence.url);
                const rawTiming = timelineTiming(item, day);
                const timing =
                  rawTiming ||
                  (item.evidence.excerpt?.includes("版本更新后")
                    ? `${shortDate(item.starts_on)} · 版本更新后开启`
                    : `${shortDate(item.starts_on)}开启`);

                return (
                  <li
                    key={item.id}
                    className="flex items-center gap-1 rounded-lg bg-muted/45 pr-1.5 transition hover:bg-secondary/55 md:last:odd:col-span-2"
                  >
                    <button
                      type="button"
                      onClick={() => onSelectEvent(item)}
                      className="flex min-w-0 flex-1 flex-col gap-1 px-3 py-2.5 text-left"
                    >
                      {badgeRow}
                      <strong className="block break-words text-sm leading-snug font-bold text-foreground">
                        {item.title}
                      </strong>
                      <span className="block text-xs text-muted-foreground tabular-nums">{timing}</span>
                    </button>

                    {href && (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        title="打开官方公告"
                        aria-label={"打开官方公告：" + item.title}
                        className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-card/80 hover:text-primary"
                      >
                        <ExternalLink className="size-3.5" />
                      </a>
                    )}
                  </li>
                );
              };

              return (
                <li
                  key={day}
                  className="grid grid-cols-1 gap-2.5 sm:grid-cols-[72px_minmax(0,1fr)] sm:gap-4"
                >
                  {day ? (
                    <time
                      dateTime={day}
                      aria-label={shortDate(day) + " " + weekday}
                      className="flex items-baseline gap-2 pt-1 text-foreground sm:flex-col sm:items-center sm:gap-0.5 sm:text-center"
                    >
                      <strong className="text-xl leading-none font-extrabold tracking-tight tabular-nums">
                        {day.slice(-2)}
                      </strong>
                      <span className="text-xs font-medium text-muted-foreground">{weekday}</span>
                    </time>
                  ) : (
                    <span className="pt-1 text-xs font-semibold text-muted-foreground sm:text-center">
                      日期待公布
                    </span>
                  )}

                  <ul className="grid grid-cols-1 gap-2 md:grid-cols-2">
                    {groups.map((group, index) => {
                      const fullWidth = shouldSpanFullWidth(groups, index);
                      if (group.length === 1) return renderStandaloneCard(group[0], fullWidth);

                      const leader = group[0];
                      const badge = gameBadge(leader.game);
                      const groupIconUrl = group.find(
                        (item): item is Schedule => "evidence" in item && Boolean(item.icon_url),
                      )?.icon_url;
                      const versionSet = new Set(
                        group.map(itemVersionNumber).filter((value): value is string => Boolean(value)),
                      );
                      const sharedVersion = versionSet.size === 1 ? [...versionSet][0] : null;
                      const sharedPreviewStatus = uniformValue(group.map(itemPreviewStatus));

                      return (
                        <li
                          key={"banners-" + leader.game}
                          className={cn(
                            "rounded-xl border bg-card md:col-span-2",
                            sharedPreviewStatus ? "border-dashed border-border/75" : "border-border/75",
                            badge.tone,
                          )}
                        >
                          <div className="flex items-center justify-between gap-2 px-3.5 pt-3 pb-1.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <TimelineIcon
                                game={leader.game}
                                iconUrl={groupIconUrl}
                                className="size-6 rounded-md text-[10px]"
                              />
                              <strong className="text-sm font-bold text-[var(--game-accent)]">
                                {leader.game}
                              </strong>
                              {sharedVersion && (
                                <span className="text-xs font-semibold text-muted-foreground tabular-nums">
                                  {sharedVersion}
                                </span>
                              )}
                              <Badge
                                variant="outline"
                                className={cn(
                                  "rounded px-1.5 py-0 text-[10px] font-bold",
                                  KIND_BADGE_STYLES.banner,
                                )}
                              >
                                {labels.banner}
                              </Badge>
                              {sharedPreviewStatus && (
                                <Badge
                                  variant="outline"
                                  className={cn(
                                    "rounded px-1.5 py-0 text-[10px] font-semibold",
                                    sharedPreviewStatus === "forecast"
                                      ? "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]"
                                      : "border-border bg-secondary text-primary",
                                  )}
                                >
                                  {sharedPreviewStatus === "forecast" ? "预测" : "官方预告"}
                                </Badge>
                              )}
                            </div>
                            <span className="shrink-0 text-xs font-medium text-muted-foreground tabular-nums">
                              {group.length} 个卡池
                            </span>
                          </div>
                          <ul
                            aria-label={leader.game + "卡池"}
                            className="grid grid-cols-1 gap-2 px-2.5 pb-2.5 md:grid-cols-2"
                          >
                            {orderPairedBanners(group).map((item) =>
                              renderCompactBannerCard(item, {
                                showPreviewStatus: !sharedPreviewStatus,
                              }),
                            )}
                          </ul>
                        </li>
                      );
                    })}
                  </ul>
                </li>
              );
            })}
          </ol>
        </section>
      ))}
    </div>
  );
}
