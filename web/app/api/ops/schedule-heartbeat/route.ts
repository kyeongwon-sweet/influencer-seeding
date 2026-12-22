import { NextRequest, NextResponse } from "next/server";
import { checkCronAuth } from "@/lib/cron-auth";
import { excludeFailedGitHubLookups, resolveGitHubActionsToken } from "@/lib/github-actions-auth";
import { notifyBot } from "@/lib/slack";
import { decideEveningRecheck } from "@/lib/evening-recheck";
import { dispatchRecheck, recentRecheckRuns } from "@/lib/evening-recheck-dispatch";
import {
  WATCH_TARGETS,
  evaluateSchedules,
  formatHeartbeat,
  type HeartbeatRun,
} from "@/lib/schedule-heartbeat";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/**
 * 크로스 프로바이더 스케줄 하트비트 — GitHub 크론이 죽었는지 **GitHub 밖에서** 확인한다.
 *
 * 2026-07-30 사고: GitHub Actions 스케줄이 두 repo 모두 전면 정지했고, 감시자(cron-watchdog)도
 * 같은 스케줄러에 실려 있어 경보가 못 떴다. 이 라우트는 Google Apps Script 시간 트리거(또는 외부
 * 핑)가 호출하도록 만들어, 스케줄러 장애를 다른 제공자 경로로 감지·Slack 통보한다.
 *
 * 인증: Authorization: Bearer <CRON_SECRET>.
 * GitHub 조회: PUBLIC repo라 토큰 없이 읽는다(비인증 60req/h로 충분. 비공개 전환 시 GH_TOKEN 필요).
 * 부수효과: Slack 알림 + 저녁(19시 이후 KST) 첫 호출에서 리포트 재확인 워크플로를 1회 깨움. DB/시트 쓰기 없음.
 */

const REPO = process.env.OPS_GITHUB_REPO || "kyeongwon-sweet/influencer-seeding";

type GitHubRun = {
  updated_at: string;
  conclusion: string | null;
  event: string;
  html_url: string;
};

async function latestRun(repo: string, workflow: string, query: string): Promise<HeartbeatRun | null> {
  const url = `https://api.github.com/repos/${repo}/actions/workflows/${workflow}/runs?${query}&per_page=1`;
  const headers: Record<string, string> = {
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "schedule-heartbeat",
  };
  const token = resolveGitHubActionsToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(url, { headers, cache: "no-store" });
  if (!res.ok) throw new Error(`GitHub ${res.status} (${workflow})`);
  const json = (await res.json()) as { workflow_runs?: GitHubRun[] };
  const runs = json.workflow_runs ?? [];
  if (runs.length === 0) return null;
  const run = runs[0];
  return {
    updatedAt: run.updated_at,
    conclusion: run.conclusion,
    event: run.event,
    url: run.html_url,
  };
}

async function lastScheduleSuccess(repo: string, workflow: string): Promise<string | null> {
  return (await latestRun(repo, workflow, "status=success&event=schedule"))?.updatedAt ?? null;
}

/**
 * 저녁 리포트 재확인을 제시간에 깨운다 — GitHub 예약은 대부분 자정을 넘겨(69회 중 54회) 재확인을 못 했다(2026-12-22).
 * 이 라우트는 구글 트리거가 2시간마다 부르므로 19~24시에 2~3번 기회가 있다(실패하면 다음 번이 다시 깨움).
 * 하트비트 본업을 막지 않게 예외는 삼키되, 깨우기 실패는 알린다.
 */
async function ensureEveningRecheck() {
  try {
    const now = new Date();
    if (decideEveningRecheck(now, null).reason === "not_evening") return { act: false, reason: "not_evening" as const };
    const decision = decideEveningRecheck(now, await recentRecheckRuns());
    if (!decision.act) return decision;
    const r = await dispatchRecheck(decision.reportDate);
    if (!r.ok) {
      console.error("[evening-recheck] dispatch 실패", r.detail);
      await notifyBot(`⚠️ [저녁 리포트 재확인] ${decision.reportDate} 리포트 재확인을 시작하지 못했어요 — ${r.detail}`).catch(() => {});
    }
    return { ...decision, dispatched: r.ok, detail: r.detail };
  } catch (e) {
    console.error("[evening-recheck] 예외", e);
    return { act: false, reason: "error" as const };
  }
}

async function handler(req: NextRequest) {
  if (checkCronAuth(req) !== "ok") {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const eveningRecheck = await ensureEveningRecheck();

  const last: Record<string, string | null> = {};
  const errors: string[] = [];
  const lookupFailed = new Set<string>();
  await Promise.all(WATCH_TARGETS.map(async (t) => {
    try {
      last[t.workflow] = await lastScheduleSuccess(REPO, t.workflow);
    } catch (e) {
      errors.push(e instanceof Error ? e.message : String(e));
      // 조회 실패는 '스케줄 기록 없음'이 아니다. 해당 workflow의 판정을 보류한다.
      lookupFailed.add(t.workflow);
    }
  }));

  const findings = evaluateSchedules(
    last,
    new Date(),
    excludeFailedGitHubLookups(WATCH_TARGETS, lookupFailed),
  );
  const latestSchedule: Record<string, HeartbeatRun | null> = {};
  const latestSuccess: Record<string, HeartbeatRun | null> = {};
  await Promise.all(findings.flatMap((finding) => [
    latestRun(REPO, finding.workflow, "event=schedule")
      .then((run) => { latestSchedule[finding.workflow] = run; })
      .catch((e) => {
        errors.push(e instanceof Error ? e.message : String(e));
        latestSchedule[finding.workflow] = null;
      }),
    latestRun(REPO, finding.workflow, "status=success")
      .then((run) => { latestSuccess[finding.workflow] = run; })
      .catch((e) => {
        errors.push(e instanceof Error ? e.message : String(e));
        latestSuccess[finding.workflow] = null;
      }),
  ]));

  const { text, healthy } = formatHeartbeat(findings, REPO, latestSchedule, latestSuccess);
  const uniqueErrors = [...new Set(errors)];
  const lookupMessage = uniqueErrors.length > 0
    ? `⚠️ [스케줄 하트비트] ${REPO} — GitHub 조회 실패 ${uniqueErrors.length}건, 해당 스케줄 상태 판정 보류\n${uniqueErrors.slice(0, 3).join(" / ")}`
    : "";
  const message = lookupMessage
    ? (findings.length > 0 ? `${text}\n${lookupMessage}` : lookupMessage)
    : text;

  // 정상일 때 매번 알리면 소음이라, 이상(또는 조회 실패)일 때만 발송한다.
  if (!healthy || uniqueErrors.length > 0) await notifyBot(message).catch(() => {});

  return NextResponse.json({
    ok: true,
    eveningRecheck,
    healthy: healthy && uniqueErrors.length === 0,
    repo: REPO,
    findings,
    lastScheduleSuccess: last,
    latestSchedule,
    latestSuccess,
    errors: uniqueErrors,
  });
}

export async function POST(req: NextRequest) { return handler(req); }
export async function GET(req: NextRequest) { return handler(req); }
