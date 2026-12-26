"""연동 시트에는 있는데 트래킹(DB 등록)이 안 되는 줄 → 자정 수집 보고에 '시트 링크 오류'로 붙인다.

배경(2026-12-01·12-02): 바이럴 배너 링크를 인스타 '공유하기' 링크(`instagram.com/share/…`)로 넣어
DB에 등록되지 않았고(시트 상태 '오류'), 조회수가 한 번도 수집되지 않았다. 사람이 시트를 보다 발견했다.
사용자 지시: "앞으로 이런 오류건도 자정 수집 성공 알림에 같이 노티줘".

판정은 상태 칸('오류')이 아니라 **실제 상태(DB에 그 글이 있는가)**로 한다 — 상태 칸은 아침 동기화 때만
갱신돼 낮에 추가된 줄은 빈칸이고, '오류'는 인스타 비게시물만 찍는다. URL 비교는 시트·DB 양쪽에
같은 정규화(notify_status `_canon_url` → delete_specific_sponsored_post `post_identity`, 서버
normalizeUrl·postIdentityKey의 파이썬 이식 — 계약 테스트로 유지)를 쓴다.
읽기 전용(시트 값 API + 이미 읽은 DB 목록). 실패해도 리포트 본연의 집계는 그대로 간다.

예외(2026-12-18 사용자 지시 "오늘의 집 게시글은 추가안되니까 오류로 보지마"): 오늘의집 미러링 줄은
원래 DB에 등록하지 않는 사이트라 오류로 세지 않는다(`NOT_TRACKED_DOMAINS`).
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from delete_specific_sponsored_post import post_identity
from import_linked_sheet_stats import EXCEL_EPOCH, FIELD_BY_HEADER, normalize_header
from notify_status import _canon_url

# 이 기간보다 오래된 미등록 줄은 '이미 아는 것'(예: 2025 다음카페·프로필 링크)으로 보고 한 줄 요약만 — 태그 안 함.
RECENT_DAYS = 30
MAX_LISTED = 30

# 원래 트래킹하지 않는 사이트. 시트에 적어 두기만 하고 DB에는 등록하지 않는다 → '시트 링크 오류'가 아니다.
#   ohou.se = 오늘의집(미러링 줄, 예: contents.ohou.se/contents/card_collections/…). 2026-12-18 사용자 지시.
#   12-18 기준 시트 4줄(6277~6280행), DB 등록 이력 0건.
#   ⚠️ 같은 날 오후 사용자 결정으로 오늘의집도 DB에 등록하게 바뀌었다(허용 목록에 ohou.se 추가, 조회수는 수기).
#   등록되면 link_key가 known에 들어가 어차피 오류가 아니다. 라이브 Apps Script 반영 전 며칠은 등록이 안 돼
#   다시 오류로 뜨지 않게 이 예외는 남겨 둔다 — 4줄이 DB에 들어간 것을 확인하면 빼도 된다.
# 주소의 사이트 이름(호스트)이 이 도메인이거나 그 하위 도메인일 때만 뺀다. 주소 안에 글자만 섞인
# 다른 사이트(예: 인스타 주소 뒤 ?ref=ohou.se)는 그대로 오류로 센다.
NOT_TRACKED_DOMAINS = ("ohou.se",)


def is_not_tracked_site(url: str) -> bool:
    raw = str(url or "").strip()
    if not raw:
        return False
    if "://" not in raw:
        raw = "https://" + raw
    try:
        host = (urlsplit(raw).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return any(host == d or host.endswith("." + d) for d in NOT_TRACKED_DOMAINS)


def link_key(url: str) -> str:
    return post_identity(_canon_url(str(url or "").strip()))


def sheet_date(value: Any) -> str:
    """시트 업로드일 → YYYY-MM-DD. 시트 값 API는 날짜를 '2026. 12. 1.'(점+공백) 문자열이나 일련번호로 준다."""
    if isinstance(value, (int, float)) and 40000 <= value <= 60000:
        return (EXCEL_EPOCH + timedelta(days=int(value))).isoformat()
    m = re.search(r"(20\d{2})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})", str(value or ""))
    if not m:
        return ""
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return ""


def account_page_kind(url: str) -> str:
    """틱톡 프로필·유튜브 채널 주소면 'tiktok'/'youtube', 아니면 ''.

    서버 isAccountNonPostUrl(web/lib/url-utils.ts)과 같은 판정이다. 서버는 이런 주소를 아예 등록하지 않는다
    (게시물이 아니라 수집도 안 되고, DB에 들어가면 시트에서 지워도 되살아남 — 2026-10-13).
    단축링크(vt/vm, /t/)·옛 형식(m.tiktok.com/v/…)·영상 주소는 계정 주소가 아니다.
    """
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        u = urlsplit(raw if raw.startswith("http") else "https://" + raw)
        host = (u.hostname or "").lower()
    except ValueError:
        return ""
    host = host[4:] if host.startswith("www.") else host
    path = u.path or ""
    if host in ("tiktok.com", "m.tiktok.com"):
        return "tiktok" if re.fullmatch(r"/@[^/]+/?", path) else ""
    if host in ("youtube.com", "m.youtube.com"):
        if post_identity(raw).startswith("yt:"):
            return ""
        return "youtube" if re.match(r"/(?:@[^/]+|channel/[^/]+|c/[^/]+|user/[^/]+)(?:/|$)", path) else ""
    return ""


def link_hint(url: str) -> str:
    u = str(url or "").strip().lower()
    if "instagram.com" in u and "/share/" in u:
        return "인스타 공유 링크 — 게시물을 열어 주소창 주소(/p/…)로 바꿔 주세요"
    if "instagram.com" in u and not re.search(r"/(?:p|reels?|tv)/[a-z0-9_-]+", u):
        return "인스타 게시물 주소 아님(프로필 등)"
    # 2026-12-26: 류라이 6410·6411행(유튜브 채널 쇼츠 목록·틱톡 프로필)이 '지원 안 하는 사이트이거나
    #   동기화 대기'로만 떠서, 틱톡·유튜브인데 왜 안 되는지 알 수 없었다.
    kind = account_page_kind(url)
    if kind == "tiktok":
        return "틱톡 게시물 주소 아님(프로필) — 영상 주소(…/video/번호)로 바꿔 주세요"
    if kind == "youtube":
        return "유튜브 게시물 주소 아님(채널) — 영상 주소(/shorts/… 또는 watch?v=…)로 바꿔 주세요"
    if not re.match(r"^https?://", u):
        return "주소 형식 오류(https:// 없음)"
    return "DB 미등록 — 지원 안 하는 사이트이거나 동기화 대기"


def _cols(headers: list[Any]) -> dict[str, int]:
    cols: dict[str, int] = {}
    for idx, h in enumerate(headers):
        field = FIELD_BY_HEADER.get(normalize_header(h))
        if field and field not in cols:
            cols[field] = idx
    return cols


def find_link_errors(rows: list[list[Any]], db_urls: list[str], today: date) -> tuple[list[dict], list[dict]]:
    """(최근 오류 줄, 오래된 오류 줄). rows[0]=헤더, 시트 행 번호 = 인덱스+1."""
    if not rows:
        return [], []
    cols = _cols(rows[0])
    if "url" not in cols:
        raise RuntimeError("시트 헤더에 '게시물URL' 없음")
    known = {link_key(u) for u in db_urls if u}

    def cell(row: list[Any], field: str) -> str:
        i = cols.get(field)
        return str(row[i]).strip() if i is not None and i < len(row) and row[i] is not None else ""

    since = (today - timedelta(days=RECENT_DAYS)).isoformat()
    recent, old = [], []
    for idx, row in enumerate(rows[1:], start=2):
        url = cell(row, "url")
        if not url or is_not_tracked_site(url) or link_key(url) in known:
            continue
        posted = sheet_date(row[cols["posted_at"]] if "posted_at" in cols and cols["posted_at"] < len(row) else "")
        item = {
            "row": idx,
            "url": url,
            "account_name": cell(row, "account_name"),
            "channel_type": cell(row, "channel_type"),
            "product_name": cell(row, "product_name"),
            "posted_at": posted,
            "hint": link_hint(url),
        }
        # 업로드일 빈칸은 최근 입력 중인 줄일 가능성이 커서 '최근'으로 본다.
        (old if posted and posted < since else recent).append(item)
    return recent, old


def section_text(recent: list[dict], old: list[dict]) -> str:
    lines = [
        "🔗 시트 링크 오류 — 연동 시트에 있는데 트래킹이 안 되는 줄 %d건\n"
        "   링크를 게시물 주소로 고치면 다음 동기화 때 등록되고 그날 밤부터 수집됩니다.\n" % len(recent)
    ]
    for i, it in enumerate(recent[:MAX_LISTED], 1):
        lines.append("%d. %d행 · %s · %s · %s · [%s]\n   %s" % (
            i, it["row"], it["account_name"] or "채널명 없음", it["channel_type"] or "-",
            it["product_name"] or "-", it["hint"], it["url"]))
    if len(recent) > MAX_LISTED:
        lines.append("... 외 %d건" % (len(recent) - MAX_LISTED))
    if old:
        rows_txt = "·".join(str(o["row"]) for o in old[:20]) + (" 등" if len(old) > 20 else "")
        lines.append("(%d일 넘은 미등록 %d건은 태그 없이 표시만: %s행)" % (RECENT_DAYS, len(old), rows_txt))
    return "\n".join(lines)
