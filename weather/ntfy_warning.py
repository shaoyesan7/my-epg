#!/usr/bin/env python3
"""QWeather warning watcher for Dandong.

Run every 2h (07:00-21:00 Asia/Shanghai) by the warning-watch workflow.
Pushes to ntfy ONLY when the active-warning set changes (new warning or a
changed set); silent otherwise. The last-seen set is kept in
weather/warning_state.txt inside the repo checkout; the workflow commits
it back when it changes. When all warnings clear, the state resets
silently (no "all clear" push).

Env: NTFY_TOPIC (dry-run print when unset), QWEATHER_HOST / QWEATHER_KEY
     (both required — without them there is nothing to watch; exit 0).
Stdlib only.
"""
import gzip
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
STATE_FILE = os.environ.get(
    "WARNING_STATE", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "warning_state.txt"))
UA = {"User-Agent": "ntfy-warning/1.0"}


def fetch_qw_json(url):
    req = urllib.request.Request(
        url, headers={**UA, "Accept-Encoding": "gzip"})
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
    data = json.loads(raw.decode("utf-8"))
    if str(data.get("code")) != "200":
        raise RuntimeError(f"qweather code={data.get('code')}")
    return data


def debug_sweep(host, key, loc_id):
    """When warning/now refuses the primary request shape, try the other
    plausible shapes once and log each outcome — turns one run into a
    discriminating test instead of a guessing loop."""
    import urllib.error
    shapes = [
        ("header-auth", f"https://{host}/v7/warning/now?location={loc_id}",
         {"X-QW-Api-Key": key}),
        ("coordinates", f"https://{host}/v7/warning/now?location=124.3834,40.1296&key={key}",
         {}),
        ("with-lang", f"https://{host}/v7/warning/now?location={loc_id}&key={key}&lang=zh",
         {}),
    ]
    for name, url, extra in shapes:
        try:
            req = urllib.request.Request(
                url, headers={**UA, "Accept-Encoding": "gzip", **extra})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
            data = json.loads(raw.decode("utf-8"))
            print(f"debug [{name}]: OK code={data.get('code')} "
                  f"warnings={len(data.get('warning', []))}")
        except urllib.error.HTTPError as e:
            raw = e.read()
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            print(f"debug [{name}]: HTTP {e.code} "
                  f"body={raw.decode('utf-8', 'replace')[:200]}")
        except Exception as exc:  # noqa: BLE001
            print(f"debug [{name}]: {exc}")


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
        geo = fetch_qw_json(
            f"https://{host}/geo/v2/city/lookup?location=%E4%B8%B9%E4%B8%9C"
            f"&adm=%E8%BE%BD%E5%AE%81&key={key}")
        loc_id = geo["location"][0]["id"]
        data = fetch_qw_json(f"https://{host}/v7/warning/now?location={loc_id}&key={key}")
    except Exception as exc:  # noqa: BLE001 - a refused API must not fail the run
        print(f"warning check failed: {exc}")
        try:
            debug_sweep(host, key, loc_id)
        except Exception as exc2:  # noqa: BLE001
            print(f"debug sweep failed: {exc2}")
        return
    warnings = [w for w in data.get("warning", []) if w.get("title")]
    active_key = "|".join(sorted(
        (w.get("id") or w.get("title", "")) for w in warnings))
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
    for w in warnings:
        lines.append(f"⚠️ {w['title']}")
        meta = " · ".join(x for x in [w.get("sender", ""), w.get("pubTime", "")] if x)
        if meta:
            lines.append(meta)
        text = (w.get("text") or "").strip()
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
