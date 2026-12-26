"""sheet_link_errors — 연동 시트에 있는데 DB에 없는 줄(트래킹 안 됨) 판정. 예시는 2026-12 실제 시트 줄."""
from datetime import date

from sheet_link_errors import account_page_kind, find_link_errors, is_not_tracked_site, link_hint, section_text

TODAY = date(2026, 12, 2)
HDR = ["업로드일", "게시물URL", "채널명", "채널분류", "소재명", "상품명", "비용", "누적 조회수", "증분값", "CPV",
       "기획자", "제작자", "캡션", "업체명", "상태"]


def r(posted, url, acc="Ufo__blue", ct="바이럴 (배너)", prod="BB초"):
    return [posted, url, acc, ct, "", prod, "₩40,000", "", "", "", "", "", "", "", ""]


DB = [
    "https://www.instagram.com/p/DgaCTfmH8dU/",
    "https://www.youtube.com/shorts/aPp0Sja3_qo/",
    "https://m.naver.com/shorts/?seedMediaId=A7EFAF4207F5E76994E524E10033CB9032CF",
]


def test_share_link_row_is_flagged_with_hint():
    # 12-02 사고: 5900행 Ufo__blue 공유 링크 → DB 미등록, 조회수 0회 수집
    rows = [HDR, r("2026. 12. 1.", "https://www.instagram.com/share/BAPi4Kx-ZR/")]
    recent, old = find_link_errors(rows, DB, TODAY)
    assert old == [] and len(recent) == 1
    assert recent[0]["row"] == 2 and recent[0]["product_name"] == "BB초"
    assert "공유 링크" in recent[0]["hint"]


def test_registered_rows_match_through_url_variants():
    rows = [HDR,
            r("2026. 12. 1.", "https://instagram.com/reel/DgaCTfmH8dU/?igsh=abc"),     # /reel/·쿼리·www 없음
            r("2026. 11. 30.", "https://youtu.be/aPp0Sja3_qo"),                         # youtu.be ↔ shorts
            r("2026. 8. 27.", "https://m.naver.com/shorts/?seedMediaId=A7EFAF4207F5E76994E524E10033CB9032CF&serviceType=CLIP")]
    assert find_link_errors(rows, DB, TODAY) == ([], [])


def test_old_unregistered_rows_are_kept_separate_and_blank_date_counts_as_recent():
    rows = [HDR,
            r("2025. 6. 1.", "https://m.cafe.daum.net/weareshower/ZEmx/730853", acc="다음카페"),
            r("", "https://www.instagram.com/p/DgaD2nLEo4X/")]
    recent, old = find_link_errors(rows, DB, TODAY)
    assert [o["row"] for o in old] == [2]
    assert [x["row"] for x in recent] == [3]


def test_blank_url_rows_are_ignored():
    assert find_link_errors([HDR, r("2026. 12. 1.", "")], DB, TODAY) == ([], [])


def test_hints():
    assert "프로필" in link_hint("https://www.instagram.com/time_holy/reels/")
    assert "https://" in link_hint("instagram.com/p/abc")
    assert "DB 미등록" in link_hint("https://m.cafe.daum.net/x/1")


def test_section_lists_row_url_and_old_summary():
    recent, old = find_link_errors(
        [HDR, r("2026. 12. 1.", "https://www.instagram.com/share/BAPi4Kx-ZR/"),
         r("2025. 6. 1.", "https://m.cafe.daum.net/a/1", acc="다음카페")], DB, TODAY)
    text = section_text(recent, old)
    assert "시트 링크 오류" in text and "1건" in text
    assert "2행" in text and "Ufo__blue" in text and "instagram.com/share/BAPi4Kx-ZR" in text
    assert "미등록 1건" in text and "3행" in text


def test_ohou_mirror_rows_are_not_link_errors():
    # 12-18 사용자 지시 "오늘의 집 게시글은 추가안되니까 오류로 보지마" — 12-18 리포트에 실제로 뜬 4줄(6277~6280행)
    rows = [HDR,
            r("2026. 11. 23.", "https://contents.ohou.se/contents/card_collections/1012617239",
              acc="mist8mist(미러링/오늘의집)", ct="무상시딩 (영상)", prod=""),
            r("2026. 11. 27.", "https://contents.ohou.se/contents/card_collections/1012682349",
              acc="cocoanuna_home(미러링/오늘의집)", ct="무상시딩 (피드)", prod="JD혼"),
            r("2026. 12. 14.", "https://contents.ohou.se/contents/card_collections/1012918498",
              acc="_jellyprin(미러링/오늘의집)", ct="무상시딩 (피드)", prod="JD혼"),
            r("2025. 6. 1.", "https://ohou.se/projects/123456", acc="오래된 오늘의집"),     # 30일 넘은 줄도 빠짐
            r("2026. 12. 1.", "https://www.instagram.com/share/BAPi4Kx-ZR/")]               # 진짜 오류는 그대로
    recent, old = find_link_errors(rows, DB, TODAY)
    assert [x["row"] for x in recent] == [6]
    assert old == []


def test_not_tracked_site_matches_the_site_name_only():
    assert is_not_tracked_site("https://contents.ohou.se/contents/card_collections/1012617239")
    assert is_not_tracked_site("https://ohou.se/projects/123")
    assert is_not_tracked_site("https://OHOU.SE/x")
    assert is_not_tracked_site("contents.ohou.se/contents/card_collections/1")   # https:// 빠뜨린 줄
    # 주소 안에 글자만 섞인 다른 사이트는 오류로 남아야 한다
    assert not is_not_tracked_site("https://www.instagram.com/p/DgaD2nLEo4X/?ref=ohou.se")
    assert not is_not_tracked_site("https://notohou.se/x")
    assert not is_not_tracked_site("https://ohou.se.example.com/x")
    assert not is_not_tracked_site("https://m.cafe.daum.net/x/1")
    assert not is_not_tracked_site("")


def test_tiktok_profile_and_youtube_channel_rows_say_why():
    # 12-26 실제: 6410·6411행 류라이(JD딸연 협찬) — 유튜브 채널 쇼츠 목록·틱톡 프로필 주소라 서버가 등록을 막는데,
    #   'DB 미등록 — 지원 안 하는 사이트이거나 동기화 대기'로만 떠서 틱톡·유튜브인데 왜 안 되는지 알 수 없었다.
    rows = [HDR,
            r("2026. 12. 24.", "https://www.youtube.com/@rairyu1756/shorts", acc="류라이", ct="유튜브/미러링", prod="JD딸연"),
            r("2026. 12. 24.", "https://www.tiktok.com/@ryuraikj?lang=ko-KR", acc="류라이", ct="틱톡/미러링", prod="JD딸연")]
    recent, _ = find_link_errors(rows, DB, date(2026, 12, 26))
    assert [x["hint"].split(" — ")[0] for x in recent] == ["유튜브 게시물 주소 아님(채널)", "틱톡 게시물 주소 아님(프로필)"]


def test_account_page_kind_matches_server_rule():
    # web/tests/url-utils.test.ts 'isAccountNonPostUrl' 과 같은 예시 — 서버 판정과 어긋나지 않게 유지한다.
    for u in ["https://www.tiktok.com/@sseoltteugi/", "https://www.tiktok.com/@sseoltteugi",
              "https://youtube.com/@issuebox_x/shorts/", "https://www.youtube.com/@issuebox_x",
              "https://www.youtube.com/channel/UC1234567890/", "https://m.youtube.com/c/somechannel/videos"]:
        assert account_page_kind(u) != "", u
    for u in ["https://www.tiktok.com/@a/video/7667204307820760338/", "https://www.tiktok.com/@a/photo/7667204307820760338/",
              "https://vt.tiktok.com/ZSabc123/", "https://www.tiktok.com/t/ZTabc/",
              "https://m.tiktok.com/v/7667204307820760338.html", "https://www.youtube.com/watch?v=7brYyMz4wZ0",
              "https://www.youtube.com/shorts/6ronnq9uRbE/", "https://youtu.be/LQODaXCtlG8",
              "https://www.youtube.com/live/abcdefghijk", "https://www.instagram.com/kimbbuingg/",
              "https://x.com/punchricee/status/2071174482916671870/", ""]:
        assert account_page_kind(u) == "", u
    # 영상 주소인데 아직 미등록이면 예전처럼 일반 안내를 준다.
    assert "DB 미등록" in link_hint("https://www.youtube.com/shorts/6ronnq9uRbE/")
    assert "DB 미등록" in link_hint("https://vt.tiktok.com/ZSabc123/")
