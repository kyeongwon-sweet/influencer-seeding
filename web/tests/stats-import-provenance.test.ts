import { test } from "node:test";
import assert from "node:assert/strict";

import { resolveImportedManualFlag } from "../lib/stats-import-provenance.ts";

const automatic = {
  manual: false,
  play_count: 100,
  reach_count: 80,
};

test("an identical automatic DB value stays automatic regardless of import mode", () => {
  assert.equal(resolveImportedManualFlag({
    metric: "play_count",
    incomingValue: 100,
    existing: automatic,
  }), false);
});

test("daily_auto marks a new sheet-only row manual", () => {
  assert.equal(resolveImportedManualFlag({
    metric: "play_count",
    incomingValue: 100,
  }), true);
});

test("daily_auto preserves an identical automatic DB value", () => {
  assert.equal(resolveImportedManualFlag({
    metric: "play_count",
    incomingValue: 100,
    existing: automatic,
  }), false);
});

test("daily_auto marks a changed sheet value manual", () => {
  assert.equal(resolveImportedManualFlag({
    metric: "play_count",
    incomingValue: 120,
    existing: automatic,
  }), true);
});

test("daily_auto never clears an existing manual flag", () => {
  assert.equal(resolveImportedManualFlag({
    metric: "play_count",
    incomingValue: 100,
    existing: { ...automatic, manual: true },
  }), true);
});

test("reach provenance uses reach_count rather than play_count", () => {
  assert.equal(resolveImportedManualFlag({
    metric: "reach_count",
    incomingValue: 80,
    existing: automatic,
  }), false);
  assert.equal(resolveImportedManualFlag({
    metric: "reach_count",
    incomingValue: 81,
    existing: automatic,
  }), true);
});

// ── 2026-12-02 사용자 지시 "시트에서 고친 숫자는 자동으로 반영되게" ──
//    12/01 BB초 배너 4건: 처음 시트값(1/10 오입력)이 manual=true로 들어간 뒤, 시트를 고쳐도 dailyAuto가 덮지 못해
//    리포트가 반나절 보류됐다. 시트 출처 수기행은 dailyAuto도 갱신, 대시보드 편집·출처 미상은 보존.
test("dailyAuto는 시트 출처 수기값을 새 시트값으로 덮을 수 있다", async () => {
  const { dailyAutoMayOverwrite } = await import("../lib/stats-import-provenance.ts");
  assert.equal(dailyAutoMayOverwrite({ manual: true, manual_source: "sheet", play_count: null, reach_count: 2280 }), true);
});

test("dailyAuto는 대시보드에서 고친 값·출처 미상 수기값은 덮지 않는다", async () => {
  const { dailyAutoMayOverwrite } = await import("../lib/stats-import-provenance.ts");
  assert.equal(dailyAutoMayOverwrite({ manual: true, manual_source: "dashboard", play_count: 100, reach_count: null }), false);
  assert.equal(dailyAutoMayOverwrite({ manual: true, manual_source: null, play_count: 100, reach_count: null }), false);
  assert.equal(dailyAutoMayOverwrite({ manual: true, play_count: 100, reach_count: null }), false);
});

test("자동값·행 없음은 지금처럼 덮을 수 있다", async () => {
  const { dailyAutoMayOverwrite } = await import("../lib/stats-import-provenance.ts");
  assert.equal(dailyAutoMayOverwrite(undefined), true);
  assert.equal(dailyAutoMayOverwrite({ manual: false, play_count: 100, reach_count: null }), true);
});

test("수기값 출처 배선 — 가져오기는 'sheet', 대시보드 편집은 'dashboard', 컬럼 없으면 키를 안 넣는다", async () => {
  const { readFileSync } = await import("node:fs");
  const { join } = await import("node:path");
  const read = (p: string) => readFileSync(join(import.meta.dirname, p), "utf8").replace(/\r\n/g, "\n");
  const route = read("../app/api/sponsored-posts/stats-import/route.ts");
  assert.match(route, /dailyAutoMayOverwrite\(/);
  assert.match(route, /hasSourceCol \? \{ \.\.\.r, manual_source: r\.manual \? "sheet" : null \} : r/);
  assert.match(route, /hasSourceCol\s*\?\s*"id, post_id, measured_at, play_count, reach_count, manual, manual_source"/);
  // 시트 출처 수기값은 같은 날짜 하한선에서 빠진다(낮춰 고친 값도 반영)
  assert.match(route, /!\(sheetManualSet\.has\(k\) && incomingKeys\.has\(k\)\)/);
  const dash = read("../app/api/sponsored-posts/[id]/stats/route.ts");
  assert.match(dash, /updates\.manual_source = updates\.manual === true \? "dashboard" : null/);
  assert.match(dash, /await hasManualSourceColumn\(supabase\)/);
  const banner = read("../app/api/sponsored-posts/banner-reach-sync/route.ts");
  assert.match(banner, /sourceCol \? \{ manual_source: "sheet" \} : \{\}/);
  const mig = read("../../supabase/migrations/20261202_post_daily_stats_manual_source.sql");
  assert.match(mig, /add column if not exists manual_source text/);
});
