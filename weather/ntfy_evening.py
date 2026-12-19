#!/usr/bin/env python3
"""Evening 21:00 (Asia/Shanghai) ntfy push: tonight + tomorrow preview.

QWeather-first (7d + 72h hourly + tomorrow's life indices + warnings),
Open-Meteo fallback for the core lines.
Env: NTFY_TOPIC (dry-run print when unset), QWEATHER_HOST / QWEATHER_KEY.
Stdlib only.
"""
import gzip
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
LAT, LON = 40.1296, 124.3834  # Dandong
UA = {"User-Agent": "ntfy-evening/1.0"}


def fetch_qw_json(url, key=None, check_code=True):
    headers = {**UA, "Accept-Encoding": "gzip"}
    if key:
        headers["X-QW-Api-Key"] = key
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    data = json.loads(raw.decode("utf-8"))
    if check_code and str(data.get("code")) != "200":
        raise RuntimeError(f"qweather code={data.get('code')} url={url.split('?')[0]}")
    return data


def qw_emoji(text):
    t = text or ""
    if "雷" in t:
        return "⛈"
    if "雪" in t:
        return "🌨"
    if "雨" in t:
        return "🌧"
    if "雾" in t or "霾" in t:
        return "🌫"
    if "阴" in t:
        return "☁️"
    if "多云" in t:
        return "⛅"
    if "晴" in t:
        return "☀️"
    return "🌤"


def qw_lines(host, key):
    geo = fetch_qw_json(
        f"https://{host}/geo/v2/city/lookup?location=%E4%B8%B9%E4%B8%9C"
        f"&adm=%E8%BE%BD%E5%AE%81&key={key}")
    loc_id = geo["location"][0]["id"]
    daily = fetch_qw_json(f"https://{host}/v7/weather/7d?location={loc_id}&key={key}")["daily"]
    hourly = fetch_qw_json(f"https://{host}/v7/weather/72h?location={loc_id}&key={key}")["hourly"]
    d0, d1 = daily[0], daily[1]

    def day_pop(date_str):
        pops = [int(h["pop"]) for h in hourly
                if h["fxTime"][:10] == date_str and h.get("pop") is not None]
        return max(pops) if pops else 0

    def day_text(d):
        return d["textDay"] if d["textDay"] == d["textNight"] else \
            f"{d['textDay']}转{d['textNight']}"

    pop1 = day_pop(d1["fxDate"])
    lines = [
        "🌙 晚间天气 · 丹东（和风）",
        f"今晚 {qw_emoji(d0['textNight'])} {d0['textNight']}，最低 {d0['tempMin']}°C",
        f"➡️ 明日 {qw_emoji(d1['textDay'])} {day_text(d1)}，"
        f"{d1['tempMin']}~{d1['tempMax']}°C，☂️ {pop1}%",
    ]
    try:
        idx = fetch_qw_json(
            f"https://{host}/v7/indices/3d?location={loc_id}&type=0&key={key}")
        want = {"3": "穿衣", "5": "紫外线"}
        found = {}
        for it in idx.get("daily", []):
            if it.get("date") == d1["fxDate"] and it.get("type") in want:
                found[it["type"]] = it.get("category", "")
        parts = [f"{want[t]}：{found[t]}" for t in ("3", "5") if t in found]
        if parts:
            lines.append("🧥 明日" + "｜".join(parts))
    except Exception as exc:  # noqa: BLE001 - optional block
        print(f"indices failed: {exc}", file=sys.stderr)
    if pop1 >= 40:
        lines.append("🌂 明日雨水概率不小，出门记得带伞")
    elif pop1 <= 10:
        lines.append("🌂 明日基本无雨，放心出门")
    try:
        w = fetch_qw_json(
            f"https://{host}/weatheralert/v1/current/{LAT:.2f}/{LON:.2f}"
            f"?localTime=true&lang=zh&key={key}", key=key, check_code=False)
        for a in w.get("alerts", []):
            if (a.get("messageType") or {}).get("code") == "cancel":
                continue
            if a.get("headline"):
                lines.append(f"⚠️ 预警：{a['headline']}")
    except Exception as exc:  # noqa: BLE001 - optional block
        print(f"warning failed: {exc}", file=sys.stderr)
    return lines


def om_lines():
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={LAT}&longitude={LON}"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,"
        "precipitation_probability_max"
        "&timezone=Asia%2FShanghai&forecast_days=2"
    )
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as resp:
        w = json.loads(resp.read().decode("utf-8"))
    day = w["daily"]
    return [
        "🌙 晚间天气 · 丹东（Open-Meteo）",
        f"今晚最低 {round(day['temperature_2m_min'][0])}°C",
        f"➡️ 明日 {round(day['temperature_2m_min'][1])}~"
        f"{round(day['temperature_2m_max'][1])}°C，"
        f"☂️ {round(day['precipitation_probability_max'][1] or 0)}%",
    ]


def build_message():
    now = datetime.now(TZ)
    host = os.environ.get("QWEATHER_HOST", "").strip()
    key = os.environ.get("QWEATHER_KEY", "").strip()
    lines = [f"{now:%Y/%m/%d %H:%M}"]
    if host and key:
        try:
            lines += qw_lines(host, key)
            print("weather source: qweather")
            return f"晚间天气 · {now:%Y-%m-%d}", "\n".join(lines)
        except Exception as exc:  # noqa: BLE001
            print(f"qweather failed, falling back: {exc}", file=sys.stderr)
    print("weather source: open-meteo")
    lines += om_lines()
    return f"晚间天气 · {now:%Y-%m-%d}", "\n".join(lines)


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    title, body = build_message()
    if not topic:
        print("[DRY RUN] no NTFY_TOPIC in env; message would be:\n")
        print("TITLE:", title)
        print(body)
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=body.encode("utf-8"),
        headers={**UA, "Title": title.encode("utf-8")},
        method="POST")
    import time, urllib.error
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                print("ntfy response:", resp.read().decode("utf-8")[:300])
            return
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503) or attempt == 3:
                raise
            wait = 20 * (2 ** attempt)
            print(f"ntfy HTTP {e.code}, retry in {wait}s")
            time.sleep(wait)


if __name__ == "__main__":
    main()
