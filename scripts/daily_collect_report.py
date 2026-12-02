# -*- coding: utf-8 -*-
"""
자정 수집 요약 → 인지봇(injibot) → Slack C0B659HEYDV (결정론적).
SKILL.md 형식을 코드로 고정 — 예약 실행 Claude가 형식/숫자를 흔들지 못하게 함.

사용:
  PYTHONUTF8=1 python report.py            # dry-run (계산만 출력, 발송 안 함)
  PYTHONUTF8=1 python report.py --send      # 실제 발송(본문 + 실패 스레드)
  PYTHONUTF8=1 python report.py --date 2026-07-21 --send   # 특정 측정일로

배너 = channel_type에 '배너' 포함 → 격일 수집이라 값 없음이 정상 → 확보율에서 제외.
값 있음 = play_count 또는 reach_count가 not null.
"""
from kst_dates import kst_date
import sys, os, json, urllib.request, urllib.error, datetime
from channel_kind import is_banner_channel, is_reach_only_manual_channel
from platform_kind import has_no_view_metric_host
from uncollectable_stale_guard import stale_lines, stuck_uncollectable
from collect_report_thread import find_report_ts, report_title, mention_prefix
from collector_reasons import account_burst_lines, load_collector_reasons, miss_reason

CHANNEL = "C0B659HEYDV"
ENV_PATHS = [
    r"C:\Users\hwangkw\AI\.claude\influencer-seeding\web\.env.local",
    r"C:\Users\hwangkw\AI\.claude\influencer-seeding\scripts\.env",
]


def _ends_today(item):
    """나이 규칙으로 '오늘' 종료일이 된 글인가 — 아직 누락이 아니다.

    2026-12-01 헛알림(7건): 일일 종료 작업(auto-end-reconcile, 00:17 KST 예약)은 GitHub 예약 지연으로
    아침 7~12시에 도는 날이 많은데, 이 리포트가 먼저 돌면 오늘 종료일이 된 글이 전부 '누락'으로 잡혀
    담당자를 🚨 태그했다. 오늘 종료일인 글은 종료 작업이 늦게라도 정리하고, 못 해도 오늘 밤 자정 수집
    (run_monitoring, 기준일=KST 어제)이 수집 전에 같은 규칙으로 먼저 종료한다 → 데이터 손해 없음.
    그래서 누락은 '어제 이미 종료됐어야 하는 글'만 센다(classify_auto_end: age > threshold 이면 종료 →
    오늘 처음 대상이 된 글은 age == threshold + 1). 캡션 키워드 등 날짜와 무관한 사유는 그대로 센다.
    """
    if not str(item.get("reason") or "").startswith("age_after_"):
        return False
    try:
        return int(item.get("age_days")) == int(item.get("threshold_days")) + 1
    except (TypeError, ValueError):
        return False


def load_auto_end_watchdog(report_path, outcome="success"):
    """독립 자동종료 검사 결과를 Slack 리포트용으로 정규화한다(오늘 종료일인 글은 누락에서 뺀다)."""
    if outcome and outcome != "success":
        return {
            "ok": False,
            "count": None,
            "line": "🚨 자동종료 워치독 검사 실패 — 종료 누락 여부를 확인할 수 없습니다.",
            "items": [],
        }
    try:
        with open(report_path, encoding="utf-8") as f:
            report = json.load(f)
        items = report.get("to_end") or []
        count = int((report.get("summary") or {}).get("to_end", len(items)))
    except Exception as exc:
        return {
            "ok": False,
            "count": None,
            "line": "🚨 자동종료 워치독 결과 없음 — 종료 누락 여부를 확인할 수 없습니다.",
            "items": [],
            "error": type(exc).__name__,
        }
    ends_today = sum(1 for item in items if _ends_today(item))
    count = max(count - ends_today, 0)
    if count > 0:
        return {
            "ok": False,
            "count": count,
            "line": f"🚨 자동종료 누락 {count}건 — 일일 종료 작업 실패·지연 확인 필요",
            "items": [item for item in items if not _ends_today(item)],
            "ends_today": ends_today,
        }
    line = "자동종료 누락 0건"
    if ends_today:
        line += f" (오늘이 종료일인 {ends_today}건은 자동 정리 예정)"
    return {"ok": True, "count": 0, "line": line, "items": [], "ends_today": ends_today}

COLLECT_WORKFLOW = "cron-daily-collect.yml"
COLLECTION_COMPLETE_STEP = "Collection completion marker"
COLLECTION_PRECHECK_STEPS = ("Check today (KST) data", "Decide collect")
COLLECTION_MARKER_REQUIRED_AFTER = datetime.datetime.fromisoformat("2026-08-28T03:00:00+00:00")


def collection_completed_from_jobs(jobs, event, marker_required=False, run_conclusion="success"):
    """실제 조회수 수집 완료인가. status/api_only 성공을 초록 완료로 오인하지 않는다."""
    collect_job = next((job for job in (jobs or []) if job.get("name") == "collect"), None)
    if not collect_job:
        return False
    steps = collect_job.get("steps") or []
    marker = next((step for step in steps if step.get("name") == COLLECTION_COMPLETE_STEP), None)
    if marker is not None:
        # 2026-10-26: DB 402로 점검이 실패했는데 워크플로 조건식(null == '0')이 마커를 찍었다.
        # 마커가 성공이어도 사전점검·판정 단계가 실제로 성공한 실행만 완료로 본다.
        for name in COLLECTION_PRECHECK_STEPS:
            pre = next((step for step in steps if step.get("name") == name), None)
            if pre is not None and pre.get("conclusion") != "success":
                return False
        return marker.get("conclusion") == "success"
    if marker_required:
        return False

    # 마커 배포 전 이력 호환. 예약 실행은 api_only/metadata_only가 될 수 없다.
    if run_conclusion == "success" and event == "schedule" and collect_job.get("conclusion") == "success":
        return True
    # 마커 전 수동 복구는 실제 수집 스텝이 성공한 경우만 인정한다. skipped는 api_only일 수 있다.
    collector = next((step for step in steps
                      if str(step.get("name") or "").startswith("협찬 전체 수집")), None)
    return (run_conclusion == "success" and event == "workflow_dispatch"
            and bool(collector) and collector.get("conclusion") == "success")


def collection_ran_for_date(runs, target_date):
    """대상일 수집이 실제로 돌았는가. 순수 함수 — 테스트 대상.

    재발방지(2026-08-28 사고): 리포트가 수집보다 **먼저** 나가 "값 확보 24%·확인필요 319건"이라는
    오탐이 채널에 발송됐다(리포트 09:33 → 수집 09:35 시작·09:45 완료). GitHub 크론이 9시간 밀려
    수집이 리포트 슬롯(06:38·07:38·08:38)을 모두 지나 도착한 날이었다. 게다가 idempotency가
    "오늘 리포트 이미 있음"으로 이후 슬롯을 스킵해 **틀린 리포트가 그날의 최종본으로 고정**됐다.

    판정은 곁가지 특징(확보율이 낮다)이 아니라 **실제 상태**(수집 워크플로가 대상일로 성공했는가)로 한다.
    cron-daily-collect는 실행 시점 KST 날짜의 '어제'를 MONITORING_DATE로 쓰므로
    (`date -d 'yesterday'`), 대상일 D의 수집 = **KST 날짜 D+1에 생성된 성공 실행**이다.
    ⚠️ 'Decide collect'가 누락 0이라 수집을 건너뛴 성공 실행도 완료로 본다(채울 게 없던 것).

    runs: GitHub Actions API의 workflow_runs 형식 [{created_at, conclusion}, ...]
    """
    try:
        target = datetime.date.fromisoformat(str(target_date))
    except ValueError:
        return False
    want = (target + datetime.timedelta(days=1)).isoformat()
    for r in runs or []:
        if r.get("collection_complete") is not True:
            continue
        ts = str(r.get("created_at") or "")
        try:
            created = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            continue
        if (created + datetime.timedelta(hours=9)).date().isoformat() == want:
            return True
    return False


def _fetch_json(url, token):
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "injibot-report",
    })
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read().decode("utf-8"))


def fetch_collect_runs(repo, token, target_date, limit=30):
    """최근 실행과 완료 마커를 읽는다. 어느 조회든 실패하면 None(판정 불가)."""
    url = (f"https://api.github.com/repos/{repo}/actions/workflows/"
           f"{COLLECT_WORKFLOW}/runs?per_page={limit}")
    try:
        runs = _fetch_json(url, token).get("workflow_runs", [])
        # 대상 KST 날짜 후보만 jobs를 읽어 API 호출을 1~3회로 제한한다.
        try:
            target = datetime.date.fromisoformat(str(target_date))
        except ValueError:
            return []
        wanted = (target + datetime.timedelta(days=1)).isoformat()
        for run in runs:
            created_at = str(run.get("created_at") or "")
            try:
                created = datetime.datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            except ValueError:
                continue
            if (created + datetime.timedelta(hours=9)).date().isoformat() != wanted:
                continue
            jobs_url = (f"https://api.github.com/repos/{repo}/actions/runs/"
                        f"{run.get('id')}/jobs?per_page=100")
            jobs = _fetch_json(jobs_url, token).get("jobs", [])
            marker_required = created >= COLLECTION_MARKER_REQUIRED_AFTER
            run["collection_complete"] = collection_completed_from_jobs(
                jobs, run.get("event") or "", marker_required, run.get("conclusion"))
        return runs
    except Exception as exc:
        print(f"[collect-gate] 수집 실행/완료마커 조회 실패({type(exc).__name__}) → 판정 불가")
        return None


def load_env():
    # os.environ 우선(GHA 시크릿) → 없으면 로컬 .env 파일(예약작업)
    env = dict(os.environ)
    for p in ENV_PATHS:
        if not os.path.exists(p):
            continue
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip(); v = v.strip().strip('"').strip("'")
            if k not in env:
                env[k] = v
    return env

def kst_now():
    return datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)

def parse_iso(s):
    # supabase created_at like 2026-07-22T02:14:03.123+00:00 (UTC)
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        return datetime.datetime.fromisoformat(s)
    except Exception:
        try:
            return datetime.datetime.fromisoformat(s[:19] + "+00:00")
        except Exception:
            return None

def main():
    args = sys.argv[1:]
    do_send = "--send" in args
    force = "--force" in args   # 중복방지(idempotency) 무시하고 강제 발송(정정 재발송용)
    date_override = None
    if "--date" in args:
        date_override = args[args.index("--date") + 1]
    # 수집기가 남긴 '왜 저장 안 했나' 기록(워크플로가 최근 수집 산출물을 내려받아 둔 폴더).
    # 없으면 빈 dict — 사유는 부가 정보라 리포트 본연의 집계는 그대로 돈다.
    reasons = load_collector_reasons(args[args.index("--diag-dir") + 1] if "--diag-dir" in args else "")

    env = load_env()
    SUPA = env.get("NEXT_PUBLIC_SUPABASE_URL") or env.get("SUPABASE_URL")
    KEY = env.get("SUPABASE_SERVICE_ROLE_KEY")
    TOK = env.get("INJIBOT_SLACK_TOKEN")
    if not (SUPA and KEY):
        print("ERROR: Supabase 환경변수 없음"); return 1

    H = {"apikey": KEY, "Authorization": "Bearer " + KEY}
    def get(path):
        req = urllib.request.Request(SUPA + path, headers=H)
        return json.load(urllib.request.urlopen(req, timeout=30))

    now = kst_now()
    today = now.date().isoformat()
    yday = date_override or (now.date() - datetime.timedelta(days=1)).isoformat()

    # 전체 게시물 메타
    posts = []; frm = 0
    while True:
        pg = get("/rest/v1/sponsored_posts?select=id,account_name,channel_type,product_name,url,notes,ended_at,posted_at,created_at,not_found_streak,review_requested_at&order=id.asc&limit=1000&offset=%d" % frm)
        posts += pg
        if len(pg) < 1000: break
        frm += 1000
    pmap = {p["id"]: p for p in posts}

    # 측정일 스탯
    rows = []; frm = 0
    while True:
        pg = get("/rest/v1/post_daily_stats?select=post_id,play_count,reach_count,created_at&measured_at=eq.%s&order=id.asc&limit=1000&offset=%d" % (yday, frm))
        rows += pg
        if len(pg) < 1000: break
        frm += 1000

    def is_ended(p):
        # 삭제/비공개(종료) 판정: notes 자동감지 플래그 또는 ended_at 설정
        n = (p.get("notes") or "")
        if p.get("ended_at"):
            return True
        return ("삭제" in n) or ("비공개" in n) or ("not_found" in n)

    # ── 도달수만 수기로 관리되는 글(매거진·배너) ─────────────────────────────────
    # 왜(2026-09-14 실측, '오늘의 메뉴' https://www.instagram.com/p/DbutARtkWS8/):
    #   매거진 배너 경계일(channel_kind.MAGAZINE_BANNER_FROM=2026-08-18) **이전** 게시물은
    #   is_banner_channel()에 안 걸려 매일 '활성인데 미수집'으로 보고됐다. 실물은 사진 캐러셀이라
    #   조회수가 애초에 없다. 판정은 channel_kind 단일 정본에 두고 여기서는 재료만 모은다.
    # ⚠️ 7일 창으로는 부족하다 — 이 글의 마지막 도달수는 2026-08-25로 창보다 앞선다.
    #   경계 밖으로 새는 매거진만 대상이라 건수가 작아 후보만 전체 이력을 읽는다.
    reach_only_ids = set()
    for c in posts:
        ct_c = c.get("channel_type") or ""
        if not any(k in ct_c for k in ("매거진", "배너")):
            continue
        if is_banner_channel(ct_c, c.get("posted_at")) or is_ended(c):
            continue                   # 이미 배너로 제외되거나 종료된 글은 볼 필요 없음
        hist = get("/rest/v1/post_daily_stats?select=play_count,reach_count,manual&post_id=eq.%s&order=id.asc&limit=1000" % c["id"])
        if is_reach_only_manual_channel(
            ct_c,
            has_reach_ever=any((h.get("reach_count") or 0) > 0 for h in hist),
            has_auto_play_ever=any(h.get("play_count") is not None and not h.get("manual") for h in hist),
            has_auto_reach_ever=any(h.get("reach_count") is not None and not h.get("manual") for h in hist),
        ):
            reach_only_ids.add(c["id"])

    def is_known_uncollectable(p):
        """수집기가 액터 에러로 '수집 불가'를 자동 태깅한 글 — 재시도 큐가 빼는 것과 같은 기준.
        (2026-09-14: 인스타 restricted_page 2건. 큐에서만 빼고 알림에 남기면 매일 같은 경고가 뜬다.)
        복구되면 run_monitoring이 노트를 지워 자동으로 다시 감시 대상이 된다."""
        return "수집 불가" in (p.get("notes") or "")

    b_tot = 0
    no_metric_host_cnt = 0         # 조회수 지표가 없는 매체(카카오·네이버·스레드·페북) — 미수집이 정상
    uncollectable_cnt = 0          # 액터 에러로 '수집 불가' 태깅된 글(제한·민감 등) — 사람 확인 몫
    uncollectable_posts = []       # 그중 '오래 조용한' 것만 아래에서 다시 띄운다(영구 침묵 방지)
    feed_cnt = 0                   # 피드/사진 — play_count 지표 자체가 없음(확보율 제외)
    internal_cnt = 0               # 위성/온드(내부채널) — 불규칙 수집이라 미측정 정상(확보율 제외)
    active_nb = val_nb = 0          # 종료 제외 활성 비배너 / 그중 값 확보
    ended_miss = []                # 종료(삭제/비공개)인데 그날 값 없음 — 정상, 참고만
    real_miss = []                 # 활성인데 값 없음 — 진짜 확인 필요
    new_times = []
    cutoff = now - datetime.timedelta(hours=20)  # 수집 사이클(자정~새벽) 포착
    for r in rows:
        p = pmap.get(r["post_id"]) or {}
        ct = p.get("channel_type") or ""
        has_val = (r.get("play_count") is not None) or (r.get("reach_count") is not None)
        ca = parse_iso(r.get("created_at"))
        if ca is not None and ca.tzinfo is not None:
            ca_kst = ca.astimezone(datetime.timezone(datetime.timedelta(hours=9)))
            if ca_kst >= cutoff:
                new_times.append(ca_kst)
        if is_banner_channel(ct, p.get("posted_at")) or r["post_id"] in reach_only_ids:
            b_tot += 1               # 도달수 지표 글(배너 + 경계 밖 매거진) — 조회수 없음이 정상
            continue
        if any(k in ct for k in ("피드", "사진", "이미지")):
            feed_cnt += 1            # 사진/피드 — 조회수 지표 없음, 확보율 제외
            continue
        if any(k in ct for k in ("위성채널", "온드미디어")):
            internal_cnt += 1        # 내부채널(위성/온드) — 캠페인 아님·불규칙 수집 → 미측정 정상(2026-07-15 사용자 지시, notify_status와 동일 규칙)
            continue
        item = {"account_name": p.get("account_name"), "channel_type": ct, "url": p.get("url"),
                "product_name": p.get("product_name"), "post_id": r["post_id"]}
        if is_ended(p):
            if not has_val:
                ended_miss.append(item)     # 종료 게시물 — 값 없음이 정상
            continue                         # 확보율 분모에서 제외
        if has_val:
            active_nb += 1
            val_nb += 1
        elif has_no_view_metric_host(p.get("url")):
            # 매체가 조회수를 아예 안 준다(카카오 숏폼·네이버·스레드·페북) — 미수집이 정상.
            # 큐는 is_view_capable 로 이미 빼고 있었는데 알림만 몰라서 '미수집(원인 미상)'으로
            # 매일 떴다(2026-09-15 실측: 자곰 카카오 숏폼 1건).
            # ⚠️ 종료 판정 **뒤**에 둔다 — 앞에 두면 이미 종료된 글까지 끌어와 '종료' 집계를
            #    빼앗는다(처음에 그렇게 넣었다가 7건으로 부풀어 잡았다. 실제 활성은 1건).
            no_metric_host_cnt += 1
        elif is_known_uncollectable(p):
            # 액터가 제한·민감으로 막은 글 — 재시도해도 같은 응답이라 매일 재알림할 일이 아니다.
            # ⚠️ 값이 있으면 여기 오지 않는다(위 분기) — 회복된 글을 제외해 버리면 확보율이 부풀고
            #    자가치유(노트 삭제)가 늦은 날 실제 수집 성공이 안 보인다.
            uncollectable_cnt += 1
            uncollectable_posts.append(p)
        else:
            active_nb += 1
            ev = reasons.get(r["post_id"])
            if ev:
                item["reason"] = miss_reason(p, ev)
            real_miss.append(item)           # 활성인데 미수집 — 진짜 문제

    # ⚠️ 2026-08-03 사고: 위 루프는 '어제 측정행이 있는 게시물'만 순회한다. Apify가 not_found를 주면
    #    행 자체가 안 생기므로 그런 게시물은 확인필요에도, 확보율 분모에도 안 들어가 통째로 사라졌다
    #    (IG 접근불가 74건이 4일 연속 "364건 중 364건(100%) · 확인필요 0"으로 보고됨).
    #    → 행이 아예 없는 활성 게시물도 미수집으로 집계한다.
    measured_ids = {r["post_id"] for r in rows}

    # 최근 7일 자동/수기 이력 — '수기로만 관리되는 게시물'을 접근실패로 오분류하지 않기 위해.
    # (예: 이나(인스타) 미러링 글은 값이 전부 수기 입력이라 자동 측정행이 원래 없다)
    week_ago = (datetime.date.fromisoformat(yday) - datetime.timedelta(days=6)).isoformat()
    auto_ids, manual_ids = set(), set()
    # 도달수만 수기로 관리되는 글(매거진·배너)을 가려내기 위한 지표 형태. 판정은
    # channel_kind.is_reach_only_manual_channel() 한 곳에만 두고 여기서는 재료만 모은다.
    auto_play_ids, reach_ids = set(), set()
    frm = 0
    while True:
        pg = get("/rest/v1/post_daily_stats?select=post_id,manual,play_count,reach_count&measured_at=gte.%s&measured_at=lte.%s&order=id.asc&limit=1000&offset=%d" % (week_ago, yday, frm))
        for r in pg:
            (manual_ids if r.get("manual") else auto_ids).add(r["post_id"])
            if r.get("play_count") is not None and not r.get("manual"):
                auto_play_ids.add(r["post_id"])
            if (r.get("reach_count") or 0) > 0:
                reach_ids.add(r["post_id"])
        if len(pg) < 1000: break
        frm += 1000

    norow_miss = []
    manual_only = []
    for p in posts:
        if p["id"] in measured_ids:
            continue
        ct = p.get("channel_type") or ""
        if is_banner_channel(ct, p.get("posted_at")) or p["id"] in reach_only_ids \
                or any(k in ct for k in ("피드", "사진", "이미지", "위성채널", "온드미디어")):
            continue                      # 위 루프와 동일한 제외 규칙(조회수 지표 없음)
        if is_ended(p):
            continue                      # 종료글은 값 없음이 정상
        posted = (p.get("posted_at") or "")[:10]
        created = kst_date(p.get("created_at"))
        if not posted or posted > yday:
            continue                      # 아직 게시 전 → 미측정이 정상
        if created > yday:
            continue                      # 어제 이후 등록분 → 어제 수집 대상이 아님
        if p["id"] not in auto_ids and p["id"] in manual_ids:
            manual_only.append(p)         # 수기 관리 글 — 자동 측정행이 없는 게 정상, 확보율 제외
            continue
        if has_no_view_metric_host(p.get("url")):
            no_metric_host_cnt += 1   # 위 루프와 동일 기준(행이 아예 안 생기는 경우)
            continue
        if is_known_uncollectable(p):
            # 제한·민감으로 막힌 글은 행 자체가 안 생긴다. 위 루프와 같은 기준으로, '정상 미측정'
            # 필터를 전부 통과한 뒤에만 센다 — 앞에 두면 종료·게시전·수기전용까지 섞여 과다 집계된다.
            uncollectable_cnt += 1
            uncollectable_posts.append(p)
            continue
        active_nb += 1
        # 사유는 공용 정본(collector_reasons)으로 — 수집기 기록(게시일 불일치 등) > 삭제 확인 > 접근 실패 일수.
        # 2026-10-20: 수집기가 '게시일 불일치'로 버린 글을 이 리포트만 '원인 미상'으로 보냈다.
        norow_miss.append({"account_name": p.get("account_name"), "channel_type": ct, "url": p.get("url"),
                           "product_name": p.get("product_name"), "post_id": p.get("id"),
                           "reason": miss_reason(p, reasons.get(p.get("id")))})
    real_miss += norow_miss

    # IG 접근불가 검토대상: 3일 연속 not_found로 검토 플래그가 찍힌 미종료 게시물(배너 포함).
    # 상태 기반이라 이미 쌓인 백로그도 매일 다시 보인다(이벤트 알림은 한 번 놓치면 영영 안 보임).
    nf_review = [p for p in posts
                 if (p.get("not_found_streak") or 0) >= 3 and not p.get("ended_at")]

    # 🔗 시트 링크 오류(2026-12-02 사용자 지시): 연동 시트에 있는데 DB에 없어 트래킹이 안 되는 줄.
    #    공유 링크(instagram.com/share/…) 등으로 넣으면 등록도 수집도 안 된 채 조용히 남았다.
    #    시트 읽기 실패는 리포트를 막지 않되, 특이사항에 '점검 실패'로 드러낸다(조용한 실패 금지).
    link_recent, link_old, link_err = [], [], ""
    try:
        from linked_sheet_reader import fetch_linked_sheet_rows
        from sheet_link_errors import find_link_errors
        link_recent, link_old = find_link_errors(
            fetch_linked_sheet_rows(), [p.get("url") for p in posts], now.date())
    except Exception as e:  # noqa: BLE001 — 부가 점검이라 리포트 본 집계는 계속
        link_err = (str(e) or e.__class__.__name__)[:150]
        print("[WARN] 시트 링크 점검 실패:", link_err)

    P = round(100 * val_nb / active_nb) if active_nb else 0
    newN = len(new_times)
    # 대표 '수집 시각'은 대량 배치(정기 자정수집)를 반영해야 함. min은 소수의 당일 조기 측정
    # (그날 새로 추가된 게시물의 저녁 첫 측정 등)에 끌려가 자정 전 시각으로 오표기됨 → 중앙값 사용.
    first = sorted(new_times)[len(new_times) // 2].strftime("%H:%M") if new_times else "--:--"
    success = newN >= 100

    if not success:
        note = "신규 적재 %d건뿐 — GHA 로그 확인" % newN
    elif real_miss or nf_review or link_recent:
        parts = []
        if real_miss:
            parts.append("확인필요(미수집) %d건" % len(real_miss))
        if nf_review:
            parts.append("IG 접근불가 검토대상 %d건" % len(nf_review))
        if link_recent:
            parts.append("시트 링크 오류 %d건" % len(link_recent))
        note = " · ".join(parts) + " — 상세 스레드 참고"
    else:
        note = "없음"
    if link_err:
        note += " · (시트 링크 점검 실패: %s)" % link_err

    status_word = "성공" if success else "실패"
    status_icon = "✅ 성공" if success else "⚠️ 실패"

    watchdog = load_auto_end_watchdog(
        env.get("AUTO_END_WATCHDOG_REPORT", "data/output/auto-end-watchdog.json"),
        env.get("AUTO_END_WATCHDOG_OUTCOME", "success"),
    )

    body = (
        "📊 자정 수집 %s 알림 (%s)\n\n"
        "• %s  %s 수집\n\n"
        "• *측정 대상*: %d건 중 값 확보 %d건(%d%%) · 확인필요 %d건\n"
        "• *측정 제외* (조회수 지표 없음): 위성/온드 %d · 배너 %d · 종료 %d · 피드 %d · 수기 %d · 무지표매체 %d · 수집불가 %d\n"
        "    ◦ IG 접근불가(3일↑ not_found·미종료): %d건\n"
        "• *특이사항*: %s\n"
        "    ◦ %s"
    ) % (status_word, today, status_icon, first, active_nb, val_nb, P, len(real_miss), internal_cnt, b_tot, len(ended_miss), feed_cnt, len(manual_only), no_metric_host_cnt, uncollectable_cnt, len(nf_review), note, watchdog["line"])

    thread = None
    sections = []
    if watchdog.get("count"):
        lines = ["🚨 자동종료 누락 대상 %d건" % watchdog["count"]]
        for i, item in enumerate(watchdog.get("items", [])[:30], 1):
            lines.append("%d. %s · %s · 게시 %s · %s일 경과\n   %s" % (
                i,
                item.get("account_name") or "계정명 미등록",
                item.get("channel_type") or "-",
                item.get("posted_at") or "-",
                item.get("age_days") if item.get("age_days") is not None else "?",
                item.get("url") or "-",
            ))
        if watchdog["count"] > 30:
            lines.append("... 외 %d건" % (watchdog["count"] - 30))
        sections.append("\n".join(lines))
    if real_miss:
        lines = ["⚠️ 확인필요 — 활성 게시물인데 조회수 미수집 (%s 측정) %d건\n" % (yday, len(real_miss))]
        bursts = account_burst_lines(real_miss)   # 한 계정 글이 한꺼번에 사라졌으면 먼저 한 줄로
        if bursts:
            lines += bursts + [""]
        for i, f in enumerate(real_miss, 1):
            tail = "  [%s]" % f["reason"] if f.get("reason") else ""
            lines.append("%d. %s · %s%s\n   %s" % (i, f.get("account_name") or "계정명 미등록", f.get("channel_type") or "-", tail, f.get("url") or "-"))
        sections.append("\n".join(lines))
    # 🔁 '수집 불가' 태깅이 영구 침묵이 되지 않게 — 오래 값이 안 돌아온 것만 다시 띄운다.
    #    태깅되면 재시도 큐·워치독·이 리포트 목록에서 모두 빠지고, 수기 입력 이력이 있으면
    #    자동종료(나이 규칙)까지 면제된다 → 사람이 손대지 않으면 활성으로 영원히 남는다.
    #    ⚠️ 여기서 자동 종료하지 않는다(살아 있는 글을 닫으면 되돌리기 어렵다). 다시 보여줄 뿐.
    stuck = []
    if uncollectable_posts:
        last_seen = {}
        ids = [p["id"] for p in uncollectable_posts]
        for i in range(0, len(ids), 50):
            batch = ",".join(ids[i:i + 50])
            frm = 0
            while True:
                pg = get("/rest/v1/post_daily_stats?select=post_id,measured_at,play_count,reach_count"
                         "&post_id=in.(%s)&order=id.asc&limit=1000&offset=%d" % (batch, frm))
                for r in pg:
                    if r.get("play_count") is None and r.get("reach_count") is None:
                        continue            # 값 없는 행은 '마지막으로 값이 있던 날'이 아니다
                    d = str(r.get("measured_at"))[:10]
                    if d > last_seen.get(r["post_id"], ""):
                        last_seen[r["post_id"]] = d
                if len(pg) < 1000: break
                frm += 1000
        stuck = stuck_uncollectable(uncollectable_posts, last_seen, yday)
    if stuck:
        sections.append(chr(10).join(stale_lines(stuck)))
    if nf_review:
        lines = ["🚨 IG 접근불가 검토대상 %d건 — 3일 이상 not_found. 자동 종료하지 않았습니다.\n"
                 "   삭제/비공개면 종료 처리, 아니면 URL 확인이 필요합니다. (누적 조회수는 마지막 실측에서 정지)\n" % len(nf_review)]
        for i, p in enumerate(sorted(nf_review, key=lambda x: -(x.get("not_found_streak") or 0))[:30], 1):
            lines.append("%d. %s · %s · %d일 연속\n   %s" % (
                i, p.get("account_name") or "계정명 미등록", p.get("channel_type") or "-",
                p.get("not_found_streak") or 0, p.get("url") or "-"))
        if len(nf_review) > 30:
            lines.append("... 외 %d건" % (len(nf_review) - 30))
        sections.append("\n".join(lines))
    if link_recent:
        from sheet_link_errors import section_text
        sections.append(section_text(link_recent, link_old))
    if sections:
        thread = "\n\n".join(sections)

    # 2026-10-19 스레드 형식(최서은 요청 "손익트래커봇처럼"): 채널엔 제목 한 줄만, 내용은 댓글.
    #   확인할 게 있으면 제목에 건수를 붙이고 요약 댓글에 담당자를 태그한다(정상일엔 태그 없음 — 매일 울리면 묻힌다).
    attention = (watchdog.get("count") or 0) + len(real_miss) + len(stuck) + len(nf_review) + len(link_recent)
    title = report_title(status_word, today, attention)
    summary = body.split("\n", 1)[1].lstrip("\n") if "\n" in body else body
    if attention or not success:
        # 태그 = 확인 필요 글들의 제품 담당(파인트/쫀득바). 제품 모름·실패일은 두 팀 전원.
        products = [i.get("product_name") for i in (real_miss + nf_review + stuck + link_recent + (watchdog.get("items") or []))]
        summary = mention_prefix(env, products if success else None) + "\n" + summary

    print("===== 제목(채널) =====")
    print(title)
    print("===== 본문(댓글 1) =====")
    print(body)
    if thread:
        print("\n===== 실패 스레드 =====")
        print(thread)
    print("\n(measured_at=%s, 전체행 %d, newN=%d, send=%s)" % (yday, len(rows), newN, do_send))

    if not do_send:
        print("\n[dry-run] 발송 안 함. 실제 발송하려면 --send")
        return 0

    if not TOK:
        print("ERROR: INJIBOT_SLACK_TOKEN 없음 → 발송 스킵")
        return 1

    def post(payload):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            "https://slack.com/api/chat.postMessage", data=data,
            headers={"Authorization": "Bearer " + TOK, "Content-Type": "application/json; charset=utf-8"})
        return json.load(urllib.request.urlopen(req, timeout=20))

    # 재발방지(2026-08-28): 대상일 수집이 끝나기 전에는 발송하지 않는다. 자세한 배경은
    #   collection_ran_for_date() 주석 참고. 보류돼도 리포트가 사라지지 않도록
    #   cron-daily-collect가 수집 완료 후(리포트 첫 슬롯 이후일 때만) 이 워크플로를 dispatch한다.
    #   ⚠️ 조회 실패(판정 불가)는 **발송**한다 — '누락 < 중복' 원칙, idempotency와 동일 정책.
    #   --force(정정 재발송)는 게이트도 건너뛴다.
    gh_token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if do_send and not force and gh_token:
        repo = os.environ.get("GITHUB_REPOSITORY", "kyeongwon-sweet/influencer-seeding")
        runs = fetch_collect_runs(repo, gh_token, yday)
        if runs is not None and not collection_ran_for_date(runs, yday):
            print(f"[collect-gate] {yday} 수집 성공 실행 없음 → 발송 보류"
                  " (수집 완료 후 cron-daily-collect가 다시 dispatch합니다)")
            return 0

    # 재발방지(2026-08-27): 리포트를 여러 시각(06:38·07:38·08:38 KST 크론)에 중복 트리거해도
    #   하루 1회만 발송. 같은 날 제목("자정 수집 … 알림 (today)")이 채널에 이미 있으면 생략.
    #   조회 실패(스코프/네트워크) 시엔 '누락 < 중복' 원칙으로 그대로 발송한다. --force면 무시.
    #   ⚠️ 2026-12-02: 판정은 스레드 찾기와 같은 find_report_ts(제목 형식만 인정) 한 곳에서 한다.
    #     본문 어디든 '자정 수집'+'(오늘)'이 있으면 보고로 보던 옛 판정이 04:46 경보 안내문을
    #     오늘 보고로 오인해, 그날 보고가 통째로 생략됐다.
    if not force:
        try:
            hreq = urllib.request.Request(
                "https://slack.com/api/conversations.history?channel=%s&limit=100" % CHANNEL,
                headers={"Authorization": "Bearer " + TOK})
            hist = json.load(urllib.request.urlopen(hreq, timeout=20))
            if hist.get("ok"):
                if find_report_ts(hist.get("messages") or [], today):
                    print("[idempotency] 오늘(%s) 리포트 이미 채널에 있음 → 발송 생략" % today)
                    return 0
            else:
                print("[idempotency] history 조회 실패(%s) → 발송 진행(누락<중복)" % hist.get("error"))
        except Exception as e:
            print("[idempotency] 예외(%s) → 발송 진행" % e)

    r1 = post({"channel": CHANNEL, "text": title})
    print("\n제목 발송:", {k: r1.get(k) for k in ("ok", "error", "ts")})
    if r1.get("ok"):
        r2 = post({"channel": CHANNEL, "thread_ts": r1["ts"], "text": summary})
        print("요약 댓글:", {k: r2.get(k) for k in ("ok", "error", "ts")})
        if thread:
            r3 = post({"channel": CHANNEL, "thread_ts": r1["ts"], "text": thread})
            print("상세 댓글:", {k: r3.get(k) for k in ("ok", "error", "ts")})
    return 0

if __name__ == "__main__":
    sys.exit(main())
