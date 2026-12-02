import { NextRequest, NextResponse } from "next/server";
import { checkCronAuth } from "@/lib/cron-auth";
import { fetchSheetTabValues, fetchSheetTabValuesByTitle, getSheetTitles, LINKED_SHEET_FULL_RANGE } from "@/lib/google-sheets";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const maxDuration = 300;

const SHEET_ID = "10WpAQU9TAsi3hRZ3ELvcQYj7Z228ILXfF6BUGz495Ak";
const SHEET_GID = 1937186871;
const SHEET_RANGE = LINKED_SHEET_FULL_RANGE;
const PRICING_GID = 1649102171;
const PRICING_RANGE = "A1:H500";
const COST_SOURCE_PREVIEWS = [
  { title: "[세진, 지원]바이럴 정산", range: "A1:AZ100" },
  { title: "[바이럴채널] 리스트업&부킹현황", range: "A1:AZ2000" },
  { title: "출시마케팅", range: "A1:AZ100" },
] as const;

async function handler(req: NextRequest) {
  if (checkCronAuth(req) !== "ok") {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  try {
    const [values, pricingValues, sheetTitles, costSourcePreviews] = await Promise.all([
      fetchSheetTabValues(SHEET_ID, SHEET_GID, SHEET_RANGE),
      fetchSheetTabValues(SHEET_ID, PRICING_GID, PRICING_RANGE),
      getSheetTitles(SHEET_ID),
      // 비용 원천 미리보기는 부가 정보 — 탭 이름이 바뀌거나 없어져도 연동시트 값 응답 전체를 실패시키지 않는다
      // (2026-12-02: 미리보기 탭 1개의 범위 오류로 이 라우트가 502 → 시트를 읽는 모든 자동 점검이 멈췄다).
      Promise.all(COST_SOURCE_PREVIEWS.map(async ({ title, range }) => {
        try {
          return { title, range, values: await fetchSheetTabValuesByTitle(SHEET_ID, title, range) };
        } catch (e) {
          return { title, range, values: null, error: (e instanceof Error ? e.message : String(e)).slice(0, 300) };
        }
      })),
    ]);
    return NextResponse.json(
      {
        ok: true,
        spreadsheet_id: SHEET_ID,
        gid: SHEET_GID,
        range: SHEET_RANGE,
        values,
        pricing_gid: PRICING_GID,
        pricing_range: PRICING_RANGE,
        pricing_values: pricingValues,
        sheet_titles: sheetTitles,
        cost_source_previews: costSourcePreviews,
      },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return NextResponse.json({ error: message }, { status: 502 });
  }
}

export async function GET(req: NextRequest) {
  return handler(req);
}

export async function POST(req: NextRequest) {
  return handler(req);
}
