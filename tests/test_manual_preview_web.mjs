import assert from "node:assert/strict";
import test from "node:test";
import {
  manualPreviewTypeMeta,
  normalizeManualVersion,
  parseManualAliases,
  prepareManualPreviewPayload,
} from "../apps/web/app/admin/manual-preview.ts";

const validBannerBase = {
  game: "原神",
  version: "7.3版本",
  kind: "banner",
  phase: " 上半 ",
  pool: "weapon",
  title: " 「神铸赋形」 · 护摩之杖 ",
  day: "2026-12-16",
  official: true,
  source: " 官方前瞻预告 ",
  url: " https://www.taptap.cn/moment/878017064449608613 ",
};

test("normalizeManualVersion strips optional v prefix and 版本 suffix", () => {
  assert.equal(normalizeManualVersion(" 7.3版本 "), "7.3");
  assert.equal(normalizeManualVersion("v1.0版本"), "1.0");
  assert.equal(normalizeManualVersion("V3.5"), "3.5");
  assert.equal(normalizeManualVersion("1.2"), "1.2");
});

test("parseManualAliases splits delimiters and deduplicates", () => {
  assert.deepEqual(
    parseManualAliases(" 护摩之杖 / Homa ，护摩之杖、终末 "),
    ["护摩之杖", "Homa", "终末"],
  );
});

test("prepareManualPreviewPayload requires explicit role or weapon pool for banner kind", () => {
  const missingPool = prepareManualPreviewPayload({
    ...validBannerBase,
    pool: "",
  });
  assert.equal(missingPool.ok, false);
  if (!missingPool.ok) {
    assert.match(missingPool.error, /角色池或武器池/);
  }

  const weaponOk = prepareManualPreviewPayload({
    ...validBannerBase,
    aliasesText: "护摩之杖 / Staff of Homa",
  });
  assert.equal(weaponOk.ok, true);
  if (weaponOk.ok) {
    assert.equal(weaponOk.payload.version, "7.3");
    assert.equal(weaponOk.payload.pool, "weapon");
    assert.equal(weaponOk.payload.phase, "上半");
    assert.deepEqual(weaponOk.payload.aliases, ["护摩之杖", "Staff of Homa"]);
  }

  const roleOk = prepareManualPreviewPayload({
    ...validBannerBase,
    pool: "role",
    title: "达妮卡 · 奉星执仪",
  });
  assert.equal(roleOk.ok, true);
  if (roleOk.ok) {
    assert.equal(roleOk.payload.pool, "role");
    assert.equal(roleOk.payload.aliases, undefined);
  }
});

test("prepareManualPreviewPayload validates version kind, date, URL, and required text", () => {
  const invalidVersionWithPool = prepareManualPreviewPayload({
    ...validBannerBase,
    kind: "version",
    pool: "weapon",
  });
  assert.equal(invalidVersionWithPool.ok, false);

  const validVersion = prepareManualPreviewPayload({
    ...validBannerBase,
    kind: "version",
    pool: "",
    phase: "上半",
    title: "7.3 版本「她所眷爱的世界」",
  });
  assert.equal(validVersion.ok, true);
  if (validVersion.ok) {
    assert.equal(validVersion.payload.pool, "");
    assert.equal(validVersion.payload.phase, "");
  }

  const badCalendarDate = prepareManualPreviewPayload({
    ...validBannerBase,
    day: "2026-02-30",
  });
  assert.equal(badCalendarDate.ok, false);

  const nonHttpsUrl = prepareManualPreviewPayload({
    ...validBannerBase,
    url: "http://example.test/not-https",
  });
  assert.equal(nonHttpsUrl.ok, false);

  const blankVersion = prepareManualPreviewPayload({
    ...validBannerBase,
    version: "   ",
  });
  assert.equal(blankVersion.ok, false);

  const blankSource = prepareManualPreviewPayload({
    ...validBannerBase,
    source: "   ",
  });
  assert.equal(blankSource.ok, false);
});

test("manualPreviewTypeMeta distinguishes version, role banner, weapon banner, and legacy unset pool", () => {
  assert.deepEqual(manualPreviewTypeMeta({ kind: "version", pool: "" }), {
    label: "版本更新",
    tone: "version",
  });
  assert.deepEqual(manualPreviewTypeMeta({ kind: "banner", pool: "role" }), {
    label: "角色池",
    tone: "role",
  });
  assert.deepEqual(manualPreviewTypeMeta({ kind: "banner", pool: "weapon" }), {
    label: "武器池",
    tone: "weapon",
  });
  assert.deepEqual(manualPreviewTypeMeta({ kind: "banner", pool: "" }), {
    label: "卡池（未设类型）",
    tone: "warn",
  });
});
