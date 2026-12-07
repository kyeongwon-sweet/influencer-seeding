import { NextRequest, NextResponse } from "next/server";
import { checkCronAuth } from "@/lib/cron-auth";
import {
  MANUAL_CAPTION_KEYS_MARKER,
  parseManualCaptionKeysInput,
} from "@/lib/manual-caption-keys";
import { getServerSupabase } from "@/lib/supabase-server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

// 같은 jobs 테이블의 운영 마커 방식(automation-heartbeat와 동일). 목록은 1행만 두고 매번 통째로 바꾼다.
const JOB_TYPE = "monitoring";

function unauthorized() {
  return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
}

async function latestMarker() {
  return getServerSupabase()
    .from("jobs")
    .select("id, payload, updated_at")
    .eq("type", JOB_TYPE)
    .contains("payload", { ops_marker: MANUAL_CAPTION_KEYS_MARKER })
    .order("updated_at", { ascending: false })
    .limit(1)
    .maybeSingle();
}

// 연동 시트 캡션 채움(fillCaptionFromAsset_)이 매일 아침 호출: 사람이 고친 캡션의 링크 키 목록 전체.
export async function POST(req: NextRequest) {
  if (checkCronAuth(req) !== "ok") return unauthorized();

  let input;
  try {
    input = parseManualCaptionKeysInput(await req.json());
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : String(error) },
      { status: 400 },
    );
  }

  const payload = {
    ops_marker: MANUAL_CAPTION_KEYS_MARKER,
    keys: input.keys,
    count: input.keys.length,
    source: input.source,
    pushed_at: new Date().toISOString(),
  };
  const existing = await latestMarker();
  if (existing.error) {
    console.error("[manual-caption-keys] lookup failed", existing.error.message);
    return NextResponse.json({ error: "lookup failed" }, { status: 500 });
  }
  const supabase = getServerSupabase();
  const mutation = existing.data?.id
    ? supabase.from("jobs").update({ payload, status: "done", error: null }).eq("id", existing.data.id)
    : supabase.from("jobs").insert({ type: JOB_TYPE, status: "done", payload });
  const { data, error } = await mutation.select("id, updated_at").single();
  if (error) {
    console.error("[manual-caption-keys] write failed", error.message);
    return NextResponse.json({ error: "write failed" }, { status: 500 });
  }
  return NextResponse.json({ ok: true, count: input.keys.length, updated_at: data.updated_at });
}

// 확인용: 마지막으로 받은 목록의 건수·시각.
export async function GET(req: NextRequest) {
  if (checkCronAuth(req) !== "ok") return unauthorized();
  const { data, error } = await latestMarker();
  if (error) return NextResponse.json({ error: "lookup failed" }, { status: 500 });
  if (!data) return NextResponse.json({ ok: true, marker: null });
  const payload = (data.payload ?? {}) as { count?: number; source?: string; pushed_at?: string };
  return NextResponse.json({
    ok: true,
    marker: { count: payload.count ?? 0, source: payload.source ?? null, pushed_at: payload.pushed_at ?? null, updated_at: data.updated_at },
  });
}
