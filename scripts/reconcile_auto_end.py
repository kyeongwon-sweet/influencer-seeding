#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from supabase import create_client

from auto_end_rules import classify_auto_end, row_metric


PAGE = 1000
POST_SELECT = (
    "id,url,posted_at,account_name,company_name,project_name,product_name,"
    "channel_type,asset_name,content_summary,notes,ended_at,reach_count,created_at,manual_fields"
)
STAT_SELECT = "post_id,measured_at,play_count,reach_count,manual,created_at"


def kst_today() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=9)).date().isoformat()


def get_client():
    url = os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise SystemExit("SUPABASE_URL/NEXT_PUBLIC_SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required")
    return create_client(url, key)


def fetch_all(client, table: str, select: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    start = 0
    while True:
        res = client.table(table).select(select).order("id").range(start, start + PAGE - 1).execute()
        rows = res.data or []
        out.extend(rows)
        if len(rows) < PAGE:
            return out
        start += PAGE


def fetch_stats_for_posts(client, post_ids: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in range(0, len(post_ids), 100):
        chunk = post_ids[i:i + 100]
        start = 0
        while True:
            res = (
                client.table("post_daily_stats")
                .select(STAT_SELECT)
                .in_("post_id", chunk)
                .order("id")
                .range(start, start + PAGE - 1)
                .execute()
            )
            rows = res.data or []
            out.extend(rows)
            if len(rows) < PAGE:
                break
            start += PAGE
    return out


def chunked(values: list[str], size: int = 100):
    for i in range(0, len(values), size):
        yield values[i:i + size]


def collection_gate(target_date: str, fetch_runs=None) -> tuple[bool, str]:
    """예약 실행 게이트 — 판정일 '전날' 자정 수집이 끝났을 때만 종료를 적용한다.

    재발방지(2026-12-01): 이 작업은 GitHub 예약에만 기대 4~14시간씩 늦게 돌았다(12-01은 14:45 KST).
    그 사이 리포트가 오늘 종료일인 글을 '누락'으로 셌다. 이제 자정 수집이 끝나면 cron-daily-collect가
    이 작업을 바로 부르고(판정일=수집일+1), 예약 실행은 백업이다.
    그런데 예약이 수집보다 먼저 돌면 오늘 종료일 글의 마지막 날(=어제) 값을 수집 전에 끊는다.
    수집기는 ended_at이 있는 글을 날짜와 무관하게 건너뛰기 때문이다. 그래서 예약 실행은
    전날 수집 완료를 실제 실행 이력(daily_collect_report.collection_ran_for_date)으로 확인한 뒤에만 적용한다.
    ⚠️ 조회 실패·토큰 없음도 '적용 안 함'이다. 리포트 게이트(누락<중복)와 반대인 이유는 이렇다.
       여기서 잘못 적용하면 마지막 날 값이 영구히 빠진다. 건너뛰면 수집 직후 실행이나
       다음 자정 수집이 같은 종료일로 끝내 주므로 손해가 없다.
    """
    import daily_collect_report as dcr  # 게이트를 쓸 때만 불러온다(예약 실행 전용)

    prev_day = (datetime.fromisoformat(target_date).date() - timedelta(days=1)).isoformat()
    if fetch_runs is None:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        repo = os.environ.get("GITHUB_REPOSITORY")
        if not token or not repo:
            return False, f"[collect-gate] GH_TOKEN·GITHUB_REPOSITORY 없음 → {prev_day} 수집 완료를 확인할 수 없어 적용 보류"

        def fetch_runs(day: str):
            return dcr.fetch_collect_runs(repo, token, day)

    runs = fetch_runs(prev_day)
    if runs is None:
        return False, f"[collect-gate] {prev_day} 수집 이력 조회 실패 → 적용 보류(수집 직후 실행·다음 자정 수집이 처리)"
    if not dcr.collection_ran_for_date(runs, prev_day):
        return False, (f"[collect-gate] {prev_day} 자정 수집이 아직 안 끝남 → 적용 보류"
                       "(수집이 끝나면 cron-daily-collect가 이 작업을 다시 부른다)")
    return True, f"[collect-gate] {prev_day} 자정 수집 완료 확인 → 적용"


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile sponsored_posts.ended_at from the canonical auto-end rules.")
    parser.add_argument("--target-date", default=kst_today())
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--end-only",
        action="store_true",
        help="종료 대상만 적용하고 기존 ended_at은 절대 해제하지 않는다(일일 예약 안전 모드).",
    )
    parser.add_argument(
        "--require-collection",
        action="store_true",
        help="판정일 전날 자정 수집이 끝났을 때만 적용(예약 실행용). 아니면 DB를 읽지도 바꾸지도 않고 0으로 끝낸다.",
    )
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    if args.require_collection:
        ok, message = collection_gate(args.target_date)
        print(message)
        if not ok:
            return 0

    client = get_client()
    posts = fetch_all(client, "sponsored_posts", POST_SELECT)
    stats = fetch_stats_for_posts(client, [p["id"] for p in posts])

    max_metric_by_post: dict[str, int] = {}
    manual_tracked_ids: set[str] = set()
    for row in stats:
        metric = row_metric(row)
        pid = row["post_id"]
        if metric > max_metric_by_post.get(pid, 0):
            max_metric_by_post[pid] = metric
        if row.get("manual"):
            manual_tracked_ids.add(pid)

    classifications = []
    to_end: list[str] = []
    to_clear: list[str] = []
    keep_ended = 0
    keep_unended = 0

    for post in posts:
        decision = classify_auto_end(
            post,
            target_date=args.target_date,
            max_metric=max(max_metric_by_post.get(post["id"], 0), row_metric(post)),
            manual_tracked=(post["id"] in manual_tracked_ids),
        )
        current_ended = bool(post.get("ended_at"))
        desired_ended_at = args.target_date if decision.should_end else None
        if decision.should_end and not current_ended:
            action = "end"
            to_end.append(post["id"])
        elif not decision.should_end and current_ended and not args.end_only:
            action = "clear"
            to_clear.append(post["id"])
        elif current_ended:
            action = "keep_ended"
            keep_ended += 1
        else:
            action = "keep_unended"
            keep_unended += 1

        classifications.append({
            "id": post["id"],
            "url": post.get("url"),
            "account_name": post.get("account_name"),
            "company_name": post.get("company_name"),
            "project_name": post.get("project_name"),
            "product_name": post.get("product_name"),
            "channel_type": post.get("channel_type"),
            "posted_at": post.get("posted_at"),
            "current_ended_at": post.get("ended_at"),
            "desired_ended_at": desired_ended_at,
            "action": action,
            "reason": decision.reason,
            "age_days": decision.age_days,
            "threshold_days": decision.threshold_days,
            "max_metric": decision.metric,
            "content_summary": post.get("content_summary"),
        })

    summary = {
        "target_date": args.target_date,
        "apply": args.apply,
        "end_only": args.end_only,
        "total_posts": len(posts),
        "to_end": len(to_end),
        "to_clear": len(to_clear),
        "keep_ended": keep_ended,
        "keep_unended": keep_unended,
        "actions": dict(Counter(c["action"] for c in classifications)),
        "reasons": dict(Counter(c["reason"] for c in classifications)),
    }

    report = {
        "summary": summary,
        "to_end": [c for c in classifications if c["action"] == "end"],
        "to_clear": [c for c in classifications if c["action"] == "clear"],
        "keep_ended": [c for c in classifications if c["action"] == "keep_ended"],
        "keep_unended": [c for c in classifications if c["action"] == "keep_unended"],
    }

    out_path = Path(args.out) if args.out else Path("data/output") / f"auto-end-reconcile-{args.target_date}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.apply:
        for ids in chunked(to_end):
            client.table("sponsored_posts").update({"ended_at": args.target_date}).in_("id", ids).execute()
        for ids in chunked(to_clear):
            client.table("sponsored_posts").update({"ended_at": None}).in_("id", ids).execute()

        reread = []
        changed_ids = to_end + to_clear
        for ids in chunked(changed_ids):
            reread.extend(
                client.table("sponsored_posts")
                .select("id,ended_at")
                .in_("id", ids)
                .execute()
                .data or []
            )
        ended_map = {r["id"]: r.get("ended_at") for r in reread}
        end_failed = [pid for pid in to_end if str(ended_map.get(pid))[:10] != args.target_date]
        clear_failed = [pid for pid in to_clear if ended_map.get(pid) is not None]
        summary["readback"] = {
            "checked": len(changed_ids),
            "end_failed": len(end_failed),
            "clear_failed": len(clear_failed),
        }
        if end_failed or clear_failed:
            out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            raise SystemExit(f"readback failed: end_failed={len(end_failed)} clear_failed={len(clear_failed)}")

    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"report={out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
