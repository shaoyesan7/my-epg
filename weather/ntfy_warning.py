#!/usr/bin/env python3
"""QWeather warning watcher for Dandong.

Run every 2h (07:00-21:00 Asia/Shanghai) by the warning-watch workflow.
Pushes to ntfy ONLY when the active-warning set changes (new warning or a
changed set); silent otherwise. The last-seen set is kept in
weather/warning_state.txt inside the repo checkout; the workflow commits
it back when it changes. When all warnings clear, the state resets
silently (no "all clear" push).

Uses the current Warning API (/weatheralert/v1/current/{lat}/{lon}) —
the old /v7/warning/now endpoint is deprecated and refuses new projects.

Env: NTFY_TOPIC (dry-run print when unset), QWEATHER_HOST / QWEATHER_KEY
     (both required — without them there is nothing to watch; exit 0).
Stdlib only.
"""
import gzip
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
LAT, LON = 40.1296, 124.3834  # Dandong
STATE_FILE = os.environ.get(
    "WARNING_STATE", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "warning_state.txt"))
UA = {"User-Agent": "ntfy-warning/1.0"}


def fetch_qw_json(url, key=None):
    """v1-envelope fetch: no "code" field; HTTP status carries errors."""
    headers = {**UA, "Accept-Encoding": "gzip"}
    if key:
        headers["X-QW-Api-Key"] = key
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        body = raw.decode("utf-8", "replace")[:300]
        raise RuntimeError(
            f"HTTP {e.code} url={url.split('?')[0]} body={body}") from e
    return json.loads(raw.decode("utf-8"))


def read_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def write_state(value):
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        fh.write(value)


def main():
    host = os.environ.get("QWEATHER_HOST", "").strip()
    key = os.environ.get("QWEATHER_KEY", "").strip()
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not host or not key:
        print("qweather not configured; nothing to watch")
        return
    try:
        data = fetch_qw_json(
            f"https://{host}/weatheralert/v1/current/{LAT:.2f}/{LON:.2f}"
            f"?localTime=true&lang=zh&key={key}", key=key)
    except Exception as exc:  # noqa: BLE001 - a refused API must not fail the run
        print(f"warning check failed: {exc}")
        return
    warnings = [a for a in data.get("alerts", [])
                if a.get("headline")
                and (a.get("messageType") or {}).get("code") != "cancel"]
    active_key = "|".join(sorted(
        (a.get("id") or a["headline"]) for a in warnings))
    prev = read_state()

    if not warnings:
        if prev:
            write_state("")
            print("warnings cleared; state reset")
        else:
            print("no active warning")
        return
    if active_key == prev:
        print("warning unchanged; skip")
        return

    now = datetime.now(TZ)
    lines = [f"{now:%Y/%m/%d %H:%M}"]
    for a in warnings:
        lines.append(f"⚠️ {a['headline']}")
        meta = " · ".join(x for x in [a.get("senderName", ""),
                                      a.get("issuedTime", "")] if x)
        if meta:
            lines.append(meta)
        text = (a.get("description") or "").strip()
        if text:
            lines.append(text[:280])
        lines.append("")
    body = "\n".join(lines).strip()
    title = "丹东天气预警"
    if not topic:
        print("[DRY RUN] would push:\n")
        print("TITLE:", title)
        print(body)
        write_state(active_key)
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=body.encode("utf-8"),
        headers={**UA, "Title": title.encode("utf-8"),
                 "Tags": "warning", "Priority": "high"},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        print("ntfy response:", resp.read().decode("utf-8")[:200])
    write_state(active_key)
    print("warning pushed; state updated")


if __name__ == "__main__":
    main()
