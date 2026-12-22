import { NextRequest, NextResponse } from "next/server";
import { checkCronAuth } from "@/lib/cron-auth";
import { todayKST } from "@/lib/dateRule";
import { resolveGitHubActionsToken } from "@/lib/github-actions-auth";
import { formatGitHubTokenExpiryMessage, getGitHubTokenExpiryFindings } from "@/lib/github-token-expiry";
import { notifyBot } from "@/lib/slack";
import { countTodaySuccess } from "@/lib/audit-fallback";
import { missedLastEvening } from "@/lib/evening-recheck";
import { dispatchRecheck, recentRecheckRuns } from "@/lib/evening-recheck-dispatch";
import {
  countSuccessSince,
  decideEnsure,
  formatEnsureSummary,
  LATE_ROUND_START_KST,
  LATE_WORKFLOWS,
  needsNotify,
  needsNotifyLate,
  type EnsureAction,
} from "@/lib/ensure-daily-audits";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const maxDuration = 60;

/**
 * 아침 자동화 보장 — 오늘 안 돈 중요 워크플로만 `workflow_dispatch`로 깨운다.
 *
 * 배경(실측 2026-08-07): GitHub cron이 상시 3시간 지연(설정 10:10 → 실제 13:2x)에 이어
 * **이틀 연속 완전 누락**했다. Apps Script 시간 트리거는 같은 기간 정상 발화했다.
 * → Apps Script(09:40 KST)가 이 라우트를 호출 = **시각은 구글이 보장, 실행은 GitHub이 담당**.
 *   Python+시크릿 작업은 HTTP로 직접 못 부른다 → 포팅 대신 dispatch로 깨운다.
 *
 * 중복 방지: 오늘 성공 실행이 있으면 skip(=GitHub cron이 제때 돌았으면 무동작).
 * 알림: 전부 skip이면 조용히, 하나라도 깨웠거나 실패했으면 Slack.
 * `?dry_run=1` 이면 판정만 한다.
 *
 * `?set=late`(2026-12-02): 11:45 전후 Apps Script가 부르는 **늦은 감시 세트**(exportStats·바이럴 캡션 감시).
 *   오늘 11:00 KST 이후 시작된 성공만 '이미 돎'으로 센다(전날 회차가 새벽에 밀려 돈 것은 제외),
 *   깨우는 건 매일 정상이라 조용히 — 깨우기 실패만 알린다.
 */
const REPO = process.env.GITHUB_REPOSITORY || "kyeongwon-sweet/influencer-seeding";
const WORKFLOWS = [
  "injibot-daily-report.yml",
  "formula-audit.yml",
  "invalid-creator-fields.yml",
] as const;
/** dispatch 시 기본 브랜치. 워크플로가 default branch에만 있으므로 고정. */
const REF = "main";

/** 오늘(KST) 성공 실행 수(`sinceIso`가 있으면 그 시각 이후 시작된 성공 수). 조회 실패는 -1(호출측이 '실행 쪽으로' 판정). */
async function todaySuccessCount(workflow: string, kdate: string, sinceIso?: string): Promise<number> {
  try {
    const url = `https://api.github.com/repos/${REPO}/actions/workflows/${workflow}/runs?status=success&per_page=20`;
    const headers: Record<string, string> = { Accept: "application/vnd.github+json", "User-Agent": "ensure-daily-audits" };
    const token = resolveGitHubActionsToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch(url, { headers, cache: "no-store" });
    if (!res.ok) return -1;
    const json = (await res.json()) as {
      workflow_runs?: Array<{ created_at: string; updated_at: string; conclusion: string | null }>;
    };
    const list = json.workflow_runs ?? [];
    if (sinceIso) {
      return countSuccessSince(list.map((r) => ({ createdAt: r.created_at, conclusion: r.conclusion })), sinceIso);
    }
    return countTodaySuccess(list.map((r) => ({ updatedAt: r.updated_at, conclusion: r.conclusion })), kdate);
  } catch {
    return -1;
  }
}

/**
 * workflow_dispatch 1회. 성공 여부만 돌려준다.
 * ⚠️ 조회용 토큰(OPS_GITHUB_TOKEN/GITHUB_TOKEN)은 읽기 전용일 수 있어 **dispatch 전용 토큰을 우선**한다.
 *    권한이 없으면 401/403이 나므로 실패를 삼키지 말고 로그·알림에 남긴다(조용한 실패 금지).
 */
async function dispatchWorkflow(workflow: string): Promise<{ ok: boolean; detail: string }> {
  const token = process.env.GH_DISPATCH_TOKEN?.trim() || resolveGitHubActionsToken();
  if (!token) return { ok: false, detail: "dispatch 토큰 없음(GH_DISPATCH_TOKEN)" };
  try {
    const res = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${workflow}/dispatches`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": "ensure-daily-audits",
      },
      body: JSON.stringify({ ref: REF }),
      cache: "no-store",
    });
    if (res.status === 204) return { ok: true, detail: "204" };
    return { ok: false, detail: `${res.status} ${(await res.text()).slice(0, 200)}` };
  } catch (e) {
    return { ok: false, detail: e instanceof Error ? e.message : String(e) };
  }
}

/**
 * 어제저녁 리포트 재확인이 실제로 돌았나(결과 감시, `set=late` 하루 1회). 안 돌았으면 지금 대신 돌리고 알린다.
 * 저녁에 깨우는 쪽(schedule-heartbeat, 2시간 트리거)과 다른 구글 트리거라 한쪽이 멈춰도 드러난다(2026-12-22).
 */
async function checkLastEveningRecheck(dryRun: boolean) {
  const check = missedLastEvening(new Date(), await recentRecheckRuns());
  if (!check.missed || dryRun) return check;
  const r = await dispatchRecheck(check.reportDate);
  await notifyBot(
    `⚠️ [저녁 리포트 재확인] 어제저녁 재확인이 돌지 않았어요(${check.reportDate} 리포트). ` +
    (r.ok ? "지금 대신 돌렸어요." : `대신 돌리는 것도 실패했어요 — ${r.detail}`),
  ).catch(() => {});
  return { ...check, dispatched: r.ok, detail: r.detail };
}

async function handler(req: NextRequest) {
  if (checkCronAuth(req) !== "ok") {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }
  const dryRun = req.nextUrl.searchParams.get("dry_run") === "1";
  const late = req.nextUrl.searchParams.get("set") === "late";
  const kdate = todayKST();
  const sinceIso = late ? `${kdate}T${LATE_ROUND_START_KST}:00+09:00` : undefined;
  const workflows: readonly string[] = late ? LATE_WORKFLOWS : WORKFLOWS;

  const actions: Array<EnsureAction & { dispatched?: boolean; detail?: string }> = [];
  for (const workflow of workflows) {
    const todaySuccess = await todaySuccessCount(workflow, kdate, sinceIso);
    const action = decideEnsure({ workflow, todaySuccess });
    if (action.act && !dryRun) {
      const r = await dispatchWorkflow(workflow);
      if (!r.ok) console.error("[ensure-daily-audits] dispatch 실패", workflow, r.detail);
      actions.push({ ...action, dispatched: r.ok, detail: r.detail });
    } else {
      actions.push(action);
    }
  }

  const summary = formatEnsureSummary(actions, kdate, dryRun);
  const text = late ? summary.replace("[아침 자동화 보장]", "[오전 늦은 감시 보장]") : summary;
  const tokenExpiryFindings = getGitHubTokenExpiryFindings();
  const tokenExpiryText = formatGitHubTokenExpiryMessage(tokenExpiryFindings);
  const message = tokenExpiryText ? `${text}\n${tokenExpiryText}` : text;
  const notify = late ? needsNotifyLate(actions, dryRun) : needsNotify(actions);
  if (notify || tokenExpiryFindings.length > 0) await notifyBot(message).catch(() => {});
  const eveningRecheck = late ? await checkLastEveningRecheck(dryRun).catch(() => null) : undefined;
  const allOk = actions.every((a) => !a.act || dryRun || a.dispatched);
  return NextResponse.json({
    ok: allOk,
    kdate,
    set: late ? "late" : "morning",
    dryRun,
    actions,
    tokenExpiryFindings,
    eveningRecheck,
    message,
  }, { status: allOk ? 200 : 500 });
}

export async function POST(req: NextRequest) { return handler(req); }
export async function GET(req: NextRequest) { return handler(req); }
