import crypto from "crypto";

// 서비스 계정으로 Google Sheets API에 읽기 전용으로 접근한다.
// 의존성 추가 없이 Node crypto 로 RS256 JWT 를 서명해 access token 을 받는다.
// 필요한 환경변수:
//   GOOGLE_SA_CLIENT_EMAIL  - 서비스 계정 이메일
//   GOOGLE_SA_PRIVATE_KEY   - 서비스 계정 private key (PEM, \n 포함)

const TOKEN_URL = "https://oauth2.googleapis.com/token";
const READ_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly";

function base64url(input: Buffer | string): string {
  return Buffer.from(input)
    .toString("base64")
    .replace(/=/g, "")
    .replace(/\+/g, "-")
    .replace(/\//g, "_");
}

const _cached = new Map<string, { token: string; exp: number }>();

// Vercel 환경변수에 붙여넣을 때 따옴표 포함·줄바꿈 깨짐 등으로 PEM이 손상되는 경우가 많아,
// 어떤 형태로 들어와도 base64 본문만 추출해 표준 PKCS8 PEM으로 재구성한다.
export function normalizePrivateKey(raw: string): string {
  const body = raw
    .replace(/-----BEGIN [^-]+-----/g, "")
    .replace(/-----END [^-]+-----/g, "")
    .replace(/\\n/g, "")      // 리터럴 \n
    .replace(/[\s"']/g, "");  // 실제 공백/줄바꿈/따옴표
  const lines = body.match(/.{1,64}/g) ?? [];
  return `-----BEGIN PRIVATE KEY-----\n${lines.join("\n")}\n-----END PRIVATE KEY-----\n`;
}

async function getAccessToken(scope = READ_SCOPE): Promise<string> {
  const email = process.env.GOOGLE_SA_CLIENT_EMAIL;
  const rawKey = process.env.GOOGLE_SA_PRIVATE_KEY;
  if (!email || !rawKey) {
    throw new Error("GOOGLE_SA_CLIENT_EMAIL / GOOGLE_SA_PRIVATE_KEY 환경변수가 설정되지 않았습니다.");
  }
  const key = normalizePrivateKey(rawKey);

  const now = Math.floor(Date.now() / 1000);
  const cached = _cached.get(scope);
  if (cached && cached.exp - 60 > now) return cached.token;

  const header = base64url(JSON.stringify({ alg: "RS256", typ: "JWT" }));
  const claim = base64url(
    JSON.stringify({
      iss: email,
      scope,
      aud: TOKEN_URL,
      iat: now,
      exp: now + 3600,
    })
  );
  const signingInput = `${header}.${claim}`;
  const signer = crypto.createSign("RSA-SHA256");
  signer.update(signingInput);
  const signature = base64url(signer.sign(key));
  const assertion = `${signingInput}.${signature}`;

  const res = await fetch(TOKEN_URL, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
      assertion,
    }),
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`Google 토큰 발급 실패 (${res.status}): ${await res.text()}`);
  }
  const json = (await res.json()) as { access_token: string; expires_in: number };
  _cached.set(scope, { token: json.access_token, exp: now + json.expires_in });
  return json.access_token;
}

// gid(sheetId) 로 탭 제목을 찾는다.
async function getSheetTitleByGid(spreadsheetId: string, gid: number): Promise<string> {
  const token = await getAccessToken();
  const url = `https://sheets.googleapis.com/v4/spreadsheets/${spreadsheetId}?fields=sheets(properties(sheetId,title))`;
  const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  if (!res.ok) throw new Error(`스프레드시트 메타 조회 실패 (${res.status}): ${await res.text()}`);
  const json = (await res.json()) as { sheets: { properties: { sheetId: number; title: string } }[] };
  const sheet = json.sheets.find((s) => s.properties.sheetId === gid);
  if (!sheet) throw new Error(`gid=${gid} 탭을 찾을 수 없습니다.`);
  return sheet.properties.title;
}

// 지정한 탭의 셀 값을 2차원 배열로 가져온다. (UNFORMATTED_VALUE → 숫자는 number)
/**
 * 연동시트(gid=1937186871) 전체를 읽는 범위 — **행 상한 없음**.
 *
 * 🚨 2026-10-13: 이 시트를 읽는 경로들이 `A1:CZ3000`·`A1:ZZ5000`·`A1:CZ5000` 처럼 행·열 상한을 박아
 *    두었다. 시트가 5,001행·FH열(날짜열이 매일 1칸씩 늘어남)까지 자라면서, 매일 감사·배너 도달수
 *    동기화가 **최신 행부터 조용히** 빠지기 시작했다(에러 없이 '완료'). sheet-integrity 는 1,993행을
 *    통째로 못 보고 있었다. 최신 행이 가장 문제가 나기 쉬운 행이라 가장 나쁜 방향으로 잘렸다.
 * 행은 열린 범위(A1 표기 `A1:ZZ` = 마지막 데이터 행까지, 공식 표기 `A5:A` 와 같은 꼴)라 상한이 없다.
 * 열은 운영에서 매일 검증된 ZZ(702열)로 둔다 — 격자 밖 열까지 요청하는 더 넓은 범위는 검증된 적이
 * 없다. 날짜열이 하루 1칸씩 늘어 2026-10 기준 FH(164열)이므로 약 1년 반 여유이고, 소진 전에
 * formula-audit 가 `LINKED_SHEET_COLUMN_WARN` 을 넘으면 경고한다.
 */
export const LINKED_SHEET_FULL_RANGE = "A1:ZZ";
export const LINKED_SHEET_MAX_COLUMNS = 702;          // ZZ
export const LINKED_SHEET_COLUMN_WARN = 650;          // 소진 약 50일 전

/**
 * 탭 제목 + 셀 범위 → Sheets API A1 표기. 제목은 항상 작은따옴표로 감싸고 안의 '는 ''로 바꾼다.
 * 공백·쉼표·대괄호가 든 제목(예: `[세진, 지원]바이럴 정산`)을 그대로 붙이면 "Unable to parse range" 400이
 * 나서, 같은 응답에 묶인 연동시트 값까지 통째로 실패했다(2026-12-02 linked-sheet-values 502).
 */
export function a1RangeFor(title: string, a1Range: string): string {
  return `'${String(title).replace(/'/g, "''")}'!${a1Range}`;
}

export async function fetchSheetTabValues(
  spreadsheetId: string,
  gid: number,
  a1Range = "A1:AB200"
): Promise<(string | number | null)[][]> {
  const title = await getSheetTitleByGid(spreadsheetId, gid);
  const token = await getAccessToken();
  const range = encodeURIComponent(a1RangeFor(title, a1Range));
  const url = `https://sheets.googleapis.com/v4/spreadsheets/${spreadsheetId}/values/${range}?valueRenderOption=UNFORMATTED_VALUE&dateTimeRenderOption=FORMATTED_STRING`;
  const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  if (!res.ok) throw new Error(`시트 값 조회 실패 (${res.status}): ${await res.text()}`);
  const json = (await res.json()) as { values?: (string | number | null)[][] };
  return json.values ?? [];
}

// 지정한 탭의 수식 텍스트를 가져온다. 수식이 아닌 셀은 원래 값이 반환된다.
// 값 감사만으로는 `=\"\"` 스텁이나 숫자로 덮인 수식을 잡을 수 없으므로,
// formula-audit에서 H/I 수식 형태를 별도로 검증할 때 사용한다.
export async function fetchSheetTabFormulas(
  spreadsheetId: string,
  gid: number,
  a1Range = "A1:AB200"
): Promise<(string | number | boolean | null)[][]> {
  const title = await getSheetTitleByGid(spreadsheetId, gid);
  const token = await getAccessToken();
  const range = encodeURIComponent(a1RangeFor(title, a1Range));
  const url = `https://sheets.googleapis.com/v4/spreadsheets/${spreadsheetId}/values/${range}?valueRenderOption=FORMULA&dateTimeRenderOption=FORMATTED_STRING`;
  const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  if (!res.ok) throw new Error(`시트 수식 조회 실패 (${res.status}): ${await res.text()}`);
  const json = (await res.json()) as { values?: (string | number | boolean | null)[][] };
  return json.values ?? [];
}

// 스프레드시트의 모든 탭 제목 목록.
export async function getSheetTitles(spreadsheetId: string): Promise<string[]> {
  const token = await getAccessToken();
  const url = `https://sheets.googleapis.com/v4/spreadsheets/${spreadsheetId}?fields=sheets(properties(title))`;
  const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  if (!res.ok) throw new Error(`스프레드시트 메타 조회 실패 (${res.status}): ${await res.text()}`);
  const json = (await res.json()) as { sheets: { properties: { title: string } }[] };
  return json.sheets.map((s) => s.properties.title);
}

// 탭 '제목'으로 셀 값을 2차원 배열로 가져온다. (gid 대신 이름 사용)
export async function fetchSheetTabValuesByTitle(
  spreadsheetId: string,
  title: string,
  a1Range = "A1:AB200"
): Promise<(string | number | null)[][]> {
  const token = await getAccessToken();
  const range = encodeURIComponent(a1RangeFor(title, a1Range));
  const url = `https://sheets.googleapis.com/v4/spreadsheets/${spreadsheetId}/values/${range}?valueRenderOption=UNFORMATTED_VALUE&dateTimeRenderOption=FORMATTED_STRING`;
  const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  if (!res.ok) throw new Error(`시트 값 조회 실패 (${res.status}): ${await res.text()}`);
  const json = (await res.json()) as { values?: (string | number | null)[][] };
  return json.values ?? [];
}
