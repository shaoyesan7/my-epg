#!/usr/bin/env python3
"""Midday 12:30 (Asia/Shanghai) ntfy push: Dandong weather refresh.

QWeather-first (now + 72h hourly + minutely precipitation + warnings),
Open-Meteo fallback for the core lines. Short format by design.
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
UA = {"User-Agent": "ntfy-midday/1.0"}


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
    now_d = fetch_qw_json(f"https://{host}/v7/weather/now?location={loc_id}&key={key}")["now"]
    hourly = fetch_qw_json(f"https://{host}/v7/weather/72h?location={loc_id}&key={key}")["hourly"]
    now = datetime.now(TZ)
    today = f"{now:%Y-%m-%d}"

    def seg(hour):
        target = datetime.fromisoformat(f"{today}T{hour:02d}:00:00+08:00")
        best, gap = None, None
        for h in hourly:
            g = abs((datetime.fromisoformat(h["fxTime"]) - target).total_seconds())
            if gap is None or g < gap:
                best, gap = h, g
        if best is None or gap > 6 * 3600:
            return ""
        return f"{qw_emoji(best['text'])} {best['text']} {best['temp']}°C"

    wind = now_d["windDir"]
    if not wind.endswith("风"):
        wind += "风"
    lines = [
        f"🌤 午间天气 · 丹东（和风）",
        f"🌡 现在 {now_d['temp']}°C（体感 {now_d['feelsLike']}°C），{now_d['text']}"
        f"｜💧 湿度 {now_d['humidity']}%",
        f"🌬 {wind} {now_d['windSpeed']}km/h",
    ]
    try:
        m = fetch_qw_json(f"https://{host}/v7/minutely/5m?location={LON},{LAT}&key={key}")
        if m.get("summary"):
            lines.append(f"🌂 {m['summary']}")
    except Exception as exc:  # noqa: BLE001 - optional block
        print(f"minutely failed: {exc}", file=sys.stderr)
    segs = " · ".join(x for x in [f"下午 {seg(17)}", f"晚上 {seg(22)}"]
                      if not x.endswith(" "))
    if segs:
        lines.append(f"⏱ {segs}")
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
        "&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,"
        "wind_speed_10m"
        "&hourly=temperature_2m,weather_code"
        "&timezone=Asia%2FShanghai&forecast_days=1"
    )
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as resp:
        w = json.loads(resp.read().decode("utf-8"))
    cur = w["current"]
    return [
        "🌤 午间天气 · 丹东（Open-Meteo）",
        f"🌡 现在 {round(cur['temperature_2m'])}°C（体感 {round(cur['apparent_temperature'])}°C）"
        f"｜💧 湿度 {round(cur['relative_humidity_2m'])}%",
        f"🌬 风速 {round(cur['wind_speed_10m'])}km/h",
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
            return f"午间天气 · {now:%Y-%m-%d}", "\n".join(lines)
        except Exception as exc:  # noqa: BLE001
            print(f"qweather failed, falling back: {exc}", file=sys.stderr)
    print("weather source: open-meteo")
    lines += om_lines()
    return f"午间天气 · {now:%Y-%m-%d}", "\n".join(lines)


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
    with urllib.request.urlopen(req, timeout=30) as resp:
        print("ntfy response:", resp.read().decode("utf-8")[:300])


if __name__ == "__main__":
    main()
