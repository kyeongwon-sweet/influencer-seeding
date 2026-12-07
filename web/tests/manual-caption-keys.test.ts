import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  MANUAL_CAPTION_KEYS_MARKER,
  parseManualCaptionKeysInput,
} from "../lib/manual-caption-keys.ts";

const route = readFileSync(new URL("../app/api/ops/manual-caption-keys/route.ts", import.meta.url), "utf8");
const middleware = readFileSync(new URL("../middleware.ts", import.meta.url), "utf8");
const appsScript = readFileSync(new URL("../../Combined_Sheet_AppsScript.gs", import.meta.url), "utf8");
const watchdog = readFileSync(new URL("../../scripts/viral_caption_watchdog.py", import.meta.url), "utf8");

test("사람이 고친 캡션 목록: 키를 다듬고 중복을 뺀다(빈 목록 허용)", () => {
  assert.deepEqual(parseManualCaptionKeysInput({ keys: [" ig:A ", "ig:A", "tt:123"], source: "fillCaptionFromAsset" }),
    { keys: ["ig:A", "tt:123"], source: "fillCaptionFromAsset" });
  assert.deepEqual(parseManualCaptionKeysInput({ keys: [], source: "x" }).keys, []);
});

test("사람이 고친 캡션 목록: 잘못된 입력은 거부한다", () => {
  assert.throws(() => parseManualCaptionKeysInput(null));
  assert.throws(() => parseManualCaptionKeysInput({ keys: "ig:A", source: "x" }));
  assert.throws(() => parseManualCaptionKeysInput({ keys: [1], source: "x" }));
  assert.throws(() => parseManualCaptionKeysInput({ keys: ["ig A"], source: "x" }));
  assert.throws(() => parseManualCaptionKeysInput({ keys: ["ig:A"], source: "" }));
  assert.throws(() => parseManualCaptionKeysInput({ keys: Array.from({ length: 1001 }, (_, i) => `ig:${i}`), source: "x" }));
});

test("세 곳이 같은 마커·주소를 쓴다(라우트·Apps Script·워치독) + 인증 + 공개 경로", () => {
  assert.equal(MANUAL_CAPTION_KEYS_MARKER, "apps-script-manual-caption-keys");
  assert.match(watchdog, /MANUAL_KEYS_MARKER = "apps-script-manual-caption-keys"/);
  assert.match(watchdog, /"type": "eq\.monitoring"/);
  assert.match(route, /const JOB_TYPE = "monitoring"/);
  assert.match(route, /checkCronAuth\(req\) !== "ok"/);
  assert.doesNotMatch(route, /export (?:const|function|async function) (?!GET|POST|dynamic|runtime)/);
  assert.match(middleware, /\/api\/ops\/manual-caption-keys\(\.\*\)/);
  assert.match(appsScript, /MANUAL_CAPTION_KEYS_URL: "https:\/\/influencer-seeding-mu\.vercel\.app\/api\/ops\/manual-caption-keys"/);
});
