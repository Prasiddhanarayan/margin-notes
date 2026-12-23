"""Read-only connection smoke test for Margin Notes (Gemini, Google Sheets, Instagram)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]


def check_gemini() -> bool:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("[SKIP] Gemini: GEMINI_API_KEY is empty in .env")
        return False
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents="Reply with the single word: OK",
        )
        print(f"[PASS] Gemini (gemini-2.5-flash): {resp.text.strip()!r}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Gemini: {exc}")
        return False


def check_sheets() -> bool:
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    sa_path = REPO_ROOT / os.getenv("GOOGLE_SA_JSON_PATH", "secrets/sa.json").strip()
    if not sheet_id:
        print("[SKIP] Google Sheets: GOOGLE_SHEET_ID is empty in .env")
        return False
    if not sa_path.exists():
        print(f"[SKIP] Google Sheets: Service Account JSON missing at {sa_path}")
        return False
    try:
        import gspread

        gc = gspread.service_account(filename=str(sa_path))
        sh = gc.open_by_key(sheet_id)
        ws = sh.worksheet("Topics")
        row1 = ws.row_values(1)
        print(f"[PASS] Google Sheets ({sh.title}): Topics Row 1 = {row1}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Google Sheets: {exc}")
        return False


def check_youtube_files() -> bool:
    yt_client = REPO_ROOT / os.getenv("YT_CLIENT_JSON_PATH", "secrets/yt_client.json").strip()
    if yt_client.exists():
        print(f"[PASS] YouTube OAuth client file found: {yt_client}")
        return True
    print(f"[SKIP] YouTube OAuth client missing at {yt_client}")
    return False


def check_instagram() -> bool:
    ig_user_id = os.getenv("IG_USER_ID", "").strip()
    ig_token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not ig_user_id or not ig_token:
        print("[SKIP] Instagram: IG_USER_ID or IG_ACCESS_TOKEN is empty in .env")
        return False
    try:
        import requests

        resp = requests.get(
            f"https://graph.facebook.com/v21.0/{ig_user_id}",
            params={"fields": "id,username", "access_token": ig_token},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        print(f"[PASS] Instagram: id={data.get('id')} username={data.get('username')}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Instagram: {exc}")
        return False


def main() -> int:
    load_dotenv(REPO_ROOT / ".env")
    results = [
        check_gemini(),
        check_sheets(),
        check_youtube_files(),
        check_instagram(),
    ]
    passed = sum(results)
    print(f"\nSummary: {passed}/{len(results)} checks passed.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
