// 사람이 직접 고친 바이럴 캡션 목록(연동 시트 Script Property MANUAL_CAPTION_KEYS_V1의 사본).
// 시트 캡션 자동 채움(fillCaptionFromAsset_)이 매일 아침 이 목록을 건너뛰고, 같은 목록을 서버에 올린다.
// 캡션 워치독(scripts/viral_caption_watchdog.py)은 이 목록에 있는 줄을 '규칙 못 알아봄'으로 알리지 않는다.
export const MANUAL_CAPTION_KEYS_MARKER = "apps-script-manual-caption-keys";
export const MANUAL_CAPTION_KEYS_MAX = 1000; // 시트 쪽 상한 400의 여유분

export type ManualCaptionKeysInput = {
  keys: string[];
  source: string;
};

export function parseManualCaptionKeysInput(value: unknown): ManualCaptionKeysInput {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("body must be an object");
  }
  const input = value as Record<string, unknown>;
  if (!Array.isArray(input.keys)) throw new Error("keys must be an array");
  if (input.keys.length > MANUAL_CAPTION_KEYS_MAX) {
    throw new Error(`keys must have at most ${MANUAL_CAPTION_KEYS_MAX} items`);
  }
  const keys: string[] = [];
  const seen = new Set<string>();
  for (const raw of input.keys) {
    if (typeof raw !== "string") throw new Error("every key must be a string");
    const key = raw.trim();
    if (!key || key.length > 300 || /\s/.test(key)) throw new Error("every key must be 1-300 characters without spaces");
    if (seen.has(key)) continue;
    seen.add(key);
    keys.push(key);
  }
  const source = String(input.source ?? "").trim();
  if (!source || source.length > 80) throw new Error("source is required and must be at most 80 characters");
  return { keys, source };
}
