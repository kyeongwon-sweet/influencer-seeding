"""Authenticated reader for the private linked Google Sheet.

The server route owns the Google service-account credential. GitHub jobs only
receive CRON_SECRET and cannot select another spreadsheet or range.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def fetch_linked_sheet_payload(timeout: int = 120) -> dict[str, Any]:
    app_url = _required_env("APP_URL").rstrip("/")
    secret = _required_env("CRON_SECRET")
    request = urllib.request.Request(
        f"{app_url}/api/ops/linked-sheet-values",
        headers={
            "Authorization": f"Bearer {secret}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload: Any = json.load(response)
    except urllib.error.HTTPError as e:
        # 서버가 사유를 JSON {"error": ...}로 준다(시트 API 오류 등). 상태코드만 남기면 원인을 못 찾는다(2026-12-02 502).
        try:
            detail = " ".join(str(json.loads(e.read().decode("utf-8", "replace")).get("error") or "").split())[:300]
        except Exception:  # noqa: BLE001
            detail = ""
        raise RuntimeError(f"Linked-sheet API HTTP {e.code}" + (f": {detail}" if detail else "")) from e

    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise RuntimeError("Linked-sheet API returned an invalid response")
    return payload


def fetch_linked_sheet_rows(timeout: int = 120) -> list[list[str]]:
    payload = fetch_linked_sheet_payload(timeout)
    values = payload.get("values")
    if not isinstance(values, list):
        raise RuntimeError("Linked-sheet API response is missing values")

    rows: list[list[str]] = []
    for row in values:
        if not isinstance(row, list):
            raise RuntimeError("Linked-sheet API returned a non-row value")
        rows.append(["" if cell is None else str(cell) for cell in row])
    return rows
