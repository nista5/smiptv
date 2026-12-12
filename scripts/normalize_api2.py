#!/usr/bin/env python3
"""
API2 Normalizer
===============
Raw API2  : https://raw.githubusercontent.com/sm-monirulislam/Upcoming-and-Live-Sports-Data/refs/heads/main/Sports_data.json
Output    : output/Sports_data.json  (master format, DD/MM/YYYY, id assigned, drm_key merged)

এই script যা যা করে:
  1. startTime: "YYYY-MM-DD HH:MM:SS AM/PM" → "DD/MM/YYYY HH:MM:SS AM/PM"
  2. streams: kid/key → drm_key ("kid:key"), kid/key removed
  3. id: missing হলে hash-based evt_xxxxxxxxxxxx assign
  4. placeholder event (teamA == teamB) বাদ
  5. telegram_channel / owner: master-এর নিজের value দিয়ে replace
  6. ended_match field যোগ (count)
"""

import hashlib
import json
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


# ============================================================
# CONFIG
# ============================================================

API2_URL = (
    "https://raw.githubusercontent.com/"
    "sm-monirulislam/Upcoming-and-Live-Sports-Data/"
    "refs/heads/main/Sports_data.json"
)

OUTPUT_FILE = "output/Sports_data.json"

# master output-এর metadata
OUTPUT_NAME = "Live and Upcoming Sports Data"
OUTPUT_OWNER = "LiveZoneTV"
OUTPUT_TELEGRAM = "https://t.me/LiveZoneTV"

# time formats
RAW_FORMAT = "%Y-%m-%d %I:%M:%S %p"      # API2 raw
MASTER_FORMAT = "%d/%m/%Y %I:%M:%S %p"   # master


# ============================================================
# HELPERS
# ============================================================

def fetch_json(url):
    req = Request(url, headers={"User-Agent": "api2-normalizer/1.0"})
    with urlopen(req, timeout=30) as resp:
        return json.load(resp)


def normalize_text(value):
    if value is None:
        return ""
    value = str(value).strip().lower()
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"\s+vs\.?\s+", " vs ", value)
    value = re.sub(r"[^a-z0-9\s]", "", value)
    return re.sub(r"\s+", " ", value).strip()


def normalize_team_name(name):
    if name is None:
        return ""
    s = str(name).strip().lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def generate_event_id(match):
    if not isinstance(match, dict):
        return "evt_unknown"
    category = normalize_text(match.get("Category", ""))
    event_name = normalize_text(match.get("event_name", ""))
    info = match.get("eventInfo", {}) or {}
    team_a = normalize_team_name(info.get("teamA", ""))
    team_b = normalize_team_name(info.get("teamB", ""))
    tournament = normalize_text(info.get("eventName", ""))
    parts = [category, team_a, team_b, tournament]
    identity = "|".join(p for p in parts if p)
    if not identity:
        identity = "|".join(p for p in [category, event_name] if p)
    if not identity:
        identity = "unknown_event"
    h = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
    return f"evt_{h}"


def join_kid_key(kid, key):
    if kid and key:
        return f"{str(kid).strip()}:{str(key).strip()}"
    return None


def is_placeholder(match):
    """teamA == teamB হলে placeholder, বাদ দাও।"""
    info = match.get("eventInfo", {}) or {}
    ta = normalize_team_name(info.get("teamA", ""))
    tb = normalize_team_name(info.get("teamB", ""))
    return bool(ta) and ta == tb


def normalize_start_time(raw):
    """YYYY-MM-DD → DD/MM/YYYY। ইতিমধ্যে DD/MM/YYYY হলে as-is।"""
    if not raw:
        return raw
    s = str(raw).strip()
    # try YYYY-MM-DD
    try:
        dt = datetime.strptime(s, RAW_FORMAT)
        return dt.strftime(MASTER_FORMAT)
    except (ValueError, TypeError):
        pass
    # try DD/MM/YYYY (already master)
    try:
        datetime.strptime(s, MASTER_FORMAT)
        return s
    except (ValueError, TypeError):
        pass
    return s  # unparseable, as-is


# ============================================================
# NORMALIZE ONE MATCH
# ============================================================

def normalize_match(match):
    if not isinstance(match, dict):
        return None

    out = {
        "status": str(match.get("status", "UPCOMING")).strip().upper() or "UPCOMING",
        "Category": str(match.get("Category", "Other")).strip() or "Other",
        "event_name": str(match.get("event_name", "Unknown Event")).strip(),
        "eventInfo": {},
        "streams": [],
        "isHot": bool(match.get("isHot", False)),
    }

    info = match.get("eventInfo", {}) or {}
    if isinstance(info, dict):
        out["eventInfo"] = {
            "teamA": str(info.get("teamA", "")).strip(),
            "teamB": str(info.get("teamB", "")).strip(),
            "teamAFlag": str(info.get("teamAFlag", "")).strip(),
            "teamBFlag": str(info.get("teamBFlag", "")).strip(),
            "eventName": str(info.get("eventName", "")).strip(),
            "event_logo": str(info.get("event_logo", "")).strip(),
            "startTime": normalize_start_time(info.get("startTime", "")),
        }

    # streams
    for s in match.get("streams", []) or []:
        if not isinstance(s, dict):
            continue
        url = str(s.get("stream_url", "")).strip()
        if not url:
            continue
        out_s = {
            "channel_name": str(s.get("channel_name", "")).strip(),
            "stream_url": url,
        }
        # referer / user_agent
        ref = str(s.get("referer", "")).strip()
        if ref:
            out_s["referer"] = ref
        ua = str(s.get("user_agent", "")).strip()
        if ua:
            out_s["user_agent"] = ua
        # DRM: kid/key → drm_key, অথবা existing drm_key
        dk = str(s.get("drm_key", "")).strip()
        if not dk:
            dk = join_kid_key(s.get("kid"), s.get("key"))
        if dk:
            out_s["drm_key"] = dk
        out["streams"].append(out_s)

    # id
    out["id"] = str(match.get("id", "")).strip() or generate_event_id(out)

    return out


# ============================================================
# MAIN
# ============================================================

def main():
    output_file = sys.argv[1] if len(sys.argv) > 1 else OUTPUT_FILE
    Path(output_file).parent.mkdir(parents=True, exist_ok=True)

    print("=" * 70)
    print("API2 NORMALIZER")
    print("=" * 70)

    try:
        print(f"[FETCH] {API2_URL}")
        data = fetch_json(API2_URL)
        raw_matches = data.get("matches", []) if isinstance(data, dict) else []
        print(f"  Raw matches: {len(raw_matches)}")

        normalized = []
        skipped_placeholder = 0
        for m in raw_matches:
            n = normalize_match(m)
            if n is None:
                continue
            if is_placeholder(n):
                skipped_placeholder += 1
                continue
            normalized.append(n)

        print(f"[NORMALIZE] Kept: {len(normalized)}")
        print(f"[NORMALIZE] Placeholder (teamA==teamB) skipped: {skipped_placeholder}")

        # status counts
        live = sum(1 for m in normalized if m.get("status") == "LIVE")
        upcoming = sum(1 for m in normalized if m.get("status") == "UPCOMING")
        ended = sum(1 for m in normalized if m.get("status") == "ENDED")

        now = datetime.now()
        out = {
            "name": OUTPUT_NAME,
            "owner": OUTPUT_OWNER,
            "telegram_channel": OUTPUT_TELEGRAM,
            "last_update_time": now.strftime("%I:%M:%S %p %d-%m-%Y"),
            "total_matches": len(normalized),
            "live_match": live,
            "upcoming_match": upcoming,
            "ended_match": ended,
            "matches": normalized,
        }

        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
            f.write("\n")

        print("=" * 70)
        print("SUMMARY")
        print("=" * 70)
        print(f"Total   : {len(normalized)}")
        print(f"LIVE    : {live}")
        print(f"UPCOMING: {upcoming}")
        print(f"ENDED   : {ended}")
        print(f"Output  : {output_file}")
        print("=" * 70)

        return 0

    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
