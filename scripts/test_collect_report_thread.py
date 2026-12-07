# 인지봇 수집 알림 = '자정 수집' 보고 스레드의 댓글 — 행동 계약 (2026-10-19 추가).
#
# 🚨 발단: 10-19 09:16 '수집 사각 감지'가 채널에 새 글로 올라왔다("이런 오류 스레드 댓글로 달기로 했잖아").
#    최서은 요청: "인지봇 수집 보고도 스레드 형식 + 담당자 태그로"(손익트래커봇처럼 제목 한 줄 + 댓글).

from pathlib import Path

import collect_report_thread as crt

TODAY = "2026-10-19"
REPORT = {"ts": "1792360569.469709", "text": "📊 자정 수집 성공 알림 (2026-10-19)"}


class FakeSlack:
    def __init__(self, histories):
        self.histories = list(histories)   # conversations.history 를 부를 때마다 하나씩
        self.posts = []

    def __call__(self, method, payload):
        if method == "conversations.history":
            msgs = self.histories.pop(0) if len(self.histories) > 1 else self.histories[0]
            return {"ok": True, "messages": msgs}
        self.posts.append(payload)
        return {"ok": True, "ts": "9.9"}


def test_사고재현_오늘_보고가_있으면_그_스레드의_댓글로_단다():
    api = FakeSlack([[REPORT]])
    r = crt.post_to_report_thread(api, "C0B659HEYDV", "🚨 수집 사각 감지 8건", TODAY)
    assert r["where"] == "thread"
    assert api.posts == [{"channel": "C0B659HEYDV", "thread_ts": REPORT["ts"], "text": "🚨 수집 사각 감지 8건"}]


def test_다른_날_보고나_남의_스레드_댓글은_부모로_쓰지_않는다():
    msgs = [
        {"ts": "1.1", "text": "📊 자정 수집 성공 알림 (2026-10-18)"},
        {"ts": "2.2", "thread_ts": "1.0", "text": "자정 수집 성공 알림 (2026-10-19) 언급한 댓글"},
    ]
    assert crt.find_report_ts(msgs, TODAY) is None
    assert crt.find_report_ts(msgs + [REPORT], TODAY) == REPORT["ts"]


def test_보고가_늦으면_기다렸다가_스레드에_단다():
    slept = []
    api = FakeSlack([[], [], [REPORT]])
    r = crt.post_to_report_thread(api, "C", "x", TODAY, wait_seconds=600, poll_seconds=60, sleep=slept.append)
    assert r["where"] == "thread" and len(slept) == 2


def test_끝내_보고가_없으면_채널에_바로_올린다_경보유실_금지():
    api = FakeSlack([[]])
    r = crt.post_to_report_thread(api, "C", "🚨 경보", TODAY, wait_seconds=0)
    assert r["where"] == "channel"
    assert "thread_ts" not in api.posts[0]
    assert "자정 수집 보고가 아직 없어" in api.posts[0]["text"] and "🚨 경보" in api.posts[0]["text"]


# 2026-12-07 팀 결정: 인지봇 태그 = 오형선 · 권예원(제품 무관), CC로 황경원.
#   이재원 "저/바다님은 삭제해주시고 형선님 추가만(형선+예원)" + 퇴사자 제외.
OH, KWON, HWANG = "U06BY11D03B", "U0C7QDL5GHF", "U0B2Y0ZC8QZ"  # 오형선, 권예원, 황경원(CC)
TEAM = [OH, KWON]


def test_담당자는_제품과_무관하게_오형선_권예원():
    assert crt.assignees_for(["P말", "P바치", "P혼"], {}) == TEAM
    assert crt.assignees_for(["JD혼", "JD멜"], {}) == TEAM
    assert crt.assignees_for(["P망", "JD복"], {}) == TEAM      # 섞여도 중복 없이 두 명


def test_제품을_모르거나_글과_무관한_알림도_같은_두_명():
    assert crt.assignees_for(None, {}) == TEAM                 # exportStats 같은 시스템 알림
    assert crt.assignees_for(["P말", None], {}) == TEAM
    assert crt.assignees_for(["DB딸"], {}) == TEAM             # 표에 없는 제품군


def test_빠진_사람은_어떤_경로로도_태그되지_않는다():
    gone = {"U09RCJ1B9ML", "U0C0W2V4X4G", "U08S4MCC4HY"}  # 이재원, 김보나(퇴사), 김바다
    for products in (None, ["P말"], ["JD혼"], ["P망", "JD복"], ["DB딸"]):
        text = crt.mention_prefix({}, products)
        assert not any(u in text for u in gone), text


def test_담당_태그_뒤에_CC로_황경원():
    assert crt.mention_prefix({}, ["JD혼"]) == "<@U06BY11D03B> <@U0C7QDL5GHF> CC. <@U0B2Y0ZC8QZ> "
    assert crt.mention_prefix({}, None) == "<@U06BY11D03B> <@U0C7QDL5GHF> CC. <@U0B2Y0ZC8QZ> "


def test_변수로_전체를_덮어쓸_수_있다():
    assert crt.assignees_for(["P말"], {"COLLECT_ALERT_ASSIGNEES": "UA, UB"}) == ["UA", "UB"]
    assert crt.mention_prefix({"COLLECT_ALERT_ASSIGNEES": "UA, UB"}, ["P말"]) == "<@UA> <@UB> CC. <@U0B2Y0ZC8QZ> "
    # 덮어쓴 목록에 황경원이 이미 있으면 CC로 또 붙이지 않는다
    assert crt.mention_prefix({"COLLECT_ALERT_ASSIGNEES": "UA,U0B2Y0ZC8QZ"}, None) == "<@UA> <@U0B2Y0ZC8QZ> "


def test_보고_제목은_중복판정_열쇠를_유지한다():
    # 2026-10-20 사용자 지정 양식(굵은 제목 + 다음 줄 '확인 필요 N건')
    t = crt.report_title("성공", TODAY)
    assert t == ":bar_chart: *자정 수집 성공 알림* (2026-10-19)"
    assert crt.is_report_message(t, TODAY)
    t2 = crt.report_title("성공", TODAY, attention=3)
    assert t2 == ":bar_chart: *자정 수집 성공 알림* (2026-10-19)\n — 확인 필요 3건"
    assert crt.is_report_message(t2, TODAY)
    # 굵게·줄바꿈이 들어가도 스레드 찾기가 그대로 된다
    assert crt.find_report_ts([{"ts": "1.1", "text": t2}], TODAY) == "1.1"


def test_소스계약_세_알림이_스레드_경로를_쓴다():
    here = Path(__file__).resolve().parent
    daily = (here / "daily_collect_report.py").read_text(encoding="utf-8")
    assert 'post({"channel": CHANNEL, "text": title})' in daily, "채널엔 제목 한 줄만"
    assert '"thread_ts": r1["ts"], "text": summary' in daily, "요약은 댓글로"
    for name in ("view_tracking_watchdog.py", "exportstats_watchdog.py"):
        src = (here / name).read_text(encoding="utf-8")
        assert "post_to_report_thread(" in src, f"{name}: 보고 스레드 댓글로 달아야 한다"
        assert "chat.postMessage" not in src, f"{name}: 채널 직접 게시 경로가 남아 있으면 안 된다"
    wf = here.parent / ".github" / "workflows"
    assert 'REPORT_THREAD_WAIT_SECONDS: "1800"' in (wf / "view-tracking-watchdog.yml").read_text(encoding="utf-8")
    assert "REPORT_THREAD_WAIT_SECONDS" in (wf / "exportstats-watchdog.yml").read_text(encoding="utf-8")


# 2026-12-02 사고 재현: 04:46 경보가 보고보다 먼저 와서 채널에 안내문과 함께 올라갔다.
#   예전 판정이 이 안내문을 오늘 보고로 오인 → 09:33 보고가 '이미 있음'으로 통째로 생략,
#   04:53 경보도 안내문 밑에 달렸다. 첫 줄에 '자정 수집'과 '(오늘)'이 함께 있었다는 점에 주의.
DAY_1202 = "2026-12-02"
NOTE_1202 = (
    "ℹ️ 오늘(2026-12-02) 자정 수집 보고가 아직 없어 채널에 바로 올립니다.\n"
    "<@U09RCJ1B9ML> <@U0C0W2V4X4G> :rotating_light: *exportStats 미실행/미완료 의심* — "
    "연동 시트 T-1(2026-12-01) 조회수 열이 안 채워졌을 수 있음"
)


def test_사고재현_1202_경보_안내문은_오늘_보고가_아니다():
    assert not crt.is_report_message(NOTE_1202, DAY_1202)
    assert crt.find_report_ts([{"ts": "1796154375.290119", "text": NOTE_1202}], DAY_1202) is None
    real = crt.report_title("성공", DAY_1202, attention=3)
    msgs = [{"ts": "1796154375.290119", "text": NOTE_1202}, {"ts": "1796159000.000100", "text": real}]
    assert crt.find_report_ts(msgs, DAY_1202) == "1796159000.000100", "진짜 보고 제목만 부모로 잡아야 한다"


def test_보고는_제목_형식으로만_인정한다():
    assert crt.is_report_message(crt.report_title("성공", DAY_1202), DAY_1202)
    assert crt.is_report_message(crt.report_title("실패", DAY_1202, attention=2), DAY_1202)
    assert crt.is_report_message("📊 자정 수집 성공 알림 (2026-12-02)", DAY_1202), "예전 양식도 인정"
    assert not crt.is_report_message(crt.report_title("성공", "2026-12-01"), DAY_1202), "다른 날 보고"
    assert not crt.is_report_message("메모: 자정 수집 성공 알림 (2026-12-02) 참고", DAY_1202)
    assert not crt.is_report_message("📊 일일 증분 알림 (2026-12-02)", DAY_1202), "다른 리포트"
    assert not crt.is_report_message("", DAY_1202) and not crt.is_report_message(None, DAY_1202)


def test_안내문에는_날짜_괄호를_넣지_않는다():
    api = FakeSlack([[]])
    crt.post_to_report_thread(api, "C", "🚨 경보", DAY_1202, wait_seconds=0)
    text = api.posts[0]["text"]
    assert "(%s)" % DAY_1202 not in text, "안내문 날짜가 판정에 새면 그날 보고가 막힌다"
    assert not crt.is_report_message(text, DAY_1202)


def test_소스계약_보고_중복판정은_스레드_찾기와_같은_함수를_쓴다():
    daily = (Path(__file__).resolve().parent / "daily_collect_report.py").read_text(encoding="utf-8")
    assert 'find_report_ts(hist.get("messages") or [], today)' in daily
    assert '("자정 수집" in (m.get("text") or ""))' not in daily, "본문 부분문자열 판정이 되살아났다"
