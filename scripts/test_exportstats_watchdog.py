"""exportstats_watchdog 회차 날짜 테스트 — 예약(11:30 KST)이 GitHub 지연으로 다음날 새벽에 도는 경우."""
from datetime import date, datetime

from exportstats_watchdog import KST, evaluate, round_date


def hb(run_date: str, status: str = "done") -> dict:
    return {"status": status, "payload": {"run_date": run_date, "source": "dailyAuto"}, "updated_at": "x"}


def test_on_time_run_uses_today():
    assert round_date(datetime(2026, 12, 1, 11, 30, tzinfo=KST)) == date(2026, 12, 1)


def test_late_run_after_midnight_counts_as_previous_round():
    # 2026-12-02 사고: 12-01 회차가 12-02 04:36 KST에 돌았다 → 12-01 기준(어제=11-30)으로 봐야 함
    assert round_date(datetime(2026, 12, 2, 4, 36, tzinfo=KST)) == date(2026, 12, 1)


def test_incident_heartbeat_is_ok_for_its_round():
    late = round_date(datetime(2026, 12, 2, 4, 36, tzinfo=KST))
    assert evaluate(hb("2026-11-30"), late)["status"] == "OK"


def test_real_miss_still_alerts():
    # 정시 회차인데 어제분이 안 올라왔으면 여전히 경보
    today = round_date(datetime(2026, 12, 2, 11, 30, tzinfo=KST))
    assert evaluate(hb("2026-11-30"), today)["status"] == "ALERT"
    assert evaluate(hb("2026-12-01", status="running"), today)["status"] == "ALERT"
