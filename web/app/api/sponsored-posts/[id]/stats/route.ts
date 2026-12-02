import { auth } from "@clerk/nextjs/server";
import { isBannerChannel } from "@/app/monitoring/lib";
import { NextRequest, NextResponse } from "next/server";
import { getServerSupabase } from "@/lib/supabase-server";
import { isValidEntryDate, todayKST } from "@/lib/dateRule";
import { monotonicDashboardStats, type DashboardStatRow } from "@/lib/monitoring-bounded-stats";
import { hasManualSourceColumn } from "@/lib/manual-source";

type PostMeta = { channel_type: string | null; ended_at: string | null; posted_at?: string | null };

// GET /api/sponsored-posts/[id]/stats
// 메인 목록은 최근 이력만 받는다. 게시물 트렌드를 열 때만 해당 게시물의 전 이력을 lazy-load한다.
export async function GET(
  _req: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const { userId } = await auth();
  if (!userId) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });

  const { id } = await params;
  const supabase = getServerSupabase();
  const { data: post, error: postError } = await supabase
    .from("sponsored_posts")
    .select("posted_at")
    .eq("id", id)
    .single();
  if (postError || !post) return NextResponse.json({ error: postError?.message ?? "게시물을 찾을 수 없습니다." }, { status: 404 });

  const rows: DashboardStatRow[] = [];
  const PAGE = 1000;
  for (let from = 0; ; from += PAGE) {
    const { data, error } = await supabase
      .from("post_daily_stats")
      .select("post_id, measured_at, play_count, likes_count, comments_count, created_at, reach_count, manual, fb_play_count")
      .eq("post_id", id)
      .lt("measured_at", todayKST())
      .order("measured_at", { ascending: true })
      .order("id", { ascending: true })
      .range(from, from + PAGE - 1);
    if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    rows.push(...((data ?? []) as DashboardStatRow[]));
    if (!data || data.length < PAGE) break;
  }
  const postedAt = post.posted_at ? String(post.posted_at).slice(0, 10) : null;
  const visible = rows.filter((row) => !postedAt || String(row.measured_at).slice(0, 10) >= postedAt);
  return NextResponse.json({ all_stats: monotonicDashboardStats(visible) }, {
    headers: { "Cache-Control": "no-store" },
  });
}

// PATCH /api/sponsored-posts/[id]/stats
// post_daily_stats 수동 수정: play_count / likes_count / comments_count.
// measured_at 지정 시 그 측정일 행, 미지정/불일치 시 가장 최근 행으로 폴백(없으면 오늘 행 생성).
export async function PATCH(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { userId } = await auth();
  if (!userId) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });

  const { id } = await params;
  const body = await req.json().catch(() => null);
  if (!body) return NextResponse.json({ error: "잘못된 요청" }, { status: 400 });

  // 숫자 검증: "1,000" 같은 콤마 입력은 Number()가 NaN → 그대로 두면 조용히 null 저장(값 유실).
  // 콤마·공백은 허용(제거 후 파싱)하되, 그 외 비숫자·음수·비유한 값은 400으로 명시 거부.
  const toNum = (v: unknown) => {
    if (v === "" || v == null) return null;
    const n = Math.round(Number(typeof v === "string" ? v.replace(/[,\s]/g, "") : v));
    return Number.isFinite(n) && n >= 0 ? n : NaN;
  };
  const updates: Record<string, number | boolean | string | null> = {};
  for (const key of ["play_count", "likes_count", "comments_count"]) {
    if (key in body) {
      const n = toNum(body[key]);
      if (typeof n === "number" && Number.isNaN(n))
        return NextResponse.json({ error: `${key} 값이 올바른 숫자가 아닙니다: "${body[key]}"` }, { status: 400 });
      updates[key] = n;
    }
  }
  if ("manual" in body) {
    if (typeof body.manual !== "boolean")
      return NextResponse.json({ error: "manual 값은 true 또는 false여야 합니다." }, { status: 400 });
    updates.manual = body.manual;
  }
  if (Object.keys(updates).length === 0)
    return NextResponse.json({ error: "수정할 필드가 없습니다" }, { status: 400 });
  // 조회수를 직접 수정하면 그 (게시물·날짜) 행을 '수동수정'으로 표시 → 시트 동기화가 덮지 않고 보존.
  // 출처는 호출자가 명시할 때만 바꾼다. 복구 호출이 자동 실측을 수기값으로 위장하지 않으며,
  // 사람의 화면 편집은 클라이언트가 manual:true를 명시한다.

  const supabase = getServerSupabase();
  let postMeta: PostMeta | null = null;
  // 대시보드에서 사람이 고친 값은 출처 'dashboard' — 매일 자동 가져오기가 시트값으로 덮지 않는다(lib/manual-source.ts).
  //   manual:false(자동값으로 되돌림)면 출처를 비운다. 컬럼이 없으면(마이그레이션 전) 넣지 않는다.
  if ("manual" in updates && (await hasManualSourceColumn(supabase))) {
    updates.manual_source = updates.manual === true ? "dashboard" : null;
  }

  // 🔒 배너 초크포인트: 배너는 조회수(play_count)가 없고 도달수(reach_count)를 조회수처럼 합산(사용자 지시).
  //   어떤 경로로 들어오든 배너 게시물의 play_count 입력은 reach_count로 저장(play는 비움) → stats-import(d85fc9a)와 동일 규칙.
  //   이 라우트를 부르는 모든 호출자(대시보드 인라인 편집 등)가 자동으로 배너=도달수로 통일됨.
  if ("play_count" in updates) {
    const { data: post } = await supabase
      .from("sponsored_posts")
      .select("channel_type, ended_at, posted_at")
      .eq("id", id)
      .single();
    postMeta = (post ?? null) as PostMeta | null;
    if (isBannerChannel(post?.channel_type, (post as { posted_at?: string } | null)?.posted_at)) {
      updates.reach_count = updates.play_count;
      updates.play_count = null;
    }
  }
  if (body.measured_at != null && typeof body.measured_at !== "string") {
    return NextResponse.json({ error: "measured_at 값이 올바른 날짜가 아닙니다." }, { status: 400 });
  }
  let targetDate: string | null = typeof body.measured_at === "string" && body.measured_at.trim()
    ? body.measured_at.trim()
    : null;
  let targetExists = false;

  // 사람이 지정한 날짜는 그 날짜 자체가 정본이다. 행이 없으면 아래에서 정확히 그 날짜로 생성한다.
  // 예전처럼 최신행으로 폴백하면 소급 입력이 엉뚱한 날짜를 덮고, 이력이 전혀 없는 Sidecar는 오늘행으로 오귀속된다.
  if (targetDate) {
    if (!isValidEntryDate(targetDate)) {
      return NextResponse.json({ error: `measured_at 값이 올바르지 않습니다: "${targetDate}"` }, { status: 400 });
    }
    const { data: rows, error: targetError } = await supabase
      .from("post_daily_stats")
      .select("measured_at")
      .eq("post_id", id)
      .eq("measured_at", targetDate)
      .limit(1);
    if (targetError) return NextResponse.json({ error: targetError.message }, { status: 500 });
    targetExists = Boolean(rows && rows.length > 0);
  }

  if (!targetDate) {
    const { data: latest } = await supabase
      .from("post_daily_stats")
      .select("measured_at")
      .eq("post_id", id)
      .order("measured_at", { ascending: false })
      .limit(1)
      .single();
    if (!latest) {
      targetDate = todayKST();
      targetExists = false;
    } else {
      targetDate = latest.measured_at as string;
      targetExists = true;
    }
  }

  // 실제 갱신 + 갱신된 행 확인
  if (!postMeta) {
    const { data: post } = await supabase
      .from("sponsored_posts")
      .select("channel_type, ended_at, posted_at")
      .eq("id", id)
      .single();
    postMeta = (post ?? null) as PostMeta | null;
  }
  const endedAt = postMeta?.ended_at ? String(postMeta.ended_at).slice(0, 10) : null;
  const postedAt = postMeta?.posted_at ? String(postMeta.posted_at).slice(0, 10) : null;
  if (postedAt && targetDate < postedAt) {
    return NextResponse.json(
      { error: "posted_at 이전 날짜에는 조회수/도달수 값을 입력할 수 없습니다.", measured_at: targetDate, posted_at: postedAt },
      { status: 400 }
    );
  }
  if (endedAt && targetDate > endedAt) {
    return NextResponse.json(
      { error: "ended_at 이후 날짜에는 조회수/도달수 값을 입력할 수 없습니다.", measured_at: targetDate, ended_at: endedAt },
      { status: 400 }
    );
  }

  if (!targetExists) {
    const { error: insertError } = await supabase
      .from("post_daily_stats")
      .upsert({ post_id: id, measured_at: targetDate, ...updates }, { onConflict: "post_id,measured_at" });
    if (insertError) return NextResponse.json({ error: insertError.message }, { status: 500 });
    return NextResponse.json({ ok: true, measured_at: targetDate, created: true });
  }

  const { data: updated, error } = await supabase
    .from("post_daily_stats")
    .update(updates)
    .eq("post_id", id)
    .eq("measured_at", targetDate)
    .select("measured_at");

  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  if (!updated || updated.length === 0)
    return NextResponse.json({ error: "수정할 측정 데이터가 없습니다" }, { status: 404 });
  return NextResponse.json({ ok: true, measured_at: targetDate });
}
