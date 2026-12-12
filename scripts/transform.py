#!/usr/bin/env python3
"""
Fetch sports data from main API and transform to File-2 format.
Output: tonight-events.json (same schema as LiveZoneTV style)
"""

import json
import os
import sys
import re
import requests
from datetime import datetime, timezone, timedelta

# ---------- CONFIG ----------
SOURCE_URL = os.getenv(
    "SOURCE_URL",
    "https://raw.githubusercontent.com/sm-monirulislam/Upcoming-and-Live-Sports-Data/refs/heads/main/Sports_data.json"
)
OUTPUT_FILE = os.getenv("OUTPUT_FILE", "tonight-events.json")
TELEGRAM_CHANNEL = "https://t.me/LiveZoneTV"
BD_TZ = timezone(timedelta(hours=6))  # Asia/Dhaka UTC+6
DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 10; SM-G975F) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/119.0.0.0 Mobile Safari/537.36"
)
REQUEST_TIMEOUT = 30


# ---------- HELPERS ----------
def fetch_source(url: str) -> dict:
    """Download the source JSON (with retry)."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; SportsBot/1.0)"}
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"[warn] fetch attempt {attempt+1} failed: {e}", file=sys.stderr)
    raise RuntimeError(f"Failed to fetch source after retries: {last_err}")


def parse_iso_to_bd(iso_str: str) -> str:
    """2026-12-12T08:00:19.000Z -> 12/12/2026 02:00:00 PM (UTC+6)"""
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        dt_bd = dt.astimezone(BD_TZ)
        return dt_bd.strftime("%d/%m/%Y %I:%M:%S %p")
    except Exception:
        return iso_str


def now_bd_str() -> str:
    return datetime.now(BD_TZ).strftime("%d/%m/%Y %I:%M:%S %p")


def split_url_extras(url: str):
    """
    Source URLs may embed headers like:
      https://x/y.m3u8|User-Agent=Mozilla&Referer=https://foo
    Return (clean_url, user_agent, referer).
    """
    ua = None
    ref = None
    if "|" in url:
        clean, extras = url.split("|", 1)
        # extras may contain "User-Agent=...&Referer=...&Origin=..."
        for part in re.split(r"[&|]", extras):
            if part.lower().startswith("user-agent="):
                ua = part.split("=", 1)[1]
            elif part.lower().startswith("referer="):
                ref = part.split("=", 1)[1]
        return clean.strip(), ua, ref
    return url.strip(), ua, ref


def convert_stream(src: dict) -> dict:
    """File-1 source -> File-2 stream."""
    raw_url = src.get("streamURL", "")
    clean_url, ua_from_url, ref_from_url = split_url_extras(raw_url)

    stream = {
        "channel_name": src.get("title", "stream"),
        "stream_url": clean_url,
        "user_agent": ua_from_url or DEFAULT_UA,
    }
    if ref_from_url:
        stream["referer"] = ref_from_url

    # DRM clearKeys {kid: key} -> "kid:key"
    if src.get("drm") and isinstance(src.get("clearKeys"), dict) and src["clearKeys"]:
        kid, key = next(iter(src["clearKeys"].items()))
        stream["drm_key"] = f"{kid}:{key}"

    return stream


def event_to_match(ev: dict) -> dict:
    """File-1 event -> File-2 match."""
    status_raw = (ev.get("status") or "").lower()
    if status_raw == "live":
        status = "LIVE"
    elif status_raw in ("upcoming", "scheduled"):
        status = "UPCOMING"
    else:
        status = "ENDED"

    streams = [convert_stream(s) for s in (ev.get("sources") or [])]

    teamA = (ev.get("teamA") or {}).get("name") or ev.get("homeTeam", "")
    teamB = (ev.get("teamB") or {}).get("name") or ev.get("awayTeam", "")
    logoA = (ev.get("teamA") or {}).get("logo") or ev.get("homeLogo", "")
    logoB = (ev.get("teamB") or {}).get("logo") or ev.get("awayLogo", "")

    return {
        "status": status,
        "Category": ev.get("sport", "Unknown"),
        "event_name": ev.get("title", ""),
        "eventInfo": {
            "teamA": teamA,
            "teamB": teamB,
            "teamAFlag": logoA,
            "teamBFlag": logoB,
            "eventName": ev.get("eventType", ""),
            "event_logo": ev.get("logo", ""),
            "startTime": parse_iso_to_bd(ev.get("startTime", "")),
        },
        "streams": streams,
        "id": f"evt_{ev.get('id', '')}",
        "isHot": bool(ev.get("isHot", False)),
    }


def transform(old: dict) -> dict:
    matches = []
    for bucket in ("live", "upcoming", "recent"):
        for ev in old.get(bucket) or []:
            matches.append(event_to_match(ev))

    live_n = sum(1 for m in matches if m["status"] == "LIVE")
    upcoming_n = sum(1 for m in matches if m["status"] == "UPCOMING")
    ended_n = sum(1 for m in matches if m["status"] == "ENDED")

    return {
        "name": old.get("name", "Live and Upcoming Sports Data"),
        "telegram_channel": old.get("telegram_channel", TELEGRAM_CHANNEL),
        "last_update_time": now_bd_str(),
        "total_matches": len(matches),
        "live_match": live_n,
        "upcoming_match": upcoming_n,
        "ended_match": ended_n,
        "matches": matches,
    }


# ---------- MAIN ----------
def main() -> int:
    print(f"[info] fetching: {SOURCE_URL}")
    src = fetch_source(SOURCE_URL)
    print(
        f"[info] source ok: live={len(src.get('live') or [])} "
        f"upcoming={len(src.get('upcoming') or [])} "
        f"recent={len(src.get('recent') or [])}"
    )

    out = transform(src)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(
        f"[ok] wrote {OUTPUT_FILE}: total={out['total_matches']} "
        f"live={out['live_match']} upcoming={out['upcoming_match']} "
        f"ended={out['ended_match']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
