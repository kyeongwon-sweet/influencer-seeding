/**
 * 아침 자동화 보장 — "오늘 안 돈 워크플로만 깨운다"의 순수 판정부.
 *
 * 왜 필요한가(실측 2026-08-07): GitHub cron이 이 저장소에서 **상시 3시간 지연**(설정 10:10 → 실제 13:2x)에
 * 이어 **이틀 연속 완전 누락**(08-06·08-07)했다. 반면 Apps Script 시간 트리거는 같은 기간 정상 발화했다.
 * → **Apps Script = 시각 보장자, GitHub Actions = 실행 환경**으로 역할을 나눈다.
 *   Python+시크릿이 필요한 워크플로는 HTTP로 직접 못 부른다 → 포팅 대신 `workflow_dispatch`로 깨운다.
 *
 * 이 파일은 네트워크를 모른다(테스트 가능). 실제 조회·dispatch는 라우트가 한다.
 */

export type WorkflowProbe = {
  /** 워크플로 파일명 (예: formula-audit.yml) */
  workflow: string;
  /** 오늘(KST) 성공 실행 수. 조회 실패는 -1 */
  todaySuccess: number;
};

export type EnsureAction = {
  workflow: string;
  /** dispatch 할 것인가 */
  act: boolean;
  reason: "already_done" | "not_run_today" | "lookup_failed";
  note: string;
};

/**
 * 워크플로별 조치 판정.
 *
 * ⚠️ 조회 실패(-1)는 **실행 쪽으로 기운다.** 감사 작업은 기본이 읽기 전용이고,
 *    Injibot은 당일 게시 여부를 다시 확인하므로 중복 실행 피해보다 **미실행 피해가 훨씬 크다**.
 *    audit-fallback이 이미 같은 규약을 쓰고 있어 정책을 일치시킨다.
 */
export function decideEnsure(probe: WorkflowProbe): EnsureAction {
  const { workflow, todaySuccess } = probe;
  if (todaySuccess < 0) {
    return { workflow, act: true, reason: "lookup_failed", note: "실행 이력 조회 실패 → 안전하게 1회 실행" };
  }
  if (todaySuccess > 0) {
    return { workflow, act: false, reason: "already_done", note: `오늘 성공 ${todaySuccess}회 — 건너뜀` };
  }
  return { workflow, act: true, reason: "not_run_today", note: "오늘 성공 실행 없음 → dispatch" };
}

/** 사람이 읽는 요약(슬랙·응답 공용). 조용한 성공은 알리지 않기 위해 호출측이 needsNotify로 거른다. */
export function formatEnsureSummary(
  actions: Array<EnsureAction & { dispatched?: boolean }>,
  kdate: string,
  dryRun: boolean,
): string {
  const head = `🕘 [아침 자동화 보장] ${kdate}${dryRun ? " (dry-run)" : ""}`;
  const lines = actions.map((a) => {
    if (!a.act) return `• ✅ ${a.workflow} — ${a.note}`;
    if (dryRun) return `• 🔎 ${a.workflow} — ${a.note} (dry-run이라 실행 안 함)`;
    return a.dispatched
      ? `• ▶️ ${a.workflow} — ${a.note} → 실행 요청 성공`
      : `• 🔴 ${a.workflow} — ${a.note} → **실행 요청 실패**`;
  });
  return [head, ...lines].join("\n");
}

/**
 * 알림을 보낼 필요가 있는가.
 * 전부 `already_done`이면 조용히 넘어간다(매일 아침 무의미한 슬랙을 만들지 않는다).
 * 하나라도 깨웠거나 실패했으면 알린다 — 스케줄러가 놀고 있다는 사실 자체가 정보다.
 */
export function needsNotify(actions: Array<EnsureAction & { dispatched?: boolean }>): boolean {
  return actions.some((a) => a.act);
}

/**
 * 오전 늦은 감시 보장(2026-12-02) — exportStats·바이럴 캡션 감시는 08시대 dailyAuto가 끝난 뒤(11시 이후)
 * 돌아야 의미가 있다. GitHub 예약(11:30·11:40)은 11월 내내 7~10시간, 12-01엔 17시간 밀려 다음날 새벽에
 * 돌았다(헛알림 사고). → Apps Script(11:45 전후)가 `?set=late`로 이 라우트를 불러 정시에 깨운다.
 */
export const LATE_WORKFLOWS = ["exportstats-watchdog.yml", "viral-caption-watchdog.yml"] as const;

/** 늦은 감시의 '오늘 회차' 시작 시각(KST). 이 시각 전에 끝난 실행은 전날 회차가 밀려 돈 것이라 세지 않는다. */
export const LATE_ROUND_START_KST = "11:00";

/**
 * `sinceIso` 이후에 **시작된** 성공 실행 수.
 * 늦은 감시는 전날 회차가 오늘 새벽에 밀려 돌 수 있어(12-01 회차가 12-02 04:36 실행), '오늘 날짜 성공'으로
 * 세면 오늘 회차를 건너뛰게 된다 → 오늘 회차 시작 시각 이후에 시작된 실행만 센다.
 */
export function countSuccessSince(
  runs: Array<{ createdAt: string; conclusion: string | null }>,
  sinceIso: string,
): number {
  const since = new Date(sinceIso).getTime();
  return runs.filter((r) => r.conclusion === "success" && new Date(r.createdAt).getTime() >= since).length;
}

/**
 * 늦은 감시 세트의 알림 기준: 깨우기 **실패**만 알린다.
 * GitHub 예약은 매일 수시간 밀리므로 '깨웠다'는 매일 생기는 정상 동작이라 알리면 소음이 된다.
 */
export function needsNotifyLate(actions: Array<EnsureAction & { dispatched?: boolean }>, dryRun: boolean): boolean {
  return !dryRun && actions.some((a) => a.act && a.dispatched === false);
}
