"use client";

export const labels = { launch: "开服", version: "版本更新", activity: "限时活动" };
export type Kind = keyof typeof labels;
export type Timing = "" | "upcoming" | "active" | "ended";
export type Filters = {
  query: string; kinds: Kind[]; games: string[]; timing: Timing; from: string; to: string;
  hideOtherActivities: boolean;
};
type Filterable = {
  kind: Kind; game: string; title: string; starts_on: string; ends_on: string | null;
  starts_at: string | null; ends_at: string | null;
  activity_type?: "banner" | "other" | null;
};

export const emptyFilters: Filters = {
  query: "", kinds: [], games: [], timing: "", from: "", to: "", hideOtherActivities: true,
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
  "白银之城": { short: "白银之城", tone: "game-silverpalace" },
  "新游开服": { short: "新游", tone: "game-launch" },
};

export function gameBadge(game: string) {
  return GAME_META[game] ?? { short: game.slice(0, 4), tone: "game-other" };
}

export function filtersActive(filters: Filters) {
  return Boolean(filters.query.trim() || filters.kinds.length || filters.games.length ||
    filters.timing || filters.from || filters.to || !filters.hideOtherActivities);
}

export function matchesSchedule(item: Filterable, filters: Filters, now: string) {
  const end = item.ends_on || item.starts_on;
  if ((filters.hideOtherActivities && item.kind === "activity" && item.activity_type === "other") ||
      (filters.kinds.length && !filters.kinds.includes(item.kind)) ||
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

export default function CalendarFilters({ filters, games, onChange }: {
  filters: Filters; games: string[]; onChange: (filters: Filters) => void;
}) {
  const rangeActive = Boolean(filters.from || filters.to);
  return <section className="calendar-filter-bar" aria-labelledby="filter-title">
    <div className="calendar-filter-heading">
      <h2 id="filter-title">筛选日程</h2>
      {filtersActive(filters) && <button className="filter-reset" type="button" onClick={() => onChange(emptyFilters)}>清除筛选</button>}
    </div>
    <div className="filter-fields">
      <label className="filter-field filter-search">
        <span>关键词</span>
        <input type="search" value={filters.query} placeholder="搜索活动、版本或游戏"
          onChange={event => onChange({ ...filters, query: event.target.value })} />
      </label>
      <fieldset className="filter-field filter-kinds">
        <legend>事件类型</legend>
        <div className="filters">
          <button type="button" aria-pressed={!filters.kinds.length}
            onClick={() => onChange({ ...filters, kinds: [] })}>全部</button>
          {(Object.keys(labels) as Kind[]).map(kind => <button key={kind} type="button" className={"kind-" + kind}
            aria-pressed={filters.kinds.includes(kind)}
            onClick={() => onChange({ ...filters, kinds: toggle(filters.kinds, kind) })}>{labels[kind]}</button>)}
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
    <label className="filter-activity-visibility">
      <input type="checkbox" checked={filters.hideOtherActivities}
        onChange={event => onChange({ ...filters, hideOtherActivities: event.target.checked })} />
      隐藏非卡池、版本更新活动
    </label>
    {games.length > 0 && <fieldset className="filter-field filter-games-row">
      <legend>游戏</legend>
      <div className="filters">
        <button type="button" aria-pressed={!filters.games.length}
          onClick={() => onChange({ ...filters, games: [] })}>全部游戏</button>
        {games.map(game => {
          const badge = gameBadge(game);
          return <button key={game} type="button" className={"game-filter-chip " + badge.tone}
            aria-pressed={filters.games.includes(game)}
            onClick={() => onChange({ ...filters, games: toggle(filters.games, game) })}>
            <i className="game-dot" aria-hidden="true" />{game}
          </button>;
        })}
      </div>
    </fieldset>}
    <details className="filter-more" open={rangeActive || undefined}>
      <summary>日期范围{rangeActive && <span>（已选）</span>}</summary>
      <div className="filter-extra-fields">
        <fieldset className="filter-field filter-range">
          <legend className="sr-only">日期范围</legend>
          <div>
            <label>从 <input type="date" aria-label="筛选开始日期" value={filters.from}
              onChange={event => {
                const from = event.target.value;
                onChange({ ...filters, from, to: filters.to && from > filters.to ? "" : filters.to });
              }} /></label>
            <label>至 <input type="date" aria-label="筛选结束日期" value={filters.to} min={filters.from || undefined}
              onChange={event => onChange({ ...filters, to: event.target.value })} /></label>
          </div>
        </fieldset>
      </div>
    </details>
  </section>;
}
