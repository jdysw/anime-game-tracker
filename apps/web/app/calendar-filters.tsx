"use client";

import { useEffect, useRef, useState } from "react";
import { Search, SlidersHorizontal, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

export const labels = {
  launch: "开服",
  version: "版本更新",
  livestream: "前瞻直播",
  banner: "卡池",
  activity: "限时活动",
};
export type Kind = keyof typeof labels;
export const KIND_PRIORITY: Record<Kind, number> = {
  launch: 0,
  version: 1,
  livestream: 2,
  banner: 3,
  activity: 4,
};
export type Filters = {
  query: string;
  kinds: Kind[];
  games: string[];
  from: string;
  to: string;
  hiddenGames: string[];
};
type Filterable = {
  kind: Kind;
  game: string;
  title: string;
  starts_on: string;
  ends_on: string | null;
  starts_at: string | null;
  ends_at: string | null;
  end_hint?: string;
  activity_type?: "banner" | "other" | null;
};

export const emptyFilters: Filters = {
  query: "",
  kinds: [],
  games: [],
  from: "",
  to: "",
  hiddenGames: [],
};

const GAME_META: Record<string, { short: string; tone: string }> = {
  "明日方舟": { short: "方舟", tone: "game-arknights" },
  "明日方舟：终末地": { short: "终末地", tone: "game-endfield" },
  "崩坏：星穹铁道": { short: "星铁", tone: "game-starrail" },
  "绝区零": { short: "绝区零", tone: "game-zzz" },
  "原神": { short: "原神", tone: "game-genshin" },
  "鸣潮": { short: "鸣潮", tone: "game-wuwa" },
  "重返未来：1999": { short: "1999", tone: "game-re1999" },
  "异环": { short: "异环", tone: "game-nte" },
  "最终幻想14": { short: "FF14", tone: "game-ffxiv" },
  "白银之城": { short: "白银之城", tone: "game-silverpalace" },
  "蓝色星原：旅谣": { short: "星原", tone: "game-promilia" },
};

export function gameBadge(game: string) {
  return GAME_META[game] ?? { short: game.slice(0, 4), tone: "game-other" };
}

export function filtersActive(filters: Filters) {
  return Boolean(filters.query.trim() || filters.kinds.length || filters.games.length || filters.from || filters.to);
}

export function matchesSchedule(item: Filterable, filters: Filters) {
  const end = item.ends_on || item.starts_on;
  const matchesKind = filters.kinds.length ? filters.kinds.includes(item.kind) : item.kind !== "activity";
  if (
    filters.hiddenGames.includes(item.game) ||
    !matchesKind ||
    (filters.games.length && !filters.games.includes(item.game)) ||
    (filters.from && !item.end_hint && end < filters.from) ||
    (filters.to && item.starts_on > filters.to)
  ) {
    return false;
  }
  const searchable = (item.title + " " + item.game).normalize("NFKC").toLowerCase();
  const terms = filters.query.normalize("NFKC").toLowerCase().trim().split(/\s+/);
  return terms.every((term) => searchable.includes(term));
}

function toggle<T>(values: T[], target: T): T[] {
  return values.includes(target) ? values.filter((value) => value !== target) : [...values, target];
}

export function toggleKind(kinds: Kind[], target: Kind): Kind[] {
  if (target === "activity") return kinds.includes(target) ? [] : [target];
  return toggle(
    kinds.filter((kind) => kind !== "activity"),
    target,
  );
}

const filterChipClass =
  "inline-flex min-h-[30px] items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition";

export default function CalendarFilters({
  filters,
  games,
  onChange,
}: {
  filters: Filters;
  games: string[];
  onChange: (filters: Filters) => void;
}) {
  const [managing, setManaging] = useState(false);
  const [searching, setSearching] = useState(false);
  const [gameSearch, setGameSearch] = useState("");
  const searchInputRef = useRef<HTMLInputElement>(null);
  const cleanGames = games.filter((game) => game && game !== "新游开服");
  const visibleGames = cleanGames.filter((game) => !filters.hiddenGames.includes(game));
  const hiddenCount = cleanGames.filter((game) => filters.hiddenGames.includes(game)).length;
  const normalizedSearch = gameSearch.normalize("NFKC").toLowerCase().trim();
  const managedGames = cleanGames.filter(
    (game) => !normalizedSearch || game.normalize("NFKC").toLowerCase().includes(normalizedSearch),
  );
  const searchOpen = searching || Boolean(filters.query.trim());

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)) return;
      event.preventDefault();
      setSearching(true);
      requestAnimationFrame(() => searchInputRef.current?.focus());
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  function openSearch() {
    if (searchOpen && !filters.query.trim()) {
      setSearching(false);
      return;
    }
    setSearching(true);
    requestAnimationFrame(() => searchInputRef.current?.focus());
  }

  function closeSearch() {
    setSearching(false);
    if (filters.query) onChange({ ...filters, query: "" });
  }

  function toggleHidden(game: string) {
    const nextHidden = toggle(filters.hiddenGames, game);
    const nextSelected = nextHidden.includes(game)
      ? filters.games.filter((item) => item !== game)
      : filters.games;
    onChange({ ...filters, hiddenGames: nextHidden, games: nextSelected });
  }

  return (
    <Card className="gap-2.5 py-3.5 shadow-xs" aria-label="筛选日程">
      <CardContent className="space-y-2.5 px-4 sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-x-3.5 gap-y-2">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="事件类型">
            <button
              type="button"
              aria-pressed={!filters.kinds.length}
              title="展示开服、版本更新、前瞻直播与卡池（限时活动单独查看）"
              onClick={() => onChange({ ...filters, kinds: [] })}
              className={cn(
                filterChipClass,
                !filters.kinds.length
                  ? "border-primary bg-primary font-bold text-primary-foreground"
                  : "border-border bg-transparent text-muted-foreground hover:bg-secondary/75 hover:text-foreground",
              )}
            >
              全部
            </button>

            {(Object.keys(labels) as Kind[])
              .filter((kind) => kind !== "activity")
              .map((kind) => {
                const pressed = filters.kinds.includes(kind);
                return (
                  <button
                    key={kind}
                    type="button"
                    aria-pressed={pressed}
                    onClick={() => onChange({ ...filters, kinds: toggleKind(filters.kinds, kind) })}
                    className={cn(
                      filterChipClass,
                      pressed
                        ? "border-primary bg-primary font-bold text-primary-foreground"
                        : "border-border bg-transparent text-muted-foreground hover:bg-secondary/75 hover:text-foreground",
                    )}
                  >
                    {labels[kind]}
                  </button>
                );
              })}

            <span className="ml-0.5 inline-flex border-l border-border pl-2">
              <button
                type="button"
                aria-pressed={filters.kinds.includes("activity")}
                title="单独查看非卡池限时活动"
                onClick={() => onChange({ ...filters, kinds: toggleKind(filters.kinds, "activity") })}
                className={cn(
                  filterChipClass,
                  filters.kinds.includes("activity")
                    ? "border-primary bg-primary font-bold text-primary-foreground"
                    : "border-border bg-transparent text-muted-foreground hover:bg-secondary/75 hover:text-foreground",
                )}
              >
                {labels.activity}
              </button>
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="xs"
              aria-expanded={searchOpen}
              title="搜索角色、卡池或活动（快捷键 /）"
              onClick={openSearch}
              className={cn(
                "h-[30px] rounded-full px-3 text-xs font-semibold",
                searchOpen
                  ? "border-[#9ab5a7] bg-secondary text-primary"
                  : "border-border bg-background text-muted-foreground hover:bg-secondary/70 hover:text-foreground",
              )}
            >
              <Search className="size-3.5" />
              <span>搜索</span>
            </Button>

            {cleanGames.length > 0 && (
              <Popover open={managing} onOpenChange={setManaging}>
                <PopoverTrigger asChild>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    aria-expanded={managing}
                    className={cn(
                      "h-[30px] rounded-full px-3 text-xs font-semibold",
                      hiddenCount > 0 && !managing
                        ? "border-[#e6cca0] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)] hover:bg-[#faeacd]"
                        : managing
                          ? "border-[#9ab5a7] bg-secondary text-primary"
                          : "border-border bg-background text-muted-foreground hover:bg-secondary/70 hover:text-foreground",
                    )}
                  >
                    <SlidersHorizontal className="size-3.5" />
                    <span>{managing ? "完成管理" : hiddenCount > 0 ? `已隐藏 ${hiddenCount}` : "管理游戏"}</span>
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="end" className="w-[min(420px,calc(100vw-32px))] bg-card p-3.5" aria-label="管理游戏显示">
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <Input
                        type="search"
                        value={gameSearch}
                        placeholder="搜索要隐藏或恢复的游戏…"
                        onChange={(event) => setGameSearch(event.target.value)}
                        className="h-8 flex-1 bg-background text-xs"
                      />
                      <div className="flex items-center gap-1.5">
                        {hiddenCount > 0 && (
                          <Button
                            type="button"
                            variant="outline"
                            size="xs"
                            onClick={() => onChange({ ...filters, hiddenGames: [] })}
                          >
                            全部显示
                          </Button>
                        )}
                        <Button type="button" size="xs" onClick={() => setManaging(false)}>
                          完成
                        </Button>
                      </div>
                    </div>

                    <p className="text-[11px] leading-relaxed text-muted-foreground">
                      取消勾选即可在日历中隐藏该游戏（自动记住偏好）；随时可在此重新勾选恢复。
                    </p>

                    <div className="grid max-h-64 grid-cols-2 gap-1.5 overflow-y-auto pr-0.5">
                      {managedGames.map((game) => {
                        const hidden = filters.hiddenGames.includes(game);
                        const badge = gameBadge(game);
                        return (
                          <label
                            key={game}
                            className={cn(
                              "flex cursor-pointer items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs transition",
                              badge.tone,
                              hidden
                                ? "border-dashed border-border bg-muted/60 opacity-65"
                                : "border-border bg-background hover:border-[#b7c8bc] hover:bg-card",
                            )}
                          >
                            <input
                              type="checkbox"
                              checked={!hidden}
                              onChange={() => toggleHidden(game)}
                              className="size-3.5 shrink-0 accent-[var(--primary)]"
                            />
                            <i
                              className="inline-block size-2 shrink-0 rounded-full bg-[var(--game-accent)]"
                              aria-hidden="true"
                            />
                            <span className={cn("truncate font-medium", hidden && "text-muted-foreground line-through")}>
                              {game}
                            </span>
                            {hidden && <small className="ml-auto shrink-0 text-[10px] text-muted-foreground">已隐藏</small>}
                          </label>
                        );
                      })}
                      {managedGames.length === 0 && (
                        <p className="col-span-2 py-3 text-center text-xs text-muted-foreground">没有匹配的游戏。</p>
                      )}
                    </div>
                  </div>
                </PopoverContent>
              </Popover>
            )}

            {filtersActive(filters) && (
              <button
                type="button"
                onClick={() => {
                  setSearching(false);
                  onChange({ ...emptyFilters, hiddenGames: filters.hiddenGames });
                }}
                className="px-1 text-xs font-semibold text-primary underline underline-offset-2 hover:opacity-80"
              >
                清除
              </button>
            )}
          </div>
        </div>

        {searchOpen && (
          <div className="flex items-center gap-2 rounded-lg border border-[#c6d4c9] bg-background px-2.5 py-1.5">
            <Search className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
            <input
              ref={searchInputRef}
              type="search"
              value={filters.query}
              placeholder="搜索角色、卡池、版本或活动名…"
              onChange={(event) => onChange({ ...filters, query: event.target.value })}
              onKeyDown={(event) => {
                if (event.key === "Escape") closeSearch();
              }}
              className="h-7 w-full min-w-0 bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground"
            />
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={closeSearch}
              className="h-6 shrink-0 px-2 text-xs text-muted-foreground hover:text-foreground"
            >
              <X className="size-3" />
              {filters.query ? "清空" : "收起"}
            </Button>
          </div>
        )}

        {cleanGames.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="游戏筛选">
            <button
              type="button"
              aria-pressed={!filters.games.length}
              onClick={() => onChange({ ...filters, games: [] })}
              className={cn(
                filterChipClass,
                !filters.games.length
                  ? "border-primary bg-primary font-bold text-primary-foreground"
                  : "border-border bg-transparent text-muted-foreground hover:bg-secondary/75 hover:text-foreground",
              )}
            >
              {hiddenCount > 0 ? `已显示 (${visibleGames.length})` : "全部游戏"}
            </button>

            {visibleGames.map((game) => {
              const badge = gameBadge(game);
              const pressed = filters.games.includes(game);
              return (
                <button
                  key={game}
                  type="button"
                  aria-pressed={pressed}
                  onClick={() => onChange({ ...filters, games: toggle(filters.games, game) })}
                  className={cn(
                    filterChipClass,
                    badge.tone,
                    pressed
                      ? "border-primary bg-primary font-bold text-primary-foreground"
                      : "border-border bg-transparent text-muted-foreground hover:bg-secondary/75 hover:text-foreground",
                  )}
                >
                  <i
                    className={cn(
                      "inline-block size-[7px] shrink-0 rounded-full",
                      pressed ? "bg-white" : "bg-[var(--game-accent)]",
                    )}
                    aria-hidden="true"
                  />
                  <span>{game}</span>
                </button>
              );
            })}

            {hiddenCount > 0 && !managing && (
              <button
                type="button"
                onClick={() => setManaging(true)}
                className="inline-flex min-h-[30px] items-center rounded-md border border-[#e6cca0] bg-[var(--status-warn-bg)] px-2.5 py-1 text-xs font-semibold text-[var(--status-warn-fg)] transition hover:bg-[#faeacd]"
              >
                +{hiddenCount} 已隐藏 · 恢复
              </button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
