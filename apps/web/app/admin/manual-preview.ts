export type ManualPreviewItem = {
  id: number;
  game: string;
  version: string;
  kind: "version" | "banner";
  phase: string;
  pool: string;
  title: string;
  aliases: string[];
  day: string;
  official: boolean;
  estimate: string | null;
  source: string;
  url: string;
  created_by: string;
  created_at: string;
};

export type NewManualPreview = {
  game: string;
  version: string;
  kind: "version" | "banner";
  phase: string;
  pool: "" | "role" | "weapon";
  title: string;
  aliases?: string[];
  day: string;
  official: boolean;
  source: string;
  url: string;
};

export type ManualPreviewTypeTone = "version" | "role" | "weapon" | "warn";

const VERSION_PATTERN = /^[vV]?\s*(\d+(?:\.\d+)+)\s*(?:版本|版)?$/;

export function normalizeManualVersion(raw: string): string {
  const clean = raw.trim();
  const match = VERSION_PATTERN.exec(clean);
  return match?.[1] ?? clean;
}

export function parseManualAliases(raw: string): string[] {
  const seen = new Set<string>();
  const aliases: string[] = [];
  for (const part of raw.split(/[/／,，、]/)) {
    const clean = part.trim();
    if (!clean || seen.has(clean)) continue;
    seen.add(clean);
    aliases.push(clean);
  }
  return aliases;
}

export function isValidIsoDay(raw: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) return false;
  const [year, month, day] = raw.split("-").map(Number);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  return (
    parsed.getUTCFullYear() === year &&
    parsed.getUTCMonth() === month - 1 &&
    parsed.getUTCDate() === day
  );
}

export function prepareManualPreviewPayload(
  input: NewManualPreview & { aliasesText?: string },
): { ok: true; payload: NewManualPreview } | { ok: false; error: string } {
  const game = input.game.trim();
  if (!game) {
    return { ok: false, error: "请选择游戏" };
  }

  const version = normalizeManualVersion(input.version);
  if (!version) {
    return { ok: false, error: "版本号不能为空" };
  }

  const title = input.title.trim();
  if (!title) {
    return { ok: false, error: "展示标题不能为空" };
  }

  const day = input.day.trim();
  if (!isValidIsoDay(day)) {
    return { ok: false, error: "日期格式应为有效的 YYYY-MM-DD" };
  }

  const source = input.source.trim();
  if (!source) {
    return { ok: false, error: "来源名称不能为空" };
  }

  const url = input.url.trim();
  try {
    const parsedUrl = new URL(url);
    if (parsedUrl.protocol !== "https:" || !parsedUrl.hostname) {
      return { ok: false, error: "来源链接必须为有效的 https 地址" };
    }
  } catch {
    return { ok: false, error: "来源链接必须为有效的 https 地址" };
  }

  if (input.kind === "banner") {
    if (input.pool !== "role" && input.pool !== "weapon") {
      return { ok: false, error: "卡池预告必须明确选择角色池或武器池" };
    }
  } else if (input.kind === "version") {
    if (input.pool !== "") {
      return { ok: false, error: "版本更新预告不支持设置卡池类型" };
    }
  } else {
    return { ok: false, error: "请选择正确的预告类型" };
  }

  const rawAliases =
    input.aliases !== undefined ? input.aliases : parseManualAliases(input.aliasesText ?? "");
  const cleanAliases = [...new Set(rawAliases.map((item) => item.trim()).filter(Boolean))];

  return {
    ok: true,
    payload: {
      game,
      version,
      kind: input.kind,
      phase: input.kind === "banner" ? input.phase.trim() : "",
      pool: input.kind === "banner" ? input.pool : "",
      title,
      ...(cleanAliases.length > 0 ? { aliases: cleanAliases } : {}),
      day,
      official: Boolean(input.official),
      source,
      url,
    },
  };
}

export function manualPreviewTypeMeta(
  item: Pick<ManualPreviewItem, "kind" | "pool">,
): { label: string; tone: ManualPreviewTypeTone } {
  if (item.kind === "version") {
    return { label: "版本更新", tone: "version" };
  }
  if (item.pool === "role") {
    return { label: "角色池", tone: "role" };
  }
  if (item.pool === "weapon") {
    return { label: "武器池", tone: "weapon" };
  }
  return { label: "卡池（未设类型）", tone: "warn" };
}
