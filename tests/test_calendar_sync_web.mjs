import assert from "node:assert/strict";
import test from "node:test";
import {
  POLL_INTERVAL_MS,
  calendarDay,
  timeUntilCalendarDayChanges,
  VISIBILITY_THROTTLE_MS,
  createCalendarSyncController,
  reconcileTimelinePreviews,
} from "../apps/web/app/calendar-sync.ts";

test("calendar day advances at Shanghai midnight regardless of browser time zone", () => {
  assert.equal(calendarDay(new Date("2026-12-31T15:59:59Z")), "2026-12-31");
  assert.equal(calendarDay(new Date("2026-12-31T16:00:00Z")), "2027-01-01");
  assert.equal(timeUntilCalendarDayChanges(new Date("2026-12-31T15:59:59Z")), 1000);
});

function makeSchedule(overrides = {}) {
  return {
    id: 1,
    title: "新版本「极夜初晓」活动",
    kind: "activity",
    starts_on: "2026-12-10",
    ends_on: "2026-12-20",
    starts_at: "10:00",
    ends_at: "23:59",
    game: "原神",
    source: "原神官网",
    evidence: {
      title: "官方公告",
      url: "https://example.test/notice/1",
      observed_at: "2026-12-07T10:00:00+08:00",
      excerpt: null,
    },
    active: true,
    ...overrides,
  };
}

function makePreview(overrides = {}) {
  return {
    id: "genshin-73-anastasia",
    game: "原神",
    version: "7.3",
    phase: "上半",
    pool: "role",
    kind: "banner",
    title: "安娜丝塔夏 · 极夜初晓时",
    status: "official_preview",
    estimate: null,
    estimated_on: null,
    announced_on: "2026-12-16",
    source: "原神官方前瞻",
    url: "https://example.test/preview/1",
    event_id: null,
    starts_on: null,
    starts_at: null,
    ...overrides,
  };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

test("poll and visibility syncs refresh agenda, list, and month events even when schedule-previews are unchanged", async () => {
  assert.equal(POLL_INTERVAL_MS, 300_000);
  assert.equal(VISIBILITY_THROTTLE_MS, 30_000);

  let clock = 1_000_000;
  const staticPreviews = [makePreview()];
  let serverEvents = [
    makeSchedule({ id: 10, title: "常规限时活动 A", starts_on: "2026-12-07", ends_on: "2026-12-12" }),
  ];

  const calls = [];
  const controller = createCalendarSyncController({
    now: () => clock,
    fetchPreviews: async () => {
      calls.push("previews");
      return staticPreviews;
    },
    fetchSchedules: async (start, end) => {
      calls.push(`events:${start}->${end ?? "open"}`);
      return serverEvents;
    },
    fetchGames: async () => {
      calls.push("games");
      return ["原神"];
    },
  });

  const initial = await controller.sync({
    reason: "initial",
    initialDate: "2026-12-07",
    scope: { view: "list", listFrom: "2026-12-07", listEnd: null },
  });
  assert.deepEqual(calls, [
    "previews",
    "events:2026-12-07->2026-12-15",
    "events:2026-12-07->open",
    "games",
  ]);
  assert.equal(initial?.agenda?.ok, true);
  assert.equal(initial?.list?.ok, true);
  assert.equal(initial?.list?.ok && initial.list.data[0].ends_on, "2026-12-12");

  // Simulate ordinary activity added, end time extended, and old event removed while previews stay identical
  serverEvents = [
    makeSchedule({ id: 10, title: "常规限时活动 A", starts_on: "2026-12-07", ends_on: "2026-12-18" }),
    makeSchedule({ id: 11, title: "新发布普通活动 B", starts_on: "2026-12-08", ends_on: "2026-12-15" }),
  ];

  const poll = await controller.sync({
    reason: "poll",
    initialDate: "2026-12-07",
    scope: { view: "list", listFrom: "2026-12-07", listEnd: null },
  });
  assert.ok(poll?.previews?.ok);
  assert.ok(poll?.agenda?.ok && poll.agenda.data.length === 2);
  assert.ok(poll?.list?.ok && poll.list.data.map((e) => e.id).join(",") === "10,11");
  assert.equal(poll?.list?.ok && poll.list.data[0].ends_on, "2026-12-18");

  // Remove activity 10, switch to month view, trigger visibility sync after cooldown
  serverEvents = [makeSchedule({ id: 11, title: "新发布普通活动 B", starts_on: "2026-12-08", ends_on: "2026-12-15" })];
  clock += VISIBILITY_THROTTLE_MS;
  const visible = await controller.sync({
    reason: "visibility",
    initialDate: "2026-12-07",
    scope: { view: "month", visibleRange: { start: "2026-12-01", end: "2027-01-01" } },
  });
  assert.ok(visible?.calendar?.ok);
  assert.deepEqual(
    visible.calendar.data.map((e) => e.id),
    [11],
  );
  assert.ok(visible?.agenda?.ok);
  assert.deepEqual(
    visible.agenda.data.map((e) => e.id),
    [11],
  );
});

test("reconcileTimelinePreviews prevents disappearance on partial /events failure and avoids duplicates on handoff", () => {
  const unconfirmed = makePreview({ id: "p-anna", status: "official_preview", event_id: null, announced_on: "2026-12-16" });
  const confirmed = makePreview({
    id: "p-anna",
    status: "confirmed",
    event_id: 101,
    announced_on: null,
    starts_on: "2026-12-16",
    starts_at: "10:00",
  });
  const unconfirmedOther = makePreview({ id: "p-other", status: "forecast", event_id: null, estimated_on: "2026-12-20" });

  // 1) Normal handoff: previews confirmed AND formal list has event 101 -> confirmed preview is omitted (no duplicate)
  const handoff = reconcileTimelinePreviews(
    [confirmed, unconfirmedOther],
    [makeSchedule({ id: 101, kind: "banner", starts_on: "2026-12-16" })],
    [unconfirmed, unconfirmedOther],
    true,
  );
  assert.deepEqual(
    handoff.map((p) => p.id),
    ["p-other"],
  );

  // 2) Partial failure: previews updated to confirmed BEFORE list failed (listRows still lacks 101)
  const retainedFromPrior = reconcileTimelinePreviews(
    [confirmed, unconfirmedOther],
    [makeSchedule({ id: 999 })],
    [unconfirmed, unconfirmedOther],
    false,
  );
  assert.equal(retainedFromPrior.length, 2);
  assert.equal(retainedFromPrior[0].id, "p-anna");
  assert.equal(retainedFromPrior[0].status, "official_preview");

  // 3) Fallback when no prior unconfirmed preview exists during failed formal sync
  const retainedFallback = reconcileTimelinePreviews([confirmed], null, [], false);
  assert.equal(retainedFallback.length, 1);
  assert.equal(retainedFallback[0].announced_on, "2026-12-16");

  // 4) Healthy formal sync without event 101 (e.g. ended or filtered outside 30d window): confirmed preview hides cleanly
  const outOfRange = reconcileTimelinePreviews([confirmed], [makeSchedule({ id: 999 })], [unconfirmed], true);
  assert.equal(outOfRange.length, 0);
});

test("channel failure returns ok:false independently without corrupting healthy sibling channels", async () => {
  const controller = createCalendarSyncController({
    fetchPreviews: async () => {
      throw new Error("previews 503");
    },
    fetchSchedules: async (start, end) => {
      if (end === null) throw new Error("events list timeout");
      return [makeSchedule({ id: 55 })];
    },
  });

  const result = await controller.sync({
    reason: "poll",
    initialDate: "2026-12-07",
    scope: { view: "list", listFrom: "2026-12-07", listEnd: null },
  });

  assert.equal(result?.previews?.ok, false);
  assert.equal(result?.list?.ok, false);
  assert.equal(result?.agenda?.ok, true);
  if (result?.agenda?.ok) {
    assert.deepEqual(
      result.agenda.data.map((item) => item.id),
      [55],
    );
  }
});

test("out-of-order concurrent responses are discarded and unrelated channels remain undisturbed", async () => {
  const slowList = deferred();
  const fastList = deferred();
  const slowAgenda = deferred();
  let listCount = 0;

  // Mock deliberately ignores AbortSignal to verify sequence-number protection against stale promises
  const controller = createCalendarSyncController({
    fetchPreviews: async () => [makePreview()],
    fetchSchedules: (_start, end) => {
      if (end === "2026-12-15") {
        return slowAgenda.promise;
      }
      listCount += 1;
      return listCount === 1 ? slowList.promise : fastList.promise;
    },
  });

  const pollPromise = controller.sync({
    reason: "poll",
    initialDate: "2026-12-07",
    scope: { view: "list", listFrom: "2026-12-07", listEnd: null },
  });

  // Scope change triggers a newer list request without disturbing agenda or previews
  const scopePromise = controller.sync({
    reason: "scope",
    initialDate: "2026-12-07",
    scope: { view: "list", listFrom: "2026-12-07", listEnd: "2027-01-07" },
  });

  // Newer list resolves first
  fastList.resolve([makeSchedule({ id: 200, title: "最新 30 天列表" })]);
  const scopeResult = await scopePromise;
  assert.equal(scopeResult?.list?.ok, true);
  if (scopeResult?.list?.ok) {
    assert.equal(scopeResult.list.data[0].id, 200);
  }
  assert.equal(scopeResult?.agenda, undefined);
  assert.equal(scopeResult?.previews, undefined);

  // Older slow list resolves AFTER fast list; agenda also resolves normally
  slowList.resolve([makeSchedule({ id: 100, title: "过期慢响应" })]);
  slowAgenda.resolve([makeSchedule({ id: 300, title: "完整近期日程" })]);
  const pollResult = await pollPromise;

  // Stale list response MUST be dropped, while undisturbed previews & agenda succeed!
  assert.equal(pollResult?.list, undefined);
  assert.equal(pollResult?.previews?.ok, true);
  assert.equal(pollResult?.agenda?.ok, true);
  if (pollResult?.agenda?.ok) {
    assert.equal(pollResult.agenda.data[0].id, 300);
  }
});

test("visibility throttling, overlap guard, and targeted scope sync prevent wasted requests", async () => {
  let clock = 5_000_000;
  let calls = 0;
  const inflight = deferred();
  let holdBackground = false;

  const controller = createCalendarSyncController({
    now: () => clock,
    fetchPreviews: async () => {
      calls += 1;
      if (holdBackground) return inflight.promise;
      return [];
    },
    fetchSchedules: async () => {
      calls += 1;
      return [];
    },
  });

  // Initial sync sets cooldown timestamp
  await controller.sync({
    reason: "initial",
    initialDate: "2026-12-07",
    scope: { view: "month", visibleRange: null }, // null visibleRange should NOT fetch calendar
  });
  assert.equal(calls, 2); // previews + agenda only

  // Rapid visibility within 30s -> throttled (no requests)
  clock += 10_000;
  const skippedVis = await controller.sync({
    reason: "visibility",
    initialDate: "2026-12-07",
    scope: { view: "month", visibleRange: { start: "2026-12-01", end: "2027-01-01" } },
  });
  assert.equal(skippedVis, null);
  assert.equal(calls, 2);

  // Scope change only fetches the active month channel (never throttled)
  const scopeSync = await controller.sync({
    reason: "scope",
    initialDate: "2026-12-07",
    scope: { view: "month", visibleRange: { start: "2026-12-01", end: "2027-01-01" } },
  });
  assert.equal(scopeSync?.calendar?.ok, true);
  assert.equal(scopeSync?.agenda, undefined);
  assert.equal(scopeSync?.previews, undefined);
  assert.equal(calls, 3);

  // Visibility after 30s starts a background sync; overlapping poll while in-flight is skipped
  clock += VISIBILITY_THROTTLE_MS;
  holdBackground = true;
  const slowVis = controller.sync({
    reason: "visibility",
    initialDate: "2026-12-07",
    scope: { view: "month", visibleRange: { start: "2026-12-01", end: "2027-01-01" } },
  });
  const overlappingPoll = await controller.sync({
    reason: "poll",
    initialDate: "2026-12-07",
    scope: { view: "month", visibleRange: { start: "2026-12-01", end: "2027-01-01" } },
  });
  assert.equal(overlappingPoll, null);
  inflight.resolve([]);
  await slowVis;
});

test("detail refresh distinguishes scope changes, network failures and withdrawal", async () => {
  const schedule = makeSchedule({ id: 42, starts_on: "2027-01-15" });
  const detail = { status: "available", schedule, relations: { activities: [] }, changes: [] };
  let response = detail;
  const controller = createCalendarSyncController({
    fetchSchedules: async () => [],
    fetchPreviews: async () => [],
    fetchDetail: async (id) => {
      assert.equal(id, 42);
      if (response instanceof Error) throw response;
      return response;
    },
  });
  const scope = { view: "list", listFrom: "2026-12-01", listEnd: "2026-12-31" };
  assert.deepEqual(await controller.sync({ reason: "scope", initialDate: scope.listFrom, scope }), {
    list: { ok: true, data: [] },
  });
  assert.deepEqual(await controller.refreshDetail(42), { ok: true, data: detail });
  response = new Error("offline");
  assert.deepEqual(await controller.refreshDetail(42), { ok: false });
  response = { status: "unavailable" };
  assert.deepEqual(await controller.refreshDetail(42), { ok: true, data: response });
  controller.dispose();
});

test("a superseded or closed detail request cannot apply even if its fetch completes", async () => {
  const pending = [];
  const controller = createCalendarSyncController({
    fetchSchedules: async () => [],
    fetchPreviews: async () => [],
    fetchDetail: (id, signal) => {
      const request = deferred();
      pending.push({ id, signal, ...request });
      return request.promise;
    },
  });
  const first = controller.refreshDetail(1);
  const second = controller.refreshDetail(2);
  assert.equal(pending[0].signal.aborted, true);
  pending[0].resolve({ status: "unavailable" });
  assert.equal(await first, null);
  controller.cancelDetail();
  assert.equal(pending[1].signal.aborted, true);
  pending[1].resolve({ status: "available" });
  assert.equal(await second, null);
  controller.dispose();
});
