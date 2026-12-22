/**
 * 저녁 리포트 재확인(report-evening-recheck.yml)을 제시간에 돌리는 순수 판정부. 네트워크를 모른다(테스트 가능).
 *
 * 왜 필요한가(2026-12-22 발견, 사용자 승인 "응."): 재확인은 GitHub 예약(19:10·21:40 KST)에만 기대 왔는데 매일
 * 자정을 넘겨(00:26~06:16) 시작됐고, 발송기의 '낮 12시 전 예약 실행은 아무것도 안 함' 안전장치에 걸려 한 번도
 * 재확인을 못 했다. 실행 결과는 '성공'이라 아무도 몰랐다(크런치봉봉 12/17·12/20 리포트에 늦게 들어온 글 누락).
 * → 시각은 구글이 보장한다. 이미 2시간마다 도는 Apps Script `scheduleHeartbeat` 가 부르는 라우트에서,
 *   저녁(19시 이후)에 아직 안 돌았으면 workflow_dispatch 로 깨운다(라이브 Apps Script 수정 불필요).
 */
import { addDaysToDate, kstDateOf } from "./dateRule.ts";

export const RECHECK_WORKFLOW = "report-evening-recheck.yml";
/** 이 시각(KST)부터 그날 회차. 오후 마지막 재수집(17시분)이 ~17:50에 끝나므로 19시면 늦은 글까지 들어와 있다. */
export const RECHECK_START_HOUR_KST = 19;

export type RecheckRun = { createdAt: string; status: string; conclusion: string | null };

export type RecheckDecision = {
  /** 지금 깨울 것인가 */
  act: boolean;
  reason: "not_evening" | "already_ran" | "not_run" | "lookup_failed";
  /** 재확인할 리포트 날짜 — 그날 회차 기준 '어제'. 실행이 자정을 넘겨도 바뀌지 않게 명시해서 넘긴다. */
  reportDate: string;
};

/** 회차 시작 시각(ISO). day = 회차가 열리는 KST 날짜. */
export function roundStartIso(day: string): string {
  return `${day}T${String(RECHECK_START_HOUR_KST).padStart(2, "0")}:00:00+09:00`;
}

/** 그 회차에 돌았거나 도는 중인 실행이 있나. 실패·취소된 실행은 세지 않는다(다음 번에 다시 깨운다). */
export function ranSince(runs: RecheckRun[], sinceIso: string): boolean {
  const since = Date.parse(sinceIso);
  return runs.some((r) =>
    Date.parse(r.createdAt) >= since && (r.status !== "completed" || r.conclusion === "success"));
}

/** runs=null 은 조회 실패 — 재확인은 숫자가 같으면 무동작이라 '실행 쪽으로' 기운다. */
export function decideEveningRecheck(now: Date, runs: RecheckRun[] | null): RecheckDecision {
  const today = kstDateOf(now) as string;
  const reportDate = addDaysToDate(today, -1);
  if (now.getTime() < Date.parse(roundStartIso(today))) return { act: false, reason: "not_evening", reportDate };
  if (runs === null) return { act: true, reason: "lookup_failed", reportDate };
  if (ranSince(runs, roundStartIso(today))) return { act: false, reason: "already_ran", reportDate };
  return { act: true, reason: "not_run", reportDate };
}

/**
 * 결과 감시(다음 날 11:30~12:00, 다른 구글 트리거 `ensureLateAudits`) — 어제저녁 회차가 한 번도 안 돌았나.
 * 안 돌았으면 그 회차의 대상일로 지금 대신 돌리고 운영자에게 알린다. 조회 실패(null)는 단정하지 않는다.
 */
export function missedLastEvening(now: Date, runs: RecheckRun[] | null): { missed: boolean; reportDate: string } {
  const yesterday = addDaysToDate(kstDateOf(now) as string, -1);
  const reportDate = addDaysToDate(yesterday, -1);
  return { missed: runs !== null && !ranSince(runs, roundStartIso(yesterday)), reportDate };
}
