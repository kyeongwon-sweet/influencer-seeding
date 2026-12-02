export type StatsImportSource = "daily_auto" | "manual_sheet";
export type ImportedMetric = "play_count" | "reach_count";

export type ExistingMetricSnapshot = {
  manual: boolean | null;
  /** 수기값 출처('sheet'|'dashboard'), 컬럼 없음·미상이면 null/undefined. web/lib/manual-source.ts */
  manual_source?: string | null;
  play_count: number | null;
  reach_count: number | null;
};

type ResolveImportedManualFlagArgs = {
  metric: ImportedMetric;
  incomingValue: number;
  existing?: ExistingMetricSnapshot;
};

/**
 * `manual` describes where the value came from, not who started the import.
 * A daily sync may safely preserve an identical automatic DB value, but a new
 * or changed sheet value is sheet-authored and must remain protected as manual.
 */
export function resolveImportedManualFlag({
  metric,
  incomingValue,
  existing,
}: ResolveImportedManualFlagArgs): boolean {
  if (!existing || existing.manual) return true;

  const existingValue = existing[metric];
  if (existingValue == null) return true;
  return Number(existingValue) !== Number(incomingValue);
}

/**
 * 매일 자동 가져오기(daily_auto)가 이 (게시물·날짜) 행을 새 시트값으로 덮어도 되나.
 * - 행 없음·자동값(manual=false) → 덮어도 됨(기존 규칙).
 * - 시트에서 들어온 수기값(manual_source='sheet') → 덮어도 됨: 시트에서 고친 숫자가 반영돼야 한다(2026-12-02 사용자 지시).
 * - 대시보드에서 고친 값('dashboard')·출처 미상(null) → 보존(대시보드 편집 보호, bd4c7bfe).
 */
export function dailyAutoMayOverwrite(existing?: ExistingMetricSnapshot): boolean {
  if (!existing || !existing.manual) return true;
  return existing.manual_source === "sheet";
}
