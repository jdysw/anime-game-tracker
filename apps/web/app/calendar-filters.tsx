"use client";

import { useState } from "react";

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
export type Timing = "" | "upcoming" | "active" | "ended";
export type Filters = {
  query: string; kinds: Kind[]; games: string[]; timing: Timing; from: string; to: string;
  hiddenGames: string[];
};
type Filterable = {
  kind: Kind; game: string; title: string; starts_on: string; ends_on: string | null;
  starts_at: string | null; ends_at: string | null;
  activity_type?: "banner" | "other" | null;
};

export const emptyFilters: Filters = {
  query: "", kinds: [], games: [], timing: "", from: "", to: "",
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
    filters.timing || filters.from || filters.to);
}

export function matchesSchedule(item: Filterable, filters: Filters, now: string) {
  const end = item.ends_on || item.starts_on;
  const matchesKind = filters.kinds.length ? filters.kinds.includes(item.kind) : item.kind !== "activity";
  if (filters.hiddenGames.includes(item.game) ||
      !matchesKind ||
      (filters.games.length && !filters.games.includes(item.game)) ||
      (filters.from && end < filters.from) || (filters.to && item.starts_on > filters.to)) return false;
  const searchable = (item.title + " " + item.game).normalize("NFKC").toLowerCase();
  const terms = filters.query.normalize("NFKC").toLowerCase().trim().split(/\s+/);
  if (!terms.every(term => searchable.includes(term))) return false;
  if (!filters.timing) return true;
  const begins = item.starts_on + "T" + (item.starts_at || "00:00");
  const finishes = end + "T" + (item.ends_at || "23:59");
  const state = now < begins ? "upcoming" : now > finishes ? "ended" : "active";
  return filters.timing === state;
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
  const [gameSearch, setGameSearch] = useState("");
  const cleanGames = games.filter(game => game && game !== "新游开服");
  const visibleGames = cleanGames.filter(game => !filters.hiddenGames.includes(game));
  const hiddenCount = cleanGames.filter(game => filters.hiddenGames.includes(game)).length;
  const normalizedSearch = gameSearch.normalize("NFKC").toLowerCase().trim();
  const managedGames = cleanGames.filter(game =>
    !normalizedSearch || game.normalize("NFKC").toLowerCase().includes(normalizedSearch)
  );

  function toggleHidden(game: string) {
    const nextHidden = toggle(filters.hiddenGames, game);
    const nextSelected = nextHidden.includes(game)
      ? filters.games.filter(item => item !== game)
      : filters.games;
    onChange({ ...filters, hiddenGames: nextHidden, games: nextSelected });
  }

  return <section className="calendar-filter-bar" aria-labelledby="filter-title">
    <div className="calendar-filter-heading">
      <h2 id="filter-title">筛选日程</h2>
      {filtersActive(filters) && <button className="filter-reset" type="button"
        onClick={() => onChange({ ...emptyFilters, hiddenGames: filters.hiddenGames })}>清除筛选</button>}
    </div>
    <div className="filter-fields">
      <label className="filter-field filter-search">
        <span>关键词</span>
        <input type="search" value={filters.query} placeholder="搜索活动、版本或游戏"
          onChange={event => onChange({ ...filters, query: event.target.value })} />
      </label>
      <fieldset className="filter-field filter-kinds">
        <legend>事件类型 <span className="filter-kind-note" id="activity-filter-note">限时活动单独查看</span></legend>
        <div className="filters">
          <button type="button" aria-pressed={!filters.kinds.length}
            aria-describedby="activity-filter-note" onClick={() => onChange({ ...filters, kinds: [] })}>全部</button>
          {(Object.keys(labels) as Kind[]).filter(kind => kind !== "activity").map(kind =>
            <button key={kind} type="button" className={"kind-" + kind}
              aria-pressed={filters.kinds.includes(kind)}
              onClick={() => onChange({ ...filters, kinds: toggleKind(filters.kinds, kind) })}>{labels[kind]}</button>)}
          <span className="filter-activity-option">
            <button type="button" className="kind-activity" aria-pressed={filters.kinds.includes("activity")}
              onClick={() => onChange({ ...filters, kinds: toggleKind(filters.kinds, "activity") })}>
              {labels.activity}
            </button>
          </span>
        </div>
      </fieldset>
      <label className="filter-field">
        <span>日程状态</span>
        <select value={filters.timing} onChange={event => onChange({ ...filters, timing: event.target.value as Timing })}>
          <option value="">全部状态</option>
          <option value="upcoming">未开始</option>
          <option value="active">进行中</option>
          <option value="ended">已结束</option>
        </select>
      </label>
    </div>
    {cleanGames.length > 0 && <fieldset className="filter-field filter-games-row">
      <div className="filter-games-head">
        <legend>游戏</legend>
        <button type="button" className={"game-manage-trigger" + (hiddenCount > 0 ? " has-hidden" : "")}
          aria-expanded={managing} onClick={() => setManaging(value => !value)}>
          {managing ? "收起管理" : hiddenCount > 0 ? `管理显示 · 已隐藏 ${hiddenCount}` : "管理显示"}
        </button>
      </div>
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
    </fieldset>}
  </section>;
}
