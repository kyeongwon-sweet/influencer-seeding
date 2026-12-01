import json
import tempfile
from pathlib import Path

from daily_collect_report import (
    COLLECTION_COMPLETE_STEP,
    collection_completed_from_jobs,
    collection_ran_for_date,
    load_auto_end_watchdog,
)


def test_zero_backlog_is_healthy():
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "report.json"
        path.write_text(json.dumps({"summary": {"to_end": 0}, "to_end": []}), encoding="utf-8")
        result = load_auto_end_watchdog(path)
        assert result["ok"] is True
        assert result["count"] == 0


def test_overdue_posts_raise_actionable_alert():
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "report.json"
        path.write_text(json.dumps({"summary": {"to_end": 2}, "to_end": [{"url": "https://example.com/1"}]}), encoding="utf-8")
        result = load_auto_end_watchdog(path)
        assert result["ok"] is False
        assert result["count"] == 2
        assert "자동종료 누락 2건" in result["line"]


def _age_item(url, age, threshold):
    return {"url": url, "reason": f"age_after_{threshold}", "age_days": age, "threshold_days": threshold}


def _write_report(td, items):
    path = Path(td) / "report.json"
    path.write_text(json.dumps({"summary": {"to_end": len(items)}, "to_end": items}), encoding="utf-8")
    return path


def test_posts_ending_today_are_not_a_miss():
    """2026-12-01 회귀: 종료 작업보다 리포트가 먼저 돌아 오늘 종료일 7건(영상 15일째 6·피드 8일째 1)이 🚨 누락으로 잡혔다."""
    items = [_age_item(f"https://example.com/v{i}", 15, 14) for i in range(6)] + [_age_item("https://example.com/feed", 8, 7)]
    with tempfile.TemporaryDirectory() as td:
        result = load_auto_end_watchdog(_write_report(td, items))
    assert result["ok"] is True
    assert result["count"] == 0
    assert result["items"] == []
    assert result["ends_today"] == 7
    assert "자동종료 누락 0건" in result["line"]
    assert "🚨" not in result["line"]
    assert "오늘이 종료일인 7건" in result["line"]


def test_overdue_and_dateless_reasons_still_alert():
    """어제 이미 종료됐어야 할 글(16일째)·캡션 키워드처럼 날짜와 무관한 사유는 그대로 누락이다."""
    overdue = _age_item("https://example.com/overdue", 16, 14)
    caption = {"url": "https://example.com/caption", "reason": "caption_keyword", "age_days": None, "threshold_days": None}
    # 나이 정보가 붙어 있어도 나이 규칙(age_after_*)이 아닌 사유는 '오늘 종료'로 빼지 않는다.
    caption_aged = {"url": "https://example.com/caption-aged", "reason": "caption_keyword", "age_days": 15, "threshold_days": 14}
    today = _age_item("https://example.com/today", 15, 14)
    with tempfile.TemporaryDirectory() as td:
        result = load_auto_end_watchdog(_write_report(td, [overdue, today, caption, caption_aged]))
    assert result["ok"] is False
    assert result["count"] == 3
    assert [i["url"] for i in result["items"]] == [
        "https://example.com/overdue", "https://example.com/caption", "https://example.com/caption-aged"]
    assert result["ends_today"] == 1
    assert "자동종료 누락 3건" in result["line"]


def test_ends_today_needs_complete_age_fields():
    """나이 정보가 비거나 깨진 항목은 '오늘 종료'로 추정해 빼지 않는다(누락을 삼키지 않게)."""
    broken = [
        {"url": "a", "reason": "age_after_14", "age_days": None, "threshold_days": 14},
        {"url": "b", "reason": "age_after_14", "age_days": "x", "threshold_days": 14},
        {"url": "c", "reason": "age_after_14"},
    ]
    with tempfile.TemporaryDirectory() as td:
        result = load_auto_end_watchdog(_write_report(td, broken))
    assert result["count"] == 3
    assert result["ends_today"] == 0


def test_watchdog_failure_is_not_silent():
    result = load_auto_end_watchdog("missing.json", outcome="failure")
    assert result["ok"] is False
    assert result["count"] is None
    assert "검사 실패" in result["line"]


# ───────── 발송 게이트: 대상일 수집 완료 확인 (2026-08-28 사고 회귀) ─────────
# 사고: 리포트 09:33 발송 → 수집 09:35 시작·09:45 완료. "값 확보 24%·확인필요 319건"이
#       전부 오탐이었고, idempotency가 이후 슬롯을 스킵해 틀린 리포트가 최종본으로 고정됐다.
# 판정은 확보율 같은 곁가지가 아니라 '수집 워크플로가 대상일로 성공했는가'(실제 상태)로 한다.
# cron-daily-collect는 실행 시점 KST '어제'를 대상일로 쓰므로, 대상일 D의 수집은
# KST 날짜 D+1에 생성된 성공 실행이다.

def _run(created_at, conclusion="success", complete=True):
    return {"id": 1, "event": "schedule", "created_at": created_at,
            "conclusion": conclusion, "collection_complete": complete}


def test_gate_blocks_when_collection_has_not_run():
    """사고 재현: 08-28 08:38(리포트 슬롯)에 08-27 수집 성공 실행이 아직 없다."""
    runs = [_run("2026-08-25T21:55:00Z")]          # KST 08-26 06:55 → 대상일 08-25
    assert collection_ran_for_date(runs, "2026-08-27") is False


def test_gate_passes_on_normal_day():
    """정상일: 00:41 KST(=전일 15:41Z) 수집 성공 → 06:38 리포트 통과."""
    runs = [_run("2026-08-27T15:41:00Z")]          # KST 08-28 00:41 → 대상일 08-27
    assert collection_ran_for_date(runs, "2026-08-27") is True


def test_gate_passes_for_late_arriving_collection():
    """지연일: 09:35 KST(=00:35Z) 도착도 같은 KST 날짜이므로 대상일 08-27로 인정."""
    runs = [_run("2026-08-28T00:35:00Z")]          # KST 08-28 09:35 → 대상일 08-27
    assert collection_ran_for_date(runs, "2026-08-27") is True


def test_gate_ignores_failed_and_other_dates():
    runs = [
        _run("2026-08-28T00:35:00Z", "failure", complete=False),  # 대상일 맞지만 완료 마커 없음
        _run("2026-08-29T00:35:00Z"),              # 성공이지만 대상일 08-28
        _run("2026-08-27T00:35:00Z"),              # 성공이지만 대상일 08-26
    ]
    assert collection_ran_for_date(runs, "2026-08-27") is False


def test_green_run_without_completion_marker_is_not_enough():
    runs = [_run("2026-08-28T00:35:00Z", complete=False)]
    assert collection_ran_for_date(runs, "2026-08-27") is False


def test_completion_marker_rejects_api_only_and_status_test_runs():
    api_only_jobs = [{"name": "collect", "conclusion": "success", "steps": [
        {"name": "협찬 전체 수집 (IG+YT+틱톡+페북+스레드+트위터)", "conclusion": "skipped"},
        {"name": COLLECTION_COMPLETE_STEP, "conclusion": "skipped"},
    ]}]
    assert collection_completed_from_jobs(api_only_jobs, "workflow_dispatch") is False
    assert collection_completed_from_jobs(
        [{"name": "status-test", "conclusion": "success", "steps": []}],
        "workflow_dispatch",
    ) is False
    assert collection_completed_from_jobs(api_only_jobs, "workflow_dispatch", True) is False


def test_completion_marker_accepts_real_or_nothing_missing_runs():
    marked = [{"name": "collect", "conclusion": "success", "steps": [
        {"name": COLLECTION_COMPLETE_STEP, "conclusion": "success"},
    ]}]
    assert collection_completed_from_jobs(marked, "workflow_dispatch") is True
    assert collection_completed_from_jobs(marked, "workflow_dispatch", True) is True
    assert collection_completed_from_jobs(marked, "workflow_dispatch", True, None) is True
    # 마커 배포 전 예약 성공 이력 호환.
    assert collection_completed_from_jobs(
        [{"name": "collect", "conclusion": "success", "steps": []}], "schedule",
    ) is True
    assert collection_completed_from_jobs(
        [{"name": "collect", "conclusion": "success", "steps": []}],
        "schedule", False, None,
    ) is False


def test_workflow_emits_marker_and_dispatches_report_only_after_it():
    workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" /
                "cron-daily-collect.yml").read_text(encoding="utf-8")
    assert "name: Collection completion marker" in workflow
    assert "id: collection_complete" in workflow
    assert "github.event.inputs.api_only != 'true'" in workflow
    assert "github.event.inputs.metadata_only != 'true'" in workflow
    assert "steps.collection_complete.outcome == 'success'" in workflow


def test_gate_is_robust_to_bad_input():
    assert collection_ran_for_date([], "2026-08-27") is False
    assert collection_ran_for_date(None, "2026-08-27") is False
    assert collection_ran_for_date([_run("2026-08-28T00:35:00Z")], "not-a-date") is False
    assert collection_ran_for_date([{"conclusion": "success"}], "2026-08-27") is False
    assert collection_ran_for_date([_run("garbage")], "2026-08-27") is False


def test_kst_day_boundary_is_respected():
    """14:59Z = KST 23:59 같은 날 / 15:00Z = KST 00:00 다음 날 — 경계에서 대상일이 바뀐다."""
    assert collection_ran_for_date([_run("2026-08-28T14:59:00Z")], "2026-08-27") is True
    assert collection_ran_for_date([_run("2026-08-28T15:00:00Z")], "2026-08-27") is False
    assert collection_ran_for_date([_run("2026-08-28T15:00:00Z")], "2026-08-28") is True



if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("daily_collect_report tests passed (watchdog 6 + 수집게이트/마커 9)")


def _steps(check, decide, collector, marker):
    return [{"name": "collect", "conclusion": "success", "steps": [
        {"name": "Check today (KST) data", "conclusion": check},
        {"name": "Decide collect", "conclusion": decide},
        {"name": "협찬 전체 수집 (IG+YT+틱톡+페북+스레드+트위터)", "conclusion": collector},
        {"name": COLLECTION_COMPLETE_STEP, "conclusion": marker},
    ]}]


def test_marker_after_failed_precheck_is_not_completion():
    # 실측 run 40238166718(2026-10-26, Supabase 402): 점검 실패·판정/수집 skipped 인데 마커 success.
    # 이걸 완료로 봐서 리포트가 dispatch 됐고 '미수집 181건' 오보가 나갔다.
    bad = _steps("failure", "skipped", "skipped", "success")
    assert collection_completed_from_jobs(bad, "schedule", True) is False
    # 복구 run 40249230988: 점검·판정·수집 모두 success → 완료(진행 중 conclusion=None 이어도).
    good = _steps("success", "success", "success", "success")
    assert collection_completed_from_jobs(good, "workflow_dispatch", True, None) is True
    # 누락 0이라 의도적으로 건너뛴 정상일은 여전히 완료.
    nothing_missing = _steps("success", "success", "skipped", "success")
    assert collection_completed_from_jobs(nothing_missing, "schedule", True) is True


def test_workflow_marker_does_not_trust_empty_decide_output():
    # GitHub 조건식은 null == '0' 을 참으로 본다 → check·decide 실제 성공을 함께 요구해야 한다.
    workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" /
                "cron-daily-collect.yml").read_text(encoding="utf-8")
    block = workflow.split("id: collection_complete", 1)[1].split("run:", 1)[0]
    assert "steps.check.outcome == 'success'" in block
    assert "steps.decide.outcome == 'success'" in block
    # DB 불통이면 notify_status 도 못 도니, DB 없이 도는 사전점검 실패 알럿이 있어야 한다.
    assert "steps.check.outcome == 'failure'" in workflow
    assert "python precheck_failure_alert.py" in workflow
    assert 'tee "$RUNNER_TEMP/check.log"' in workflow
