import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createEngine } from "./vendor/gacha_calendar_core/core.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PKG_PATH = path.join(__dirname, "vendor", "gacha_calendar_core", "package.json");
const R1999_NOTICE_URL =
  "https://notice.sl916.com/noticecp/client/query?gameId=50001&channelId=100&subChannelId=1009&serverType=4";
const DEFAULT_UA =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36";

function parseArgs(argv) {
  const cmd = argv[0] || "list";
  const opts = { games: null, cachePath: null, timeoutMs: 15000 };
  for (let i = 1; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--games" && argv[i + 1]) {
      opts.games = argv[++i].split(",").map((s) => s.trim()).filter(Boolean);
    } else if (arg === "--cache" && argv[i + 1]) {
      opts.cachePath = argv[++i];
    } else if (arg === "--timeout-ms" && argv[i + 1]) {
      opts.timeoutMs = Math.max(3000, Number(argv[++i]) || 15000);
    }
  }
  return { cmd, opts };
}

function makeStorage(cachePath, selectedGames, allIds) {
  let state = {};
  if (cachePath && fs.existsSync(cachePath)) {
    try {
      state = JSON.parse(fs.readFileSync(cachePath, "utf8")) || {};
    } catch {
      state = {};
    }
  }
  if (selectedGames && selectedGames.length > 0) {
    const wanted = new Set(selectedGames);
    state.shown = [...wanted];
    state.hidden = allIds.filter((id) => !wanted.has(id));
  }
  return {
    async get(key) {
      return state[key];
    },
    async set(key, value) {
      state[key] = value;
      if (cachePath) {
        fs.mkdirSync(path.dirname(cachePath), { recursive: true });
        const temp = cachePath + "." + process.pid + ".tmp";
        try {
          fs.writeFileSync(temp, JSON.stringify(state), "utf8");
          fs.renameSync(temp, cachePath);
        } finally {
          fs.rmSync(temp, { force: true });
        }
      }
    },
  };
}

function makeTransport(timeoutMs, onText) {
  let r1999Request;
  async function fetchWithTimeout(url, init = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await fetch(url, { ...init, signal: controller.signal, redirect: "follow" });
    } finally {
      clearTimeout(timer);
    }
  }
  async function fetchViaProxy(url, opts) {
    const headers = { "User-Agent": DEFAULT_UA, ...(opts.headers || {}) };
    if (opts.referer && !headers.Referer && !headers.referer) {
      headers.Referer = opts.referer;
    }
    const method = opts.method || (opts.body ? "POST" : "GET");
    const resp = await fetchWithTimeout(url, { method, headers, body: opts.body });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    return resp.text();
  }
  return {
    async fetchRaw(url, opts = {}) {
      const headers = { "User-Agent": DEFAULT_UA, ...(opts.headers || {}) };
      return fetchWithTimeout(url, { ...opts, headers });
    },
    async fetchViaProxy(url, opts = {}) {
      if (!onText || url !== R1999_NOTICE_URL || opts.body || (opts.method && opts.method !== "GET")) {
        return fetchViaProxy(url, opts);
      }
      // Banner, activity and forward schedule all need the same snapshot.
      r1999Request ??= fetchViaProxy(url, opts).then(text => {
        if (!onText(text)) r1999Request = undefined;
        return text;
      }, error => {
        r1999Request = undefined;
        throw error;
      });
      return r1999Request;
    },
  };
}

function summarizeHealth(gamesMap) {
  const summary = { ok: 0, nomatch: 0, down: 0, stale: 0, details: {} };
  for (const [id, info] of Object.entries(gamesMap || {})) {
    const gFail = info.gachaFail || null;
    const eFail = info.eventFail || null;
    const stale = Boolean(info.gachaStale || info.eventStale);
    if (stale) summary.stale += 1;
    let status = "ok";
    if (gFail?.kind === "down" || eFail?.kind === "down") {
      status = "down";
      summary.down += 1;
    } else if (gFail?.kind === "nomatch" && eFail?.kind === "nomatch") {
      status = "nomatch";
      summary.nomatch += 1;
    } else {
      summary.ok += 1;
    }
    summary.details[id] = {
      name: info.name,
      status,
      gachaFail: gFail,
      eventFail: eFail,
      gachaStale: Boolean(info.gachaStale),
      eventStale: Boolean(info.eventStale),
      okAt: info.okAt || null,
    };
  }
  return summary;
}

async function main() {
  const { cmd, opts } = parseArgs(process.argv.slice(2));
  const pkg = JSON.parse(fs.readFileSync(PKG_PATH, "utf8"));
  let r1999Notice;
  const transport = makeTransport(opts.timeoutMs, cmd === "refresh" ? text => {
    try {
      const payload = JSON.parse(text);
      if (payload?.code === 200 && Array.isArray(payload.data)) {
        r1999Notice = payload;
        return true;
      }
    } catch {
      // The engine owns error handling and its cached current-card fallback.
    }
    return false;
  } : null);

  // First pass to discover all game IDs cleanly without writing cache
  const probeEngine = createEngine({
    transport,
    storage: makeStorage(null, null, []),
    now: () => Date.now(),
  });
  const catalog = await probeEngine.listGames();
  const allIds = catalog.map((g) => g.id);

  if (cmd === "list") {
    process.stdout.write(JSON.stringify({ version: pkg.version, count: catalog.length, games: catalog }));
    return;
  }

  const storage = makeStorage(opts.cachePath, opts.games, allIds);
  const engine = createEngine({ transport, storage, now: () => Date.now() });

  if (cmd === "self-check") {
    const report = await engine.selfCheck();
    process.stdout.write(JSON.stringify({ version: pkg.version, checkedAt: Date.now(), report }));
    return;
  }

  if (cmd === "refresh") {
    const result = await engine.refresh();
    const filteredGames = opts.games
      ? Object.fromEntries(Object.entries(result.games || {}).filter(([id]) => opts.games.includes(id)))
      : result.games || {};
    process.stdout.write(
      JSON.stringify({
        version: pkg.version,
        schemaVersion: result.schemaVersion,
        refreshedAt: result.refreshedAt,
        games: filteredGames,
        r1999Notice,
        health: summarizeHealth(filteredGames),
      })
    );
    return;
  }

  throw new Error(`Unknown command: ${cmd}`);
}

main().catch((err) => {
  process.stderr.write(String(err?.stack || err) + "\n");
  process.exit(1);
});
