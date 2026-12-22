// 저녁 재확인 워크플로 조회·깨우기(네트워크). 판정은 lib/evening-recheck.ts.
import { resolveGitHubActionsToken } from "@/lib/github-actions-auth";
import { RECHECK_WORKFLOW, type RecheckRun } from "@/lib/evening-recheck";

const REPO = process.env.OPS_GITHUB_REPO || "kyeongwon-sweet/influencer-seeding";
const BASE = `https://api.github.com/repos/${REPO}/actions/workflows/${RECHECK_WORKFLOW}`;
const HEADERS = {
  Accept: "application/vnd.github+json",
  "X-GitHub-Api-Version": "2022-11-28",
  "User-Agent": "evening-recheck",
};

/** 최근 실행 목록. 조회 실패는 null('기록 없음'과 구분). */
export async function recentRecheckRuns(): Promise<RecheckRun[] | null> {
  try {
    const token = resolveGitHubActionsToken();
    const res = await fetch(`${BASE}/runs?per_page=20`, {
      headers: token ? { ...HEADERS, Authorization: `Bearer ${token}` } : HEADERS,
      cache: "no-store",
    });
    if (!res.ok) return null;
    const json = (await res.json()) as {
      workflow_runs?: Array<{ created_at: string; status: string; conclusion: string | null }>;
    };
    return (json.workflow_runs ?? []).map((r) => ({ createdAt: r.created_at, status: r.status, conclusion: r.conclusion }));
  } catch {
    return null;
  }
}

/** 쫀득바·크런치봉봉을 그 날짜로 재확인. 조회용 토큰은 읽기 전용일 수 있어 dispatch 전용 토큰을 우선한다. */
export async function dispatchRecheck(reportDate: string): Promise<{ ok: boolean; detail: string }> {
  const token = process.env.GH_DISPATCH_TOKEN?.trim() || resolveGitHubActionsToken();
  if (!token) return { ok: false, detail: "dispatch 토큰 없음(GH_DISPATCH_TOKEN)" };
  try {
    const res = await fetch(`${BASE}/dispatches`, {
      method: "POST",
      headers: { ...HEADERS, Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ ref: "main", inputs: { product: "all", date: reportDate } }),
      cache: "no-store",
    });
    if (res.status === 204) return { ok: true, detail: "204" };
    return { ok: false, detail: `${res.status} ${(await res.text()).slice(0, 200)}` };
  } catch (e) {
    return { ok: false, detail: e instanceof Error ? e.message : String(e) };
  }
}
