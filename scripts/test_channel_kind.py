"""배너 판정 회귀 테스트 — 2026-08-18 매거진 경계 규칙."""
from __future__ import annotations

from channel_kind import (MAGAZINE_BANNER_FROM, free_cpv_label, free_reason,
                          is_banner_channel, is_free_by_design)


def test_name_contains_banner_is_always_banner():
    assert is_banner_channel("바이럴 (배너)")
    assert is_banner_channel("위성채널 (배너)", "2020-01-01")
    assert is_banner_channel("협찬 (파워채널/매거진 배너)", "2026-08-07")
    assert is_banner_channel("Viral Banner", "2020-01-01")


def test_magazine_before_cutoff_stays_view_metric():
    """🚨 기존 매거진 41건(최신 게시일 2026-06-30)은 조회수 실측 621행이 있다 — 배너로 뒤집지 않는다."""
    assert not is_banner_channel("협찬 (파워채널/매거진)", "2026-06-30")
    assert not is_banner_channel("협찬 (파워채널/매거진)", "2025-09-22")


def test_magazine_from_cutoff_is_banner():
    assert is_banner_channel("협찬 (파워채널/매거진)", MAGAZINE_BANNER_FROM)
    assert is_banner_channel("협찬 (파워채널/매거진)", "2026-09-01")


def test_magazine_without_posted_at_is_not_banner():
    """게시일을 모르면 경계 판정 불가 — 기존 동작(조회수)을 유지한다."""
    assert not is_banner_channel("협찬 (파워채널/매거진)")
    assert not is_banner_channel("협찬 (파워채널/매거진)", "")
    assert not is_banner_channel("협찬 (파워채널/매거진)", "2026-08")


def test_mukstar_is_reels_not_banner():
    """먹스타 = 릴스 → 조회수 지표. 경계일 이후라도 배너가 아니다."""
    assert not is_banner_channel("협찬 (파워채널/먹스타)", "2026-09-01")


def test_other_types_unchanged():
    for ct in ("바이럴 (영상)", "협찬 (인플루언서)", "위성채널", "온드미디어", "무상시딩 (영상)", None):
        assert not is_banner_channel(ct, "2026-09-01")


# ── is_free_by_design (cost=0 정상 판정) ─────────────────────────────────
def test_free_channels_are_free():
    for ct in ("온드미디어", "위성채널", "위성채널 (배너)", "무상시딩 (영상)"):
        assert is_free_by_design(ct)


def test_mirror_label_is_free_by_design():
    """🚨 미러링은 원본에 비용이 붙어 있어 복제분 0원이 정상 — '가격미매핑' 오탐 금지.
    (2026-09-07 오하루(틱톡/미러링) 사건. 실측 23건이 이 상태였다.)"""
    for name in ("오하루(틱톡/미러링)", "이나 (유튜브/미러링)", "foxzzal(스레드/미러링)",
                 "제주여행 (페이스북/미러링))", "이평(틱톡 미러링)"):
        assert is_free_by_design("협찬 (인플루언서)", name)
        assert is_free_by_design("바이럴 (배너)", name)


def test_service_label_is_free_by_design():
    """유상계약에 서비스로 얹은 추가 게시(사용자 승인 2026-09-07). 실측 7건 전부 cost=0."""
    for name in ("닥터후 (틱톡/서비스)", "닥터후 (유튜브/서비스)", "돈 되는 정보(틱톡/서비스)"):
        assert free_reason("협찬 (인플루언서)", name) == "서비스"


def test_free_project_label_is_free_by_design():
    """project/asset 이 '무상협찬'이면 무상(실측 3건 전부 cost=0)."""
    assert free_reason("협찬 (인플루언서)", "투데이단", "무상협찬", "무상협찬") == "무상협찬"
    # ⚠️ '무상'까지 넓히면 안 된다 — '트위터 무상시딩' 2건은 cost=14,408(>0)로 성격이 다르다.
    assert free_reason("협찬 (인플루언서)", "동동", "트위터 무상시딩", "트위터 무상시딩") is None


def test_service_mark_requires_slash_and_account_field():
    """🚨 소재명엔 '팬서비스로 커뮤에서 난리난' 같은 문구가 실제로 있다(2건) — asset 훑기 금지."""
    assert free_reason("바이럴 (영상)", "렉카채널", None,
                       "[26.08]F_V_JD멜_…팬서비스로 커뮤에서 난리난 이유…") is None
    assert free_reason("바이럴 (영상)", "고객서비스센터") is None


def test_free_cpv_label_only_annotates_mirror_and_service():
    assert free_cpv_label("미러링") == "무상(미러링)"
    assert free_cpv_label("서비스") == "무상(서비스)"
    assert free_cpv_label("무상채널") == "무상"
    assert free_cpv_label("무상협찬") == "무상"


def test_paid_channel_without_mirror_stays_unmapped():
    """무상 사유가 없는 유상채널 cost=0 은 계속 '가격미매핑'으로 남아야 한다(팀 입력 대기)."""
    for name in ("힐링하고 가세요", "맨투맨 스튜디오", "오하루", None, ""):
        assert not is_free_by_design("바이럴 (배너)", name)
        assert not is_free_by_design("협찬 (인플루언서)", name)


def test_free_by_design_ignores_project_asset_fields():
    """account_name 만 본다 — project/asset 에는 위성채널 139건이 '미러링'을 품어 신호가 오염된다."""
    assert not is_free_by_design("협찬 (인플루언서)", "이슈박스(유튜브)")


def test_mirror_judgment_is_not_scattered():
    """🚨 계약: '미러링' 판정을 호출부에 흩어 쓰지 말 것(channel_kind 단일 정본).

    is_banner_channel 이 Python 10곳·TS 20곳에 흩어져 규칙이 어긋났던 것과 같은 함정이다.
    2026-09-07 에 내가 notify_increments 안에 `"미러링" in name` 을 한 번 복제했다 — 이 테스트가
    그때 있었으면 즉시 잡혔다.
    """
    import pathlib
    root = pathlib.Path(__file__).resolve().parent
    bad = []
    for f in sorted(root.glob("*.py")):
        if f.name == "channel_kind.py" or f.name.startswith("test_"):
            continue          # 정본 자신과 테스트 픽스처 문자열은 대상 아님
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "미러링" in line and ("in " in line or "==" in line) and not line.lstrip().startswith("#"):
                bad.append(f"{f.name}:{i}: {line.strip()}")
    assert not bad, "미러링 판정은 channel_kind.is_mirror_label 을 쓰세요: " + " | ".join(bad)


def test_service_paren_label_is_free_by_design():
    """2026-11-26 사용자 지시: 채널명에 '(서비스)'·'(미러링)'이 있으면 0원 — 슬래시 없는 '(서비스)'도 무상.
    실측 4건(man2man_studio(서비스)·음식덕후(서비스)·힐링하고 가세요(서비스)·한입혜원(서비스)) 전부 cost=0인데
    '/서비스'만 보던 규칙이라 가격미매핑으로 오경고했다."""
    for name in ("man2man_studio(서비스)", "음식덕후 (서비스)", "힐링하고 가세요(서비스)"):
        assert free_reason("바이럴 (배너)", name) == "서비스", name
    assert free_reason("바이럴 (배너)", "오하루 (미러링)") == "미러링"
    # 괄호 밖 '서비스'는 아니다
    assert free_reason("바이럴 (영상)", "고객서비스센터") is None
    # 단가표에 가격이 있는 일반 배너 계정은 무상이 아니다(사유 라벨 없음 — 0원이면 그냥 무상, 빈칸이면 가격미매핑)
    assert free_reason("바이럴 (배너)", "happy__pyeong") is None


def test_no_cost_label_zero_is_free_blank_is_unmapped():
    """2026-12-22 사용자 규칙 "빈칸인 것만 노티줘. 0원은 진짜 0원이야"."""
    from channel_kind import no_cost_label
    assert no_cost_label(0, "협찬 (인플루언서)", "단미") == "무상"
    assert no_cost_label(None, "협찬 (인플루언서)", "단미") == "가격미매핑"
    assert no_cost_label(0, "협찬 (인플루언서)", "이나(미러링/틱톡)") == "무상(미러링)"
    assert no_cost_label(None, "협찬 (인플루언서)", "이나(미러링/틱톡)") == "무상(미러링)"
    assert no_cost_label(None, "위성채널 (배너/영상)", "썰뜨기") == "무상"


def test_report_keeps_blank_and_zero_apart():
    """리포트가 빈칸(None)을 0으로 바꿔 버리면 미입력이 '무상'으로 숨는다."""
    import pathlib
    src = pathlib.Path(__file__).with_name("notify_increments.py").read_text(encoding="utf-8")
    assert '"cost": m.get("cost"),' in src and 'm.get("cost") or 0' not in src
    assert 'and it.get("cost") is None' in src and "_cpv(_ch_cost(ct)" in src
