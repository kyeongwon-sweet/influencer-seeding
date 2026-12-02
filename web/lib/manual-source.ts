// 수기값 출처(post_daily_stats.manual_source) — 'sheet'(시트에서 들어온 값) / 'dashboard'(대시보드에서 사람이 고친 값).
//
// 🚨 2026-12-02 사고(사용자 지시 "시트에서 고친 숫자는 자동으로 반영되게"): 매일 자동 가져오기(dailyAuto →
//    stats-import source=daily_auto)는 수기행(manual=true)을 덮지 않는다(대시보드 편집 보호, bd4c7bfe). 그런데
//    시트에서 처음 들어온 값도 manual=true로 저장돼(resolveImportedManualFlag) 그 뒤 **시트 정정까지** 막혔다.
//    12/01 BB초 배너 4건이 1/10로 잘못 들어간 뒤 시트를 고쳤는데 DB가 그대로라 리포트가 반나절 보류됐다.
// → 출처가 'sheet'인 수기행은 dailyAuto도 새 시트값으로 갱신한다. 'dashboard'·출처 미상(null = 컬럼 추가 전 행)은
//   지금처럼 보존한다(헛되게 넓히지 않음).
//
// 컬럼은 supabase/migrations/20261202_post_daily_stats_manual_source.sql. 적용 전에는 hasManualSourceColumn()=false →
//   쓰기에 manual_source 를 넣지 않고(넣으면 PostgREST가 요청 전체를 거부) 예전 동작 그대로 돈다.
import type { SupabaseClient } from "@supabase/supabase-js";

export type ManualSource = "sheet" | "dashboard";

let cache: { ok: boolean; at: number } | null = null;
const RETRY_MS = 10 * 60_000;

/** 컬럼이 있으면 true(한 번 확인되면 계속 true). 없으면 10분 뒤 다시 확인 — 마이그레이션 적용 후 재배포 없이 켜진다. */
export async function hasManualSourceColumn(sb: SupabaseClient): Promise<boolean> {
  if (cache && (cache.ok || Date.now() - cache.at < RETRY_MS)) return cache.ok;
  const { error } = await sb.from("post_daily_stats").select("manual_source").limit(1);
  cache = { ok: !error, at: Date.now() };
  return cache.ok;
}

export function resetManualSourceCacheForTest(): void {
  cache = null;
}
