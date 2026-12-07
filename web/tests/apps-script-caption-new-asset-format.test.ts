// 연동시트 캡션 = 소재명 파생 규칙(captionFromAssetName_) — 10월 말 새 소재명 형식도 인식.
// 2026-11-03 사용자: "소재명에서 규칙에 맞으면 캡션에 자동적용하기로 했잖아".
//   새 형식은 제품 표시에 P가 없고(스틱바·파인트) 기획자 칸이 빈칸이라 규칙이 빈 값을 돌려줬다
//   → 바이럴 행의 스크랩 해시태그 캡션이 그대로 남았다(실측 17행, 2026-10-29~31).
// 아래 소재명은 모두 RD 시트 실제 값이다.

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const appsScript = readFileSync(join(import.meta.dirname, "../../Combined_Sheet_AppsScript.gs"), "utf8");
const src = appsScript.slice(appsScript.indexOf("function cleanAssetCaption_("), appsScript.indexOf("function fillCaptionFromAsset_()"));
const cap = new Function(`${src}; return captionFromAssetName_;`)() as (asset: string, type: string) => string;

const V = "바이럴 (영상)";

test("🚨 새 형식(스틱바, P 없음·기획자 칸 빈칸)도 캡션을 뽑는다", () => {
  assert.equal(
    cap("[26.10]F_V_JD복_인지_복쫀바출시_유명인활용형__main.렉카_소혜.여돌냉장고에이런거들어있어도되는거예요.흰.안예빈.X_스틱바__261029_빙과_이채윤", V),
    "소혜.여돌냉장고에이런거들어있어도되는거예요.흰.안예빈",
  );
});

test("새 형식(파인트, P 없음)도 캡션을 뽑는다", () => {
  assert.equal(
    cap("[26.10]F_V_P바치_인지_바치케출시_바이럴형_맛잘알권위_main.릴스_대세감파급력.AI먹방.떵개ai아닌거확실함.X_파인트__261030_빙과_박채현", V),
    "대세감파급력.AI먹방.떵개ai아닌거확실함",
  );
});

test("옛 형식(2P·파인트P·스틱바P)은 그대로", () => {
  assert.equal(cap("[26.06]F_V_JD망_바이럴_쫀득바출시_바이럴형_썰풀기형_var3.릴스_검.온라인파묘.X_2P_이재원_260610_빙과_유영현", V), "검.온라인파묘");
  assert.equal(cap("F_V_P혼_바이럴_말차재입고_바이럴형_커뮤니티_var3.렉카_성분비교.제로가아님.X_스틱바P_손유곤_260818_빙과_유영현", V), "성분비교.제로가아님");
});

test("숫자만 있고 P가 없으면 여전히 인정하지 않는다(오탐 방지)", () => {
  assert.equal(cap("[26.10]F_V_JD복_바이럴_x_y_main.렉카_어떤문장.X_2__261029_빙과_누구", V), "");
});

// ── 정책: 새 형식은 해시태그가 없어도 소재명 캡션으로(2026-11-03 사용자 "새 형식만 전부") ──
function runFill(rows: Array<{ asset: string; caption: string; type: string }>) {
  const fillSrc = appsScript.slice(appsScript.indexOf("function isNewViralAssetFormat_("), appsScript.indexOf("// 캡션 열만 수동 재적용할 때"));
  const edits: Array<{ row: number; value: string }> = [];
  const cols: Record<string, number> = { 소재명: 5, 캡션: 13, 채널분류: 4 };
  const sheet = {
    getLastRow: () => 1 + rows.length,
    getRange: (_r: number, col: number) => ({
      getValues: () => rows.map((x) => [col === 5 ? x.asset : col === 13 ? x.caption : x.type]),
    }),
  };
  const fn = new Function("getSheet_", "findHeaderCol_", "writeColumnRuns_", "Logger", "CONFIG",
    `${src}\n${fillSrc}\nreturn fillCaptionFromAsset_;`)(
    () => sheet,
    (_s: unknown, names: string[]) => cols[names[0]] ?? null,
    (_s: unknown, _c: number, e: typeof edits) => { edits.push(...e); return e.length; },
    { log: () => {} },
    { DATA_START_ROW: 2 },
  );
  fn();
  return edits;
}

const NEW_ASSET = "[26.10]F_V_P바치_인지_바치케출시_바이럴형_맛잘알권위_main.릴스_대세감파급력.AI먹방.떵개ai아닌거확실함.X_파인트__261030_빙과_박채현";
const OLD_ASSET = "[26.06]F_V_JD망_바이럴_쫀득바출시_바이럴형_썰풀기형_var3.릴스_검.온라인파묘.X_2P_이재원_260610_빙과_유영현";

test("🚨 새 형식 + 해시태그 없는 문장 캡션 → 소재명 캡션으로 바꾼다(실제 5159행)", () => {
  const e = runFill([{ asset: NEW_ASSET, caption: "이게 AI가 아니라고???", type: V }]);
  assert.deepEqual(e, [{ row: 2, value: "대세감파급력.AI먹방.떵개ai아닌거확실함" }]);
});

test("옛 형식 + 해시태그 없는 문장 캡션 → 그대로 보존(2026-08-24 정책 유지)", () => {
  assert.deepEqual(runFill([{ asset: OLD_ASSET, caption: "유행빵의 원가, 알고 나면 놀라는 이유", type: V }]), []);
});

test("옛 형식 + 해시태그 캡션 → 지금처럼 교체", () => {
  assert.deepEqual(runFill([{ asset: OLD_ASSET, caption: "유행빵 #먹방 #간식", type: V }]), [{ row: 2, value: "검.온라인파묘" }]);
});

test("이미 소재명 캡션이면 다시 쓰지 않는다", () => {
  assert.deepEqual(runFill([{ asset: NEW_ASSET, caption: "대세감파급력.AI먹방.떵개ai아닌거확실함", type: V }]), []);
});

// ── 자모로 쪼개진 소재명(NFD, 맥 파일명) — 2026-11-06 사용자 지적 ──
// 5138~5144·5156~5158·5237~5243·5287~5291(22행) 소재명이 NFD로 붙여넣어져 "파인트"·"릴스"가
// 글자로 안 맞았다 → 캡션을 못 뽑고 게시물 캡션("진짜 스타성 ㄹㅈㄷ임…")이 남았다.
// 아래 소재명은 실제 5138행 값을 그대로 NFD로 만든 것(시트 원본이 이 형태).
const NFD_ASSET = "[26.10]F_V_P바치_인지_바치케출시_바이럴형_맛잘알권위_var3.릴스_떵개파급력.유행어강조.떡잎부터남다른스타성.X_파인트__261030_빙과_박채현".normalize("NFD");

test("🚨 자모로 쪼개진(NFD) 새 형식 소재명도 캡션을 뽑고, 결과는 보통 한글(NFC)", () => {
  assert.notEqual(NFD_ASSET, NFD_ASSET.normalize("NFC"), "테스트 전제: 원본이 NFD");
  const got = cap(NFD_ASSET, V);
  assert.equal(got, "떵개파급력.유행어강조.떡잎부터남다른스타성");
  assert.equal(got, got.normalize("NFC"));
});

test("🚨 NFD 소재명 + 게시물 문장 캡션 → 소재명 캡션으로 바꾼다(실제 5138행)", () => {
  assert.deepEqual(
    runFill([{ asset: NFD_ASSET, caption: "진짜 스타성 ㄹㅈㄷ임ㅋㅋㅋㅋㅋ", type: V }]),
    [{ row: 2, value: "떵개파급력.유행어강조.떡잎부터남다른스타성" }],
  );
});

test("NFD 옛 형식 문장 캡션은 여전히 보존(정책 그대로)", () => {
  assert.deepEqual(runFill([{ asset: OLD_ASSET.normalize("NFD"), caption: "유행빵의 원가, 알고 나면 놀라는 이유", type: V }]), []);
});

// ── 워치독 전제(scripts/viral_caption_watchdog.py): 뽑은 캡션은 언제나 소재명(NFC)의 연속된 일부 ──
// 워치독은 파서를 다시 구현하지 않고 "캡션이 소재명 안에 있나"만 본다. 이 전제가 깨지면(예: 캡션 변환 규칙 추가)
// 워치독이 정상 행을 오탐한다 → 규칙을 바꿀 땐 워치독도 같이 고칠 것.
test("🚨 바이럴 캡션 파생값은 항상 소재명(NFC)의 부분 문자열이다(워치독 전제)", () => {
  const assets = [
    NEW_ASSET, OLD_ASSET, NFD_ASSET,
    "[26.10]F_V_JD복_인지_복쫀바출시_유명인활용형__main.렉카_소혜.여돌냉장고에이런거들어있어도되는거예요.흰.안예빈.X_스틱바__261029_빙과_이채윤",
    "F_V_P혼_바이럴_말차재입고_바이럴형_커뮤니티_var3.렉카_성분비교.제로가아님.X_스틱바P_손유곤_260818_빙과_유영현",
    "[26.07]F_V_JD멜_바이럴_쫀득바출시_바이럴형_렉카형_var3.렉카_슈기.먹방여캠1황.디자인1.X_2P_김바다_260721_빙과_최재헌",
    "[26.09]F_I_JD복_바이럴_상시_바이럴형_콘T기획_.배너_지젤.선망성.지젤-10k가능했던이유.__함주현_260907_빙과_함주현",
  ];
  let derived = 0;
  for (const a of assets) {
    for (const type of [V, "바이럴 (배너)"]) {
      const c = cap(a, type);
      if (!c) continue;
      derived++;
      assert.ok(a.normalize("NFC").includes(c), `${c} ⊄ ${a}`);
    }
  }
  assert.ok(derived >= 6, "파생된 표본이 너무 적으면 이 테스트가 무력화된 것");
});

// ── 2026-12-02 사용자: ".X_스틱바가 떼어지게 캡션을 읽어줘" (파일명 생성기 규칙 기준) ──
//   생성기 형식: `…_<지면>_<상세연출>.<프로젝트>_<팀>__<집행일>_<본부>_<마케터>`.
//   배너는 팀 칸을 안 빼서 캡션 끝에 `.X_스틱바`가 붙었다(DB 62행). 마지막 점 칸(프로젝트)도 캡션이 아니다.
const B = "바이럴 (배너)";

test("🚨 새 형식 배너: 캡션 끝 `.X_스틱바`를 뗀다(실제 12-01 크봉 배너)", () => {
  assert.equal(
    cap("[26.12]F_I_BB초_바이럴_크봉출시___.배너_꾸덕.마틸다케이크.파리디저트따라잡는듯한한국편의점근황ㄷㄷ.X_스틱바__261201_빙과_오형선", B),
    "꾸덕.마틸다케이크.파리디저트따라잡는듯한한국편의점근황ㄷㄷ",
  );
  assert.equal(
    cap("[26.12]F_I_BB말_바이럴_크봉출시___.배너_유명제품.초코나무숲.보름 만에 100만개팔린 아이스크림이갑자기 사라진 이유.X_스틱바__261201_빙과_오형선", B),
    "유명제품.초코나무숲.보름 만에 100만개팔린 아이스크림이갑자기 사라진 이유",
  );
});

test("새 형식 배너: 프로젝트 칸이 빈칸이어도(`…텍스트._스틱바`) 상세연출만 남긴다", () => {
  assert.equal(
    cap("[26.11]F_I_JD그사_바이럴___제철코어무화과_.배너_무화과다음으로뜨고있는과일.텍스트._스틱바__261113_빙과_김바다", B),
    "무화과다음으로뜨고있는과일.텍스트",
  );
});

test("새 형식 영상: 프로젝트가 X가 아니어도(요한PJ·(재)) 캡션에서 뗀다(파일명 생성기 실제 값)", () => {
  assert.equal(cap("[26.11]F_V_P바치_전환_떵개프로모션_신규BP_꼬기다BP_var4.릴스_타깃확대.요한PJ_파인트__261120_빙과_강유나_", V), "타깃확대");
  assert.equal(
    cap("[26.11]F_V_JD그사_전환_사쫀바출시_전화네고형_영통팬싸네고형_var4.릴스_(모델)원어스건희.(연)소혜.유주.승희.소유.효민.창섭.뭐가살쪄.(재)_스틱바__261127_빙과_최지원_황경원", V),
    "(모델)원어스건희.(연)소혜.유주.승희.소유.효민.창섭.뭐가살쪄",
  );
});

test("이미 `.X_스틱바`가 붙은 배너 캡션은 다음 채움 때 고친 캡션으로 바뀐다(새 형식은 항상 소재명 캡션)", () => {
  const asset = "[26.12]F_I_BB초_바이럴_크봉출시___.배너_찐한초코맛.누텔라.라고난리난CU간식ㅋㅋㅋㅋ.X_스틱바__261201_빙과_오형선";
  assert.deepEqual(
    runFill([{ asset, caption: "찐한초코맛.누텔라.라고난리난CU간식ㅋㅋㅋㅋ.X_스틱바", type: B }]),
    [{ row: 2, value: "찐한초코맛.누텔라.라고난리난CU간식ㅋㅋㅋㅋ" }],
  );
});

// ── 2026-12-02 사용자: "사람이 일부러 수정한 건 그냥 두고, 자동화로 입력된 것만 고치게" ──
//   onEdit(사람 편집에만 뜸)가 캡션을 고친 행의 링크를 기록 → 바이럴 캡션 자동 채움이 그 행을 건너뛴다.
const manualSrc = appsScript.slice(appsScript.indexOf("// 사람이 캡션 칸을 직접 고친 행(2026-12-02"), appsScript.indexOf("// 캡션 열만 수동 재적용할 때"));

function makeProps(initial: string[] = []) {
  const store: Record<string, string> = { MANUAL_CAPTION_KEYS_V1: JSON.stringify(initial) };
  return {
    store,
    PropertiesService: { getScriptProperties: () => ({ getProperty: (k: string) => store[k] ?? null, setProperty: (k: string, v: string) => { store[k] = v; } }) },
  };
}
const keyOf = (u: string) => (u.match(/\/p\/([A-Za-z0-9_-]+)/) || [])[1] ? "ig:" + u.match(/\/p\/([A-Za-z0-9_-]+)/)![1] : "";

function runFillWithUrls(rows: Array<{ url: string; asset: string; caption: string; type: string }>, manual: string[]) {
  const fillSrc = appsScript.slice(appsScript.indexOf("function isNewViralAssetFormat_("), appsScript.indexOf("// 캡션 열만 수동 재적용할 때"));
  const edits: Array<{ row: number; value: string }> = [];
  const cols: Record<string, number> = { 소재명: 5, 캡션: 13, 채널분류: 4, 게시물URL: 2 };
  const sheet = {
    getLastRow: () => 1 + rows.length,
    getRange: (_r: number, col: number) => ({
      getValues: () => rows.map((x) => [col === 5 ? x.asset : col === 13 ? x.caption : col === 2 ? x.url : x.type]),
    }),
  };
  const { PropertiesService } = makeProps(manual);
  const fn = new Function("getSheet_", "findHeaderCol_", "writeColumnRuns_", "Logger", "CONFIG", "PropertiesService", "linkKey_",
    `${src}\n${fillSrc}\nreturn fillCaptionFromAsset_;`)(
    () => sheet,
    (_s: unknown, names: string[]) => cols[names[0]] ?? null,
    (_s: unknown, _c: number, e: typeof edits) => { edits.push(...e); return e.length; },
    { log: () => {} },
    { DATA_START_ROW: 2 },
    PropertiesService,
    keyOf,
  );
  fn();
  return edits;
}

const AUTO_ASSET = "[26.12]F_I_BB초_바이럴_크봉출시___.배너_찐한초코맛.누텔라.라고난리난CU간식ㅋㅋㅋㅋ.X_스틱바__261201_빙과_오형선";

test("🚨 사람이 고친 캡션(onEdit 기록)은 자동 채움이 덮지 않는다", () => {
  const rows = [
    { url: "https://www.instagram.com/p/AAA111/", asset: AUTO_ASSET, caption: "누텔라 맛 CU 신상 (사람이 다듬음)", type: B },
    { url: "https://www.instagram.com/p/BBB222/", asset: AUTO_ASSET, caption: "찐한초코맛.누텔라.라고난리난CU간식ㅋㅋㅋㅋ.X_스틱바", type: B },
  ];
  assert.deepEqual(runFillWithUrls(rows, ["ig:AAA111"]), [{ row: 3, value: "찐한초코맛.누텔라.라고난리난CU간식ㅋㅋㅋㅋ" }]);
});

test("사람 편집 기록이 없으면 지금처럼 자동 값을 고친다", () => {
  const rows = [{ url: "https://www.instagram.com/p/AAA111/", asset: AUTO_ASSET, caption: "찐한초코맛.누텔라.라고난리난CU간식ㅋㅋㅋㅋ.X_스틱바", type: B }];
  assert.deepEqual(runFillWithUrls(rows, []), [{ row: 2, value: "찐한초코맛.누텔라.라고난리난CU간식ㅋㅋㅋㅋ" }]);
});

test("캡션 칸 편집을 기록하고, 비우면 기록에서 뺀다(그 뒤엔 다시 자동 채움)", () => {
  const props = makeProps(["ig:OLD000"]);
  let caption = "사람이 쓴 캡션";
  const sheet = {
    getRange: (_r: number, col: number) => ({ getValues: () => [[col === 2 ? "https://www.instagram.com/p/CCC333/" : caption]] }),
  };
  const record = new Function("findHeaderCol_", "buildFieldCols_", "linkKey_", "PropertiesService", "CONFIG",
    `${manualSrc}\nreturn recordManualCaptionEditOnEdit_;`)(
    (_s: unknown, names: string[]) => (names[0] === "캡션" ? 13 : null),
    () => ({ url: 2 }),
    keyOf,
    props.PropertiesService,
    { DATA_START_ROW: 2 },
  );
  const edit = (row: number, col: number, nr = 1, nc = 1) => ({ range: { getRow: () => row, getColumn: () => col, getNumRows: () => nr, getNumColumns: () => nc } });
  record(edit(10, 13), sheet);
  assert.deepEqual(JSON.parse(props.store.MANUAL_CAPTION_KEYS_V1), ["ig:OLD000", "ig:CCC333"]);
  record(edit(10, 5), sheet);  // 캡션 열이 아닌 편집은 무시
  assert.deepEqual(JSON.parse(props.store.MANUAL_CAPTION_KEYS_V1), ["ig:OLD000", "ig:CCC333"]);
  caption = "";
  record(edit(10, 13), sheet);
  assert.deepEqual(JSON.parse(props.store.MANUAL_CAPTION_KEYS_V1), ["ig:OLD000"]);
});

test("onEdit 처리기가 캡션 편집 기록을 부른다(실패해도 다른 검사는 계속)", () => {
  const body = appsScript.slice(appsScript.indexOf("function onStatusEdit_("), appsScript.indexOf("function onStatusEdit_(") + 4000);
  assert.match(body, /try \{\s*recordManualCaptionEditOnEdit_\(e, sheet\);/);
});

// ── 사람이 고친 캡션 목록을 서버로 올린다(2026-12-07: 캡션 워치독이 이 목록의 줄은 경고하지 않게) ──
test("🚨 캡션 채움 끝에 사람이 고친 목록을 통째로 서버에 올린다(빈 목록도)", () => {
  const fillSrc = appsScript.slice(appsScript.indexOf("function isNewViralAssetFormat_("), appsScript.indexOf("// 캡션 열만 수동 재적용할 때"));
  const sent: Array<{ url: string; body: { keys: string[]; source: string } }> = [];
  const run = (manual: string[], code = 200) => {
    const { PropertiesService } = makeProps(manual);
    const logs: string[] = [];
    const sheet = { getLastRow: () => 1 };
    const fn = new Function("getSheet_", "findHeaderCol_", "writeColumnRuns_", "Logger", "CONFIG", "PropertiesService", "linkKey_", "UrlFetchApp", "authHeaders_",
      `${src}\n${fillSrc}\nreturn fillCaptionFromAsset_;`)(
      () => ({ getLastRow: () => 2, getRange: () => ({ getValues: () => [["", "", ""]] }) }),
      (_s: unknown, names: string[]) => ({ 소재명: 5, 캡션: 13, 채널분류: 4, 게시물URL: 2 } as Record<string, number>)[names[0]] ?? null,
      () => 0,
      { log: (m: string) => logs.push(m) },
      { DATA_START_ROW: 2, MANUAL_CAPTION_KEYS_URL: "https://example.test/api/ops/manual-caption-keys" },
      PropertiesService,
      keyOf,
      { fetch: (url: string, opt: { payload: string }) => { sent.push({ url, body: JSON.parse(opt.payload) }); return { getResponseCode: () => code, getContentText: () => "{}" }; } },
      () => ({ Authorization: "Bearer x" }),
    );
    void sheet;
    return { ok: fn(), logs };
  };
  assert.equal(run(["ig:Dgcm75QIZai", "ig:DgclzMjH5i9"]).ok, true);
  assert.deepEqual(sent.at(-1), { url: "https://example.test/api/ops/manual-caption-keys", body: { keys: ["ig:Dgcm75QIZai", "ig:DgclzMjH5i9"], source: "fillCaptionFromAsset" } });
  run([]);
  assert.deepEqual(sent.at(-1)!.body.keys, []);
  // 서버가 실패해도 캡션 채움은 성공으로 끝나고 로그만 남긴다.
  const failed = run(["ig:A"], 500);
  assert.equal(failed.ok, true);
  assert.ok(failed.logs.some((l) => l.startsWith("manual_caption_keys_push_failed")));
});
