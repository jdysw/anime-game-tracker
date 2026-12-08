import type { Relations, Schedule, ScheduleChange, SchedulePreview } from "./calendar-types";

export const POLL_INTERVAL_MS = 300_000;
export const VISIBILITY_THROTTLE_MS = 30_000;
export const LIST_RANGE_DAYS = 100;

const shanghaiDay = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" });

export function calendarDay(now = new Date()): string {
  return shanghaiDay.format(now);
}

export function timeUntilCalendarDayChanges(now = new Date()): number {
  const midnight = Date.parse(calendarDay(now) + "T00:00:00+08:00");
  return midnight + 86_400_000 - now.getTime();
}

export type CalendarViewScope =
  | { view: "list"; listFrom: string; listEnd: string | null }
  | { view: "month"; visibleRange: { start: string; end: string } | null };

export type SyncReason = "initial" | "poll" | "visibility" | "manual" | "scope";

export type SyncChannel = "previews" | "agenda" | "list" | "calendar" | "games";

export type ChannelResult<T> = { ok: true; data: T } | { ok: false };

export type SyncBatchResult = {
  previews?: ChannelResult<SchedulePreview[]>;
  agenda?: ChannelResult<Schedule[]>;
  list?: ChannelResult<Schedule[]>;
  calendar?: ChannelResult<Schedule[]>;
  games?: ChannelResult<string[]>;
};

export type CalendarSyncDeps = {
  fetchPreviews: (signal: AbortSignal) => Promise<SchedulePreview[]>;
  fetchSchedules: (start: string, end: string | null, signal: AbortSignal) => Promise<Schedule[]>;
  fetchDetail?: (id: number, signal: AbortSignal) => Promise<ScheduleDetail>;
  fetchGames?: (signal: AbortSignal) => Promise<string[]>;
  now?: () => number;
  visibilityThrottleMs?: number;
};

type RequestChannel = SyncChannel | "detail";

type ChannelState = {
  seq: number;
  controller: AbortController | null;
};

function addDaysIso(day: string, days: number): string {
  const value = new Date(day + "T00:00:00Z");
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

export function reconcileTimelinePreviews(
  previews: readonly SchedulePreview[],
  formalSchedules: readonly Schedule[] | null,
  previousPreviews: readonly SchedulePreview[] = [],
  formalSyncSucceeded = true,
): SchedulePreview[] {
  const formalIds = new Set((formalSchedules ?? []).map((item) => item.id));
  const prevById = new Map(previousPreviews.map((item) => [item.id, item]));
  const result: SchedulePreview[] = [];

  for (const preview of previews) {
    if (preview.status !== "confirmed") {
      if (preview.event_id !== null && formalIds.has(preview.event_id)) {
        continue;
      }
      result.push(preview);
      continue;
    }

    if (preview.event_id !== null && formalIds.has(preview.event_id)) {
      continue;
    }

    if (!formalSyncSucceeded) {
      const prior = prevById.get(preview.id);
      if (prior && prior.status !== "confirmed") {
        result.push(prior);
      } else if (preview.starts_on) {
        result.push({
          ...preview,
          announced_on: preview.announced_on ?? preview.starts_on,
        });
      }
    }
  }

  return result;
}

export type ScheduleDetail =
  | { status: "unavailable" }
  | { status: "available"; schedule: Schedule; relations: Relations; changes: ScheduleChange[] };

export function createCalendarSyncController(deps: CalendarSyncDeps) {
  const now = deps.now ?? (() => Date.now());
  const visibilityThrottleMs = deps.visibilityThrottleMs ?? VISIBILITY_THROTTLE_MS;

  const channels: Record<RequestChannel, ChannelState> = {
    previews: { seq: 0, controller: null },
    agenda: { seq: 0, controller: null },
    list: { seq: 0, controller: null },
    calendar: { seq: 0, controller: null },
    games: { seq: 0, controller: null },
    detail: { seq: 0, controller: null },
  };

  let backgroundInFlight = false;
  let lastBackgroundSyncAt = 0;
  let disposed = false;

  function startChannel<T>(
    channel: RequestChannel,
    run: (signal: AbortSignal) => Promise<T>,
  ): Promise<{ channel: RequestChannel; seq: number; controller: AbortController; result: ChannelResult<T> }> {
    const state = channels[channel];
    state.controller?.abort();
    const controller = new AbortController();
    state.controller = controller;
    const seq = ++state.seq;

    return run(controller.signal)
      .then((data) => ({
        channel,
        seq,
        controller,
        result: { ok: true, data } as ChannelResult<T>,
      }))
      .catch(() => ({
        channel,
        seq,
        controller,
        result: { ok: false } as ChannelResult<T>,
      }));
  }

  async function sync(params: {
    reason: SyncReason;
    initialDate: string;
    scope: CalendarViewScope;
    targets?: Partial<Record<SyncChannel, boolean>>;
  }): Promise<SyncBatchResult | null> {
    if (disposed) return null;

    const isBackground =
      params.reason === "initial" || params.reason === "poll" || params.reason === "visibility";

    if (params.reason === "visibility") {
      if (
        backgroundInFlight ||
        (lastBackgroundSyncAt > 0 && now() - lastBackgroundSyncAt < visibilityThrottleMs)
      ) {
        return null;
      }
    }

    if (params.reason === "poll" && backgroundInFlight) {
      return null;
    }

    const { scope, targets, reason } = params;
    const shouldFetch = (channel: SyncChannel): boolean => {
      if (targets !== undefined) {
        if (!targets[channel]) return false;
        if (channel === "calendar") return scope.view === "month" && scope.visibleRange !== null;
        if (channel === "games") return Boolean(deps.fetchGames);
        return true;
      }
      if (reason === "initial") {
        if (channel === "previews" || channel === "agenda") return true;
        if (channel === "games") return Boolean(deps.fetchGames);
        if (channel === "list") return scope.view === "list";
        if (channel === "calendar") return scope.view === "month" && scope.visibleRange !== null;
      }
      if (reason === "poll" || reason === "visibility") {
        if (channel === "previews" || channel === "agenda") return true;
        if (channel === "list") return scope.view === "list";
        if (channel === "calendar") return scope.view === "month" && scope.visibleRange !== null;
        return false;
      }
      if (reason === "scope") {
        if (channel === "list") return scope.view === "list";
        if (channel === "calendar") return scope.view === "month" && scope.visibleRange !== null;
        return false;
      }
      return false;
    };

    const tasks: Promise<{
      channel: RequestChannel;
      seq: number;
      controller: AbortController;
      result: ChannelResult<unknown>;
    }>[] = [];

    if (shouldFetch("previews")) {
      tasks.push(startChannel("previews", (signal) => deps.fetchPreviews(signal)));
    }
    if (shouldFetch("agenda")) {
      const agendaEnd = addDaysIso(params.initialDate, 8);
      tasks.push(
        startChannel("agenda", (signal) => deps.fetchSchedules(params.initialDate, agendaEnd, signal)),
      );
    }
    if (shouldFetch("list") && scope.view === "list") {
      const { listFrom, listEnd } = scope;
      tasks.push(startChannel("list", (signal) => deps.fetchSchedules(listFrom, listEnd, signal)));
    }
    if (shouldFetch("calendar") && scope.view === "month" && scope.visibleRange) {
      const { start, end } = scope.visibleRange;
      tasks.push(startChannel("calendar", (signal) => deps.fetchSchedules(start, end, signal)));
    }
    if (shouldFetch("games") && deps.fetchGames) {
      const fetchGames = deps.fetchGames;
      tasks.push(startChannel("games", (signal) => fetchGames(signal)));
    }

    if (tasks.length === 0) {
      return {};
    }

    if (isBackground) {
      backgroundInFlight = true;
      lastBackgroundSyncAt = now();
    }

    try {
      const settled = await Promise.all(tasks);
      if (disposed) return null;

      const batch: SyncBatchResult = {};
      for (const entry of settled) {
        if (entry.controller.signal.aborted || channels[entry.channel].seq !== entry.seq) {
          continue;
        }
        if (entry.channel === "previews") {
          batch.previews = entry.result as ChannelResult<SchedulePreview[]>;
        } else if (entry.channel === "agenda") {
          batch.agenda = entry.result as ChannelResult<Schedule[]>;
        } else if (entry.channel === "list") {
          batch.list = entry.result as ChannelResult<Schedule[]>;
        } else if (entry.channel === "calendar") {
          batch.calendar = entry.result as ChannelResult<Schedule[]>;
        } else if (entry.channel === "games") {
          batch.games = entry.result as ChannelResult<string[]>;
        }
      }
      return batch;
    } finally {
      if (isBackground) {
        backgroundInFlight = false;
      }
    }
  }

  function cancelDetail() {
    const state = channels.detail;
    state.seq += 1;
    state.controller?.abort();
    state.controller = null;
  }

  async function refreshDetail(id: number): Promise<ChannelResult<ScheduleDetail> | null> {
    const fetchDetail = deps.fetchDetail;
    if (disposed || !fetchDetail) return null;
    const entry = await startChannel("detail", (signal) => fetchDetail(id, signal));
    if (disposed || entry.controller.signal.aborted || entry.seq !== channels.detail.seq) return null;
    return entry.result;
  }

  function dispose() {
    disposed = true;
    for (const channel of Object.keys(channels) as RequestChannel[]) {
      channels[channel].seq += 1;
      channels[channel].controller?.abort();
      channels[channel].controller = null;
    }
  }

  return {
    sync,
    refreshDetail,
    cancelDetail,
    dispose,
  };
}
