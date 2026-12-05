"use client";

import { useEffect, useRef, useState } from "react";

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
  query: string; kinds: Kind[]; games: string[]; from: string; to: string;
  hiddenGames: string[];
};
type Filterable = {
  kind: Kind; game: string; title: string; starts_on: string; ends_on: string | null;
  starts_at: string | null; ends_at: string | null;
  activity_type?: "banner" | "other" | null;
};

export const emptyFilters: Filters = {
  query: "", kinds: [], games: [], from: "", to: "",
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
  return Boolean(filters.query.trim() || filters.kinds.length || filters.games.length ||
    filters.from || filters.to);
}

export function matchesSchedule(item: Filterable, filters: Filters) {
  const end = item.ends_on || item.starts_on;
  const matchesKind = filters.kinds.length ? filters.kinds.includes(item.kind) : item.kind !== "activity";
  if (filters.hiddenGames.includes(item.game) ||
      !matchesKind ||
      (filters.games.length && !filters.games.includes(item.game)) ||
      (filters.from && end < filters.from) || (filters.to && item.starts_on > filters.to)) return false;
  const searchable = (item.title + " " + item.game).normalize("NFKC").toLowerCase();
  const terms = filters.query.normalize("NFKC").toLowerCase().trim().split(/\s+/);
  return terms.every(term => searchable.includes(term));
}

function toggle<T>(values: T[], target: T): T[] {
  return values.includes(target) ? values.filter(value => value !== target) : [...values, target];
}

export function toggleKind(kinds: Kind[], target: Kind): Kind[] {
  if (target === "activity") return kinds.includes(target) ? [] : [target];
  return toggle(kinds.filter(kind => kind !== "activity"), target);
}

export default function CalendarFilters({ filters, games, onChange }: {
  filters: Filters; games: string[]; onChange: (filters: Filters) => void;
}) {
  const [managing, setManaging] = useState(false);
  const [searching, setSearching] = useState(false);
  const [gameSearch, setGameSearch] = useState("");
  const searchInputRef = useRef<HTMLInputElement>(null);
  const cleanGames = games.filter(game => game && game !== "新游开服");
  const visibleGames = cleanGames.filter(game => !filters.hiddenGames.includes(game));
  const hiddenCount = cleanGames.filter(game => filters.hiddenGames.includes(game)).length;
  const normalizedSearch = gameSearch.normalize("NFKC").toLowerCase().trim();
  const managedGames = cleanGames.filter(game =>
    !normalizedSearch || game.normalize("NFKC").toLowerCase().includes(normalizedSearch)
  );
  const searchOpen = searching || Boolean(filters.query.trim());

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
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
      ? filters.games.filter(item => item !== game)
      : filters.games;
    onChange({ ...filters, hiddenGames: nextHidden, games: nextSelected });
  }

  return <section className="calendar-filter-bar" aria-label="筛选日程">
    <div className="filter-top-row">
      <div className="filters filter-kinds-group" role="group" aria-label="事件类型">
        <button type="button" aria-pressed={!filters.kinds.length}
          title="展示开服、版本更新、前瞻直播与卡池（限时活动单独查看）"
          onClick={() => onChange({ ...filters, kinds: [] })}>全部</button>
        {(Object.keys(labels) as Kind[]).filter(kind => kind !== "activity").map(kind =>
          <button key={kind} type="button" className={"kind-" + kind}
            aria-pressed={filters.kinds.includes(kind)}
            onClick={() => onChange({ ...filters, kinds: toggleKind(filters.kinds, kind) })}>{labels[kind]}</button>)}
        <span className="filter-activity-option">
          <button type="button" className="kind-activity" aria-pressed={filters.kinds.includes("activity")}
            title="单独查看非卡池限时活动"
            onClick={() => onChange({ ...filters, kinds: toggleKind(filters.kinds, "activity") })}>
            {labels.activity}
          </button>
        </span>
      </div>

      <div className="filter-tools">
        <button type="button" className={"filter-tool-btn" + (searchOpen ? " is-active" : "")}
          aria-expanded={searchOpen} title="搜索角色、卡池或活动（快捷键 /）" onClick={openSearch}>
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <circle cx="11" cy="11" r="7" />
            <path d="M20 20l-3.5-3.5" />
          </svg>
          <span>搜索</span>
        </button>
        {cleanGames.length > 0 && <button type="button"
          className={"filter-tool-btn" + (hiddenCount > 0 ? " has-hidden" : "") + (managing ? " is-active" : "")}
          aria-expanded={managing} onClick={() => setManaging(value => !value)}>
          {managing ? "完成管理" : hiddenCount > 0 ? `已隐藏 ${hiddenCount}` : "管理游戏"}
        </button>}
        {filtersActive(filters) && <button type="button" className="filter-reset"
          onClick={() => { setSearching(false); onChange({ ...emptyFilters, hiddenGames: filters.hiddenGames }); }}>
          清除
        </button>}
      </div>
    </div>

    {searchOpen && <div className="filter-search-drawer">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <circle cx="11" cy="11" r="7" />
        <path d="M20 20l-3.5-3.5" />
      </svg>
      <input
        ref={searchInputRef}
        type="search"
        value={filters.query}
        placeholder="搜索角色、卡池、版本或活动名…"
        onChange={event => onChange({ ...filters, query: event.target.value })}
        onKeyDown={event => { if (event.key === "Escape") closeSearch(); }}
      />
      <button type="button" className="filter-search-close" onClick={closeSearch}>
        {filters.query ? "清空" : "收起"}
      </button>
    </div>}

    {cleanGames.length > 0 && <div className="filter-games-row" role="group" aria-label="游戏筛选">
      <div className="filters">
        <button type="button" aria-pressed={!filters.games.length}
          onClick={() => onChange({ ...filters, games: [] })}>
          {hiddenCount > 0 ? `已显示 (${visibleGames.length})` : "全部游戏"}
        </button>
        {visibleGames.map(game => {
          const badge = gameBadge(game);
          return <button key={game} type="button" className={"game-filter-chip " + badge.tone}
            aria-pressed={filters.games.includes(game)}
            onClick={() => onChange({ ...filters, games: toggle(filters.games, game) })}>
            <i className="game-dot" aria-hidden="true" />{game}
          </button>;
        })}
        {hiddenCount > 0 && !managing && <button type="button" className="game-hidden-pill"
          onClick={() => setManaging(true)}>+{hiddenCount} 已隐藏 · 恢复</button>}
      </div>
      {managing && <div className="game-manager" role="region" aria-label="管理游戏显示">
        <div className="game-manager-bar">
          <input type="search" value={gameSearch} placeholder="搜索要隐藏或恢复的游戏…"
            onChange={event => setGameSearch(event.target.value)} />
          <div className="game-manager-actions">
            {hiddenCount > 0 && <button type="button"
              onClick={() => onChange({ ...filters, hiddenGames: [] })}>全部显示</button>}
            <button type="button" onClick={() => setManaging(false)}>完成</button>
          </div>
        </div>
        <p className="game-manager-tip">取消勾选即可在日历中隐藏该游戏（自动记住偏好）；随时可在此重新勾选恢复。</p>
        <div className="game-manager-grid">
          {managedGames.map(game => {
            const hidden = filters.hiddenGames.includes(game);
            const badge = gameBadge(game);
            return <label key={game} className={"game-toggle-item " + badge.tone + (hidden ? " is-hidden" : "")}>
              <input type="checkbox" checked={!hidden} onChange={() => toggleHidden(game)} />
              <i className="game-dot" aria-hidden="true" />
              <span>{game}</span>
              {hidden && <small>已隐藏</small>}
            </label>;
          })}
          {managedGames.length === 0 && <p className="game-manager-empty">没有匹配的游戏。</p>}
        </div>
      </div>}
    </div>}
  </section>;
}
