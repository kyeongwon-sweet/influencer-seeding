import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";

const workflow = readFileSync(
  new URL("../../.github/workflows/auto-end-reconcile.yml", import.meta.url),
  "utf8",
);
const reconcile = readFileSync(
  new URL("../../scripts/reconcile_auto_end.py", import.meta.url),
  "utf8",
);
const dailyReportWorkflow = readFileSync(
  new URL("../../.github/workflows/injibot-daily-report.yml", import.meta.url),
  "utf8",
);
const dailyReport = readFileSync(
  new URL("../../scripts/daily_collect_report.py", import.meta.url),
  "utf8",
);
const collectWorkflow = readFileSync(
  new URL("../../.github/workflows/cron-daily-collect.yml", import.meta.url),
  "utf8",
);

// 2026-12-02 재발방지: 종료 작업이 GitHub 예약 지연으로 12-01 14:45 KST에야 돌았다(리포트 헛알림의 뿌리).
//   주 실행 = 자정 수집 직후 dispatch, 예약 = 수집 완료를 확인한 뒤에만 적용하는 백업.
test("auto-end reconciliation keeps one gated backup schedule in safe end-only mode", () => {
  // 00:17 KST '자정 수집 전에 종료'는 오늘 종료일 글의 마지막 날 값을 끊는다 → 제거.
  assert.doesNotMatch(workflow, /cron: "17 15 \* \* \*"/);
  assert.match(workflow, /^  schedule:\s*\n(?:\s*#[^\n]*\n)*\s+- cron: "17 19 \* \* \*"/m);
  assert.match(workflow, /github\.event_name.*schedule/);
  assert.match(workflow, /gate="--require-collection"/);
  assert.match(workflow, /\$flag \$end_only \$gate/);
  assert.match(workflow, /GH_TOKEN: \$\{\{ github\.token \}\}/);
  assert.match(workflow, /^permissions:\s*\n\s+actions: read/m);
  assert.match(workflow, /end_only="--end-only"/);
  assert.doesNotMatch(workflow, /end_only=""/);
  assert.match(workflow, /apply_mode="dry-run-end-only"/);
  assert.match(workflow, /target_date=\$\(TZ=Asia\/Seoul date \+%F\)/);
  assert.match(workflow, /group: auto-end-reconcile/);
});

test("collection dispatches auto-end right after it finishes, for the day after the collected date", () => {
  const step = collectWorkflow.split("- name: 수집 완료 후 자동종료 실행")[1]?.split("\n      - name:")[0] ?? "";
  assert.ok(step, "cron-daily-collect.yml에 '수집 완료 후 자동종료 실행' 단계가 없다");
  assert.match(step, /steps\.collection_complete\.outcome == 'success'/);
  assert.match(step, /steps\.collect\.outcome == 'success'/);
  // 2026-12-08: 보충 수집마다 부르면 하루 5번(4번은 종료 0건) 조회수 기록 전체를 읽는다 → 주 수집만.
  const condition = step.split("\n").find((line) => line.trim().startsWith("if:")) ?? "";
  assert.match(condition, /steps\.role\.outputs\.role == 'primary'/, "주 수집이 끝났을 때만 불러야 한다");
  assert.match(step, /KDATE: \$\{\{ steps\.check\.outputs\.kdate \}\}/);
  assert.match(step, /target=\$\(TZ=Asia\/Seoul date -d "\$\{KDATE\} \+ 1 day" \+%F\)/);
  assert.match(step, /gh workflow run auto-end-reconcile\.yml[^\n]*-f target_date="\$\{target\}" -f apply=true/);
  assert.match(collectWorkflow, /actions: write/);
  assert.ok(
    collectWorkflow.indexOf("- name: Collection completion marker") <
      collectWorkflow.indexOf("- name: 수집 완료 후 자동종료 실행"),
    "자동종료 dispatch는 수집 완료 마커 뒤에 있어야 한다(마커 결과를 조건으로 쓴다)",
  );
});

test("the collection gate runs before any DB access and the report's dry-run watchdog stays ungated", () => {
  assert.match(reconcile, /"--require-collection"/);
  assert.match(reconcile, /def collection_gate\(/);
  assert.match(reconcile, /collection_ran_for_date\(runs, prev_day\)/);
  assert.ok(
    reconcile.indexOf("if args.require_collection:") < reconcile.indexOf("client = get_client()"),
    "보류된 예약 실행은 DB를 읽지도 쓰지도 않아야 한다",
  );
  const watchdogStep = dailyReportWorkflow.split("Check overdue auto-end backlog")[1]?.split("- name:")[0] ?? "";
  assert.ok(watchdogStep.includes("reconcile_auto_end.py"));
  assert.doesNotMatch(watchdogStep, /--require-collection|--apply/);
});

test("scheduled reconciliation preserves manual tracking and never reopens ended posts", () => {
  assert.match(reconcile, /parser\.add_argument\(\s*"--end-only"/);
  assert.match(reconcile, /and not args\.end_only/);
  assert.match(reconcile, /manual_tracked_ids/);
  assert.match(reconcile, /manual_tracked=\(post\["id"\] in manual_tracked_ids\)/);
  assert.match(reconcile, /asset_name/);
  assert.match(reconcile, /manual_fields/);
});

test("an independent daily report warns when auto-end reconciliation silently misses posts", () => {
  assert.match(dailyReportWorkflow, /Check overdue auto-end backlog/);
  assert.match(dailyReportWorkflow, /continue-on-error: true/);
  assert.match(dailyReportWorkflow, /AUTO_END_WATCHDOG_OUTCOME/);
  assert.match(dailyReport, /자동종료 누락 \{count\}건/);
  assert.match(dailyReport, /자동종료 워치독 검사 실패/);
});
