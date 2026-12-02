-- 수기값 출처 — 'sheet'(시트에서 들어온 값) / 'dashboard'(대시보드에서 사람이 고친 값). NULL = 출처 미상(이 컬럼 이전 행).
-- 2026-12-02 사용자 지시 "시트에서 고친 숫자는 자동으로 반영되게": 매일 자동 가져오기가 시트 출처 수기행은
--   새 시트값으로 갱신하고, 대시보드 편집·출처 미상 행은 지금처럼 보존한다. web/lib/manual-source.ts 참고.
-- 추가만 하고 기존 데이터는 바꾸지 않는다(재실행 안전). 적용 전에도 웹은 예전 동작으로 정상 동작한다.
alter table public.post_daily_stats
  add column if not exists manual_source text
  check (manual_source is null or manual_source in ('sheet', 'dashboard'));

notify pgrst, 'reload schema';
