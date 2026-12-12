import assert from "node:assert/strict";
import test from "node:test";
import {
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

test("manual previews normalize version, aliases and pool fields before submission", () => {
  const banner = prepareManualPreviewPayload({
    ...validBannerBase, version: " v7.3版本 ", aliasesText: "护摩之杖 / Homa ，护摩之杖、终末",
  });
  assert.equal(banner.ok, true);
  assert.equal(banner.payload.version, "7.3");
  assert.equal(banner.payload.pool, "weapon");
  assert.equal(banner.payload.phase, "上半");
  assert.deepEqual(banner.payload.aliases, ["护摩之杖", "Homa", "终末"]);

  const version = prepareManualPreviewPayload({ ...validBannerBase, kind: "version", pool: "" });
  assert.equal(version.ok, true);
  assert.equal(version.payload.phase, "");
});

test("manual previews reject incompatible pools, impossible dates and incomplete sources", () => {
  for (const fields of [
    { pool: "" }, { kind: "version" }, { day: "2026-02-30" },
    { url: "http://example.test" }, { version: " " }, { source: " " },
  ]) {
    assert.equal(prepareManualPreviewPayload({ ...validBannerBase, ...fields }).ok, false, JSON.stringify(fields));
  }
});
