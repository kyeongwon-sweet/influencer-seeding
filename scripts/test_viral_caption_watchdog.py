"""viral_caption_watchdog 판정 테스트 — 소재명은 모두 RD 시트 실제 값(2026-10~11)."""
from datetime import date

from viral_caption_watchdog import find_misses, slack_text

TODAY = date(2026, 11, 6)
V = "바이럴 (영상)"
NEW = "[26.10]F_V_P바치_인지_바치케출시_바이럴형_맛잘알권위_var3.릴스_떵개파급력.유행어강조.떡잎부터남다른스타성.X_파인트__261030_빙과_박채현"


def row(asset, caption, ctype=V, created="2026-11-03T02:00:00+00:00", url="https://www.instagram.com/reel/AAA/"):
    return {"url": url, "asset_name": asset, "content_summary": caption, "channel_type": ctype,
            "product_name": "P바치", "created_at": created}


def test_derived_top_copy_is_ok():
    checked, misses = find_misses([row(NEW, "떵개파급력.유행어강조.떡잎부터남다른스타성")], TODAY)
    assert (checked, misses) == (1, [])


def test_nfd_asset_incident_is_caught():
    # 11-06 사고: 소재명 NFD + 게시물 캡션 남음
    import unicodedata
    checked, misses = find_misses([row(unicodedata.normalize("NFD", NEW), "진짜 스타성 ㄹㅈㄷ임ㅋㅋㅋㅋㅋ")], TODAY)
    assert checked == 1 and len(misses) == 1
    assert misses[0]["reason"] == "소재명 규칙을 못 알아봄(파일명 형식 변경 의심)"


def test_derived_caption_with_nfd_asset_still_ok():
    import unicodedata
    _, misses = find_misses([row(unicodedata.normalize("NFD", NEW), "떵개파급력.유행어강조.떡잎부터남다른스타성")], TODAY)
    assert misses == []


def test_new_format_incident_hashtag_caption_is_caught():
    # 11-03 사고: P 없는 새 형식 → 스크랩 해시태그 캡션 남음
    asset = "[26.10]F_V_JD복_인지_복쫀바출시_유명인활용형__main.렉카_소혜.여돌냉장고에이런거들어있어도되는거예요.흰.안예빈.X_스틱바__261029_빙과_이채윤"
    _, misses = find_misses([row(asset, "쟁여둔 거 졸귀ㅋㅋ #아이돌 #예쁘다")], TODAY)
    assert len(misses) == 1


def test_blank_caption_is_caught():
    _, misses = find_misses([row(NEW, "")], TODAY)
    assert misses[0]["reason"] == "캡션 빈칸"


def test_banner_asset_typed_as_video_has_reason():
    asset = "[26.10]F_I_JD복_바이럴_상시_바이럴형_반전캐릭터성.마T기획_.배너_원어스.예능캐.스타성.__김어진_261101_빙과"
    _, misses = find_misses([row(asset, "스타성 하나는 찐 아이돌급")], TODAY)
    assert misses[0]["reason"] == "소재명은 배너인데 채널분류가 영상"


def test_scope_excludes_old_backfill_out_of_window_and_non_viral():
    old_backfill = row("[25.06]F_V_BA복_바이럴_렉카형_트렌드가속성강조2_음식유행_이선민_250605_구승미", "음식 유행 또 바뀜")
    out_of_window = row(NEW, "진짜 스타성", created="2026-10-20T02:00:00+00:00")
    not_viral = row(NEW, "진짜 스타성", ctype="위성채널")
    not_rule = row("떵개 바치케 릴스", "진짜 스타성")
    checked, misses = find_misses([old_backfill, out_of_window, not_viral, not_rule], TODAY)
    assert (checked, misses) == (0, [])


def test_window_uses_kst_date():
    # 2026-10-22 15:30 UTC = 10-23 00:30 KST → 14일 창(10-23~) 안
    _, misses = find_misses([row(NEW, "진짜 스타성", created="2026-10-22T15:30:00+00:00")], TODAY)
    assert len(misses) == 1


def test_slack_text_lists_urls_and_scope():
    _, misses = find_misses([row(NEW, "진짜 스타성", url="https://www.instagram.com/reel/XYZ/")], TODAY)
    text = slack_text(5, misses)
    assert "1건" in text and "5건 검사" in text and "https://www.instagram.com/reel/XYZ/" in text


def test_late_run_skips_rows_registered_after_last_fill():
    # 2026-12-02 사고 재현: 11:40 예약이 다음날 04:53 KST에 돌았다. 전날 22:48 KST 등록 글은 채움 전.
    from datetime import datetime
    from viral_caption_watchdog import KST, last_caption_fill, split_pending_fill
    now = datetime(2026, 12, 2, 4, 53, tzinfo=KST)
    fill_at = last_caption_fill(now)
    assert fill_at == datetime(2026, 12, 1, 8, 0, tzinfo=KST)
    before_fill = row(NEW, "진짜 스타성", created="2026-11-30T15:00:00+00:00")   # 12-01 00:00 KST
    after_fill = row(NEW, "초코 디저트 중 원탑인듯 ㅋㅋㅋ", created="2026-12-01T13:52:14.98517+00:00")  # 22:52 KST, 5자리 소수초
    ready, pending = split_pending_fill([before_fill, after_fill], fill_at)
    assert pending == 1 and ready == [before_fill]


def test_on_time_run_checks_rows_filled_this_morning():
    from datetime import datetime
    from viral_caption_watchdog import KST, last_caption_fill, split_pending_fill
    now = datetime(2026, 12, 2, 11, 40, tzinfo=KST)
    assert last_caption_fill(now) == datetime(2026, 12, 2, 8, 0, tzinfo=KST)
    overnight = row(NEW, "진짜 스타성", created="2026-12-01T13:52:14+00:00")
    ready, pending = split_pending_fill([overnight], last_caption_fill(now))
    assert pending == 0 and ready == [overnight]


def test_on_time_run_skips_rows_registered_during_this_mornings_fill():
    # 08:00~11:00 사이 등록 글은 오늘 아침 채움이 못 덮었을 수 있다(채움은 내일 아침) → 당일 11:40 검사에서 제외
    from datetime import datetime
    from viral_caption_watchdog import KST, last_caption_fill, split_pending_fill
    fill_at = last_caption_fill(datetime(2026, 12, 2, 11, 40, tzinfo=KST))
    morning = row(NEW, "초코 디저트 중 원탑인듯 ㅋㅋㅋ", created="2026-12-02T00:30:00+00:00")  # 09:30 KST
    early = row(NEW, "진짜 스타성", created="2026-12-01T22:59:00+00:00")  # 07:59 KST
    ready, pending = split_pending_fill([morning, early], fill_at)
    assert pending == 1 and ready == [early]


def test_late_morning_run_before_done_uses_previous_round():
    # 전날 회차가 오늘 10:30에 밀려 돌면, 오늘 아침 채움이 아직 안 끝났을 수 있어 어제 08:00 기준
    from datetime import datetime
    from viral_caption_watchdog import KST, last_caption_fill
    assert last_caption_fill(datetime(2026, 12, 2, 10, 30, tzinfo=KST)) == datetime(2026, 12, 1, 8, 0, tzinfo=KST)

# ── 사람이 고친 캡션은 알리지 않는다(2026-12-07: 고디바→초코츄러스 크봉 배너 3건, 12-04부터 매일 헛경고) ──
KBONG = "[26.12]F_I_BB초_바이럴_크봉출시___.배너_찐한초코맛.고디바.현시각스님이가게앞에서목탁치는빵집.X_스틱바__261202_빙과_오형선"
EDITED = "찐한초코맛.초코츄러스.현시각스님이가게앞에서목탁치는빵집"


def _marker(keys, updated="2026-12-07T08:40:00+09:00"):
    return {"payload": {"ops_marker": "apps-script-manual-caption-keys", "keys": keys}, "updated_at": updated}


def _kbong_row(url="https://www.instagram.com/p/Dgcm75QIZai/", key="ig:Dgcm75QIZai"):
    return dict(row(KBONG, EDITED, ctype="바이럴 (배너)", created="2026-12-02T15:14:55+00:00", url=url),
                normalized_key=key)


def _now():
    from datetime import datetime
    from viral_caption_watchdog import KST
    return datetime(2026, 12, 7, 11, 40, tzinfo=KST)


def test_human_edited_caption_in_sheet_list_is_not_alerted():
    from viral_caption_watchdog import manual_keys_from_marker, split_manual
    checked, misses = find_misses([_kbong_row()], date(2026, 12, 7))
    assert checked == 1 and len(misses) == 1  # 소재명에 없는 캡션 = 판정 자체는 그대로
    keys, _ = manual_keys_from_marker(_marker(["ig:Dgcm75QIZai"]), _now())
    keep, skipped = split_manual(misses, keys)
    assert keep == [] and [r["url"] for r in skipped] == ["https://www.instagram.com/p/Dgcm75QIZai/"]


def test_row_not_in_sheet_list_is_still_alerted():
    from viral_caption_watchdog import manual_keys_from_marker, split_manual
    _, misses = find_misses([_kbong_row()], date(2026, 12, 7))
    keys, _ = manual_keys_from_marker(_marker(["ig:OTHER0000"]), _now())
    keep, skipped = split_manual(misses, keys)
    assert len(keep) == 1 and skipped == []


def test_empty_fresh_list_skips_nothing():
    from viral_caption_watchdog import manual_keys_from_marker, split_manual
    _, misses = find_misses([_kbong_row()], date(2026, 12, 7))
    keys, status = manual_keys_from_marker(_marker([]), _now())
    assert keys == set() and "0건" in status
    assert split_manual(misses, keys) == (misses, [])


def test_missing_or_stale_list_is_not_trusted_and_says_so():
    from viral_caption_watchdog import manual_keys_from_marker, split_manual
    _, misses = find_misses([_kbong_row()], date(2026, 12, 7))
    keys, status = manual_keys_from_marker(None, _now())
    assert keys is None and "한 번도" in status
    keys, status = manual_keys_from_marker(_marker(["ig:Dgcm75QIZai"], updated="2026-12-04T08:40:00+09:00"), _now())
    assert keys is None and "2026-12-04" in status
    assert split_manual(misses, keys) == (misses, [])
    text = slack_text(1, [dict(misses[0], reason="소재명 규칙을 못 알아봄(파일명 형식 변경 의심)")], status)
    assert "사람이 직접 고친 캡션도 섞여 있을 수 있습니다" in text


def test_link_key_falls_back_to_url_like_sheet_link_key():
    from viral_caption_watchdog import row_link_key
    assert row_link_key({"normalized_key": "", "url": "https://www.instagram.com/ufo/p/Dgcm75QIZai/"}) == "ig:Dgcm75QIZai"
    assert row_link_key({"url": "https://www.tiktok.com/@a/photo/7708654227169529140/"}) == "tt:7708654227169529140"
    assert row_link_key({"url": "https://youtube.com/shorts/8KnAvK4rTE0"}) == "yt:8KnAvK4rTE0"


XMAS = "[26.12]F_I_BB초_바이럴_상시_바이럴형__.릴스_크리스마스.서민간식.한 판에 60만원 찍었다는 올해 크리스마스 케이크 근황 ㄷㄷ.X_스틱바__261223_빙과_오형선"


def test_video_asset_typed_as_banner_has_reason():
    # 12-26 실제: 소재명은 '.릴스'인데 시트 채널분류는 '바이럴 (배너)'(실제 글은 사진 여러 장 배너).
    #   캡션 규칙이 배너 표시를 못 찾아 게시물 캡션이 남았는데, 경고는 '형식 변경 의심'으로만 나왔다.
    r = row(XMAS, "와 60만원 ㄷㄷㄷ #신라호텔 #크리스마스 #스초생 #CU #편의점", ctype="바이럴 (배너)",
            created="2026-12-24T15:14:21+00:00", url="https://www.instagram.com/p/DhVAfZ-kZP9/")
    checked, misses = find_misses([r], date(2026, 12, 26))
    assert checked == 1 and misses[0]["reason"] == "소재명은 릴스인데 채널분류가 배너"


def test_banner_asset_with_video_word_in_copy_keeps_generic_reason():
    # 배너 표시가 있으면 문구 칸 안의 '영상' 같은 낱말 때문에 지면을 영상으로 착각하지 않는다.
    asset = "[26.12]F_I_BB초_바이럴_상시_바이럴형__.배너_고디바.영상.리뷰.X_스틱바__261223_빙과_오형선"
    r = row(asset, "와 #편의점", ctype="바이럴 (배너)", created="2026-12-24T15:14:21+00:00")
    _, misses = find_misses([r], date(2026, 12, 26))
    assert misses[0]["reason"] == "소재명 규칙을 못 알아봄(파일명 형식 변경 의심)"


def test_video_asset_typed_as_video_is_not_called_a_mismatch():
    r = row(XMAS, "와 60만원 ㄷㄷㄷ #신라호텔", ctype="바이럴 (영상)", created="2026-12-24T15:14:21+00:00")
    _, misses = find_misses([r], date(2026, 12, 26))
    assert misses[0]["reason"] == "소재명 규칙을 못 알아봄(파일명 형식 변경 의심)"
