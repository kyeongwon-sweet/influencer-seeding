"""자동종료 예약 실행 게이트(collection_gate) 계약 — 2026-12-02 재발방지.

12-01: 종료 작업(auto-end-reconcile)이 GitHub 예약 지연으로 14:45 KST에야 돌았다.
그 사이 리포트가 오늘 종료일인 글 7건을 '자동종료 누락'으로 셌다(헛알림의 뿌리).
이제 자정 수집이 끝나면 cron-daily-collect가 종료 작업을 바로 부르고, 04:17 예약은 백업이다.
백업이 수집보다 먼저 돌면 오늘 종료일 글의 마지막 날 값을 끊는다. 수집기는 ended_at이 있는 글을
건너뛰기 때문이다. 그래서 예약 실행은 전날 수집 완료를 확인한 뒤에만 적용한다.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:  # CI는 requirements.txt로 설치한다. 로컬에 없으면 import만 통과시키는 대역을 쓴다(DB는 안 쓴다).
    import supabase  # noqa: F401
except ImportError:  # pragma: no cover
    sys.modules["supabase"] = types.SimpleNamespace(create_client=lambda *a, **k: None)

import daily_collect_report as dcr  # noqa: E402
import reconcile_auto_end as rae  # noqa: E402

# KST 12-02 00:14 주 수집(=12-01 수집) — 실측 run 46676778464의 생성 시각
PRIMARY_FOR_1201 = "2026-12-01T15:14:53Z"


def _run(created_at_utc: str, complete: bool) -> dict:
    return {"created_at": created_at_utc, "collection_complete": complete}


def test_applies_only_after_previous_day_collection_completed():
    asked = []

    def fetch(day):
        asked.append(day)
        return [_run(PRIMARY_FOR_1201, True)]

    ok, message = rae.collection_gate("2026-12-02", fetch_runs=fetch)
    assert ok is True
    assert asked == ["2026-12-01"], "판정일 전날(마지막 날 값을 받아야 하는 날)의 수집을 봐야 한다"
    assert "완료 확인" in message


def test_holds_while_collection_is_running_or_failed():
    ok, message = rae.collection_gate("2026-12-02", fetch_runs=lambda day: [_run(PRIMARY_FOR_1201, False)])
    assert ok is False
    assert "아직 안 끝남" in message


def test_an_older_collection_does_not_count():
    # KST 12-01에 생성된 실행은 11-30 수집이다 — 12-02 판정의 근거가 될 수 없다.
    ok, _ = rae.collection_gate("2026-12-02", fetch_runs=lambda day: [_run("2026-11-30T15:15:51Z", True)])
    assert ok is False


def test_holds_when_history_lookup_fails():
    # 리포트 게이트(누락<중복)와 반대 — 잘못 적용하면 마지막 날 값이 영구히 빠진다.
    ok, message = rae.collection_gate("2026-12-02", fetch_runs=lambda day: None)
    assert ok is False
    assert "조회 실패" in message


def test_holds_without_github_token(monkeypatch):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    ok, message = rae.collection_gate("2026-12-02")
    assert ok is False
    assert "GH_TOKEN" in message


def test_reads_collection_history_for_the_previous_day(monkeypatch):
    seen = {}

    def fake_fetch(repo, token, day):
        seen.update(repo=repo, token=token, day=day)
        return [_run(PRIMARY_FOR_1201, True)]

    monkeypatch.setattr(dcr, "fetch_collect_runs", fake_fetch)
    monkeypatch.setenv("GH_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    ok, _ = rae.collection_gate("2026-12-02")
    assert ok is True
    assert seen == {"repo": "owner/repo", "token": "test-token", "day": "2026-12-01"}


def test_held_scheduled_run_never_touches_the_database(monkeypatch, capsys):
    monkeypatch.setattr(rae, "collection_gate", lambda target_date: (False, "[collect-gate] held"))

    def no_db():
        raise AssertionError("게이트가 보류했는데 DB에 접속했다")

    monkeypatch.setattr(rae, "get_client", no_db)
    monkeypatch.setattr(sys, "argv", [
        "reconcile_auto_end.py", "--target-date", "2026-12-02", "--apply", "--end-only", "--require-collection",
    ])
    assert rae.main() == 0
    assert "held" in capsys.readouterr().out


def test_gate_is_opt_in(monkeypatch):
    # 수집 직후 dispatch와 리포트 워치독 dry-run은 플래그 없이 부른다 → 게이트를 보지 않는다.
    asked = []
    monkeypatch.setattr(rae, "collection_gate", lambda target_date: asked.append(target_date) or (False, "x"))

    class ReachedDb(Exception):
        pass

    def reached_db():
        raise ReachedDb

    monkeypatch.setattr(rae, "get_client", reached_db)
    monkeypatch.setattr(sys, "argv", ["reconcile_auto_end.py", "--target-date", "2026-12-02", "--apply", "--end-only"])
    try:
        rae.main()
    except ReachedDb:
        pass
    else:  # pragma: no cover
        raise AssertionError("게이트 없이 부르면 바로 DB 단계로 가야 한다")
    assert asked == []
