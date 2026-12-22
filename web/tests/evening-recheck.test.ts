import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { decideEveningRecheck, missedLastEvening } from "../lib/evening-recheck.ts";

const at = (kst: string) => new Date(`${kst}+09:00`);
const run = (kst: string, status = "completed", conclusion: string | null = "success") =>
  ({ createdAt: at(kst).toISOString(), status, conclusion });

test("저녁 7시 전에는 아무것도 안 한다", () => {
  for (const t of ["2026-12-22T00:10:00", "2026-12-22T12:20:00", "2026-12-22T18:59:59"]) {
    assert.equal(decideEveningRecheck(at(t), []).reason, "not_evening", t);
  }
});

test("저녁 첫 호출은 깨우고, 대상은 KST 어제", () => {
  assert.deepEqual(decideEveningRecheck(at("2026-12-22T19:05:00"), []),
    { act: true, reason: "not_run", reportDate: "2026-12-21" });
  assert.equal(decideEveningRecheck(at("2026-12-22T23:50:00"), []).reportDate, "2026-12-21");
});

test("2026-12-22 사고: 새벽에 밀려 돈 '성공'은 오늘 저녁 회차로 치지 않는다", () => {
  const late = [run("2026-12-22T04:46:15"), run("2026-12-22T06:15:52")];
  assert.equal(decideEveningRecheck(at("2026-12-22T19:05:00"), late).act, true);
});

test("같은 저녁 두 번째 호출은 무동작, 도는 중이어도 무동작, 실패했으면 다시 깨운다", () => {
  const now = at("2026-12-22T21:05:00");
  assert.equal(decideEveningRecheck(now, [run("2026-12-22T19:05:10")]).reason, "already_ran");
  assert.equal(decideEveningRecheck(now, [run("2026-12-22T21:04:00", "in_progress", null)]).reason, "already_ran");
  assert.equal(decideEveningRecheck(now, [run("2026-12-22T19:05:10", "completed", "failure")]).act, true);
});

test("실행 기록 조회 실패는 실행 쪽으로(재확인은 같으면 무동작)", () => {
  assert.equal(decideEveningRecheck(at("2026-12-22T19:05:00"), null).reason, "lookup_failed");
});

test("다음 날 감시 — 어제저녁이 빠졌으면 그 회차의 대상일을 잡고, 조회 실패는 단정하지 않는다", () => {
  const now = at("2026-12-23T11:43:00");
  assert.deepEqual(missedLastEvening(now, [run("2026-12-22T06:15:52")]), { missed: true, reportDate: "2026-12-21" });
  assert.equal(missedLastEvening(now, [run("2026-12-22T19:05:10")]).missed, false);
  assert.equal(missedLastEvening(now, null).missed, false);
});

test("배선 — 두 구글 트리거 라우트와 워크플로 입력", () => {
  const read = (p: string) => readFileSync(join(import.meta.dirname, "..", p), "utf8").replace(/\r\n/g, "\n");
  const beat = read("app/api/ops/schedule-heartbeat/route.ts");
  assert.match(beat, /const eveningRecheck = await ensureEveningRecheck\(\);/);
  assert.ok(beat.indexOf('status: 401') < beat.indexOf("await ensureEveningRecheck()"), "인증 뒤에 깨워야 한다");
  assert.match(read("app/api/ops/ensure-daily-audits/route.ts"), /late \? await checkLastEveningRecheck\(dryRun\)/);
  assert.match(read("lib/evening-recheck-dispatch.ts"), /inputs: \{ product: "all", date: reportDate \}/);
  const wf = read("../.github/workflows/report-evening-recheck.yml");
  assert.match(wf, /options: \[jd, kbong, pbachi, all\]/);
  assert.match(wf, /inputs\.product \}\}" = "all" \]; \} && \[ "\$\{\{ matrix\.product \}\}" != "pbachi" \]/);
});
