#!/usr/bin/env python3
"""Midday 12:30 (Asia/Shanghai) ntfy push: Dandong weather, FULL edition.

The user asked on 2026-11-30 for the midday report to be as complete as
the 07:00 morning report, so it now carries the same blocks: today
overview, now, wind + max precipitation probability, warnings,
afternoon/evening segments, sunrise/sunset, tomorrow + day-after,
yesterday comparison, air quality, life indices and moon phase — plus
its own specialty, the minutely precipitation summary. QWeather-first
(all enabled APIs, every extra block fails soft), Open-Meteo fallback.
The motivational line and the news briefing stay morning-only: both are
the same content all day, so repeating them at midday would just be a
duplicate push.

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
    """QWeather answers gzip-compressed JSON with a string status code.
    The v1-envelope APIs (warning, air quality) have no "code" field —
    pass check_code=False for those."""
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
    data = json.loads(raw.decode("utf-8"))
    if check_code and str(data.get("code")) != "200":
        raise RuntimeError(f"qweather code={data.get('code')} url={url.split('?')[0]}")
    return data


def qw_try(label, fn):
    """Fail-soft wrapper for optional QWeather blocks."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - a bad block must not kill the push
        print(f"qw extra [{label}] failed: {exc}", file=sys.stderr)
        return None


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


def qw_loc_id(host, key):
    geo = fetch_qw_json(
        f"https://{host}/geo/v2/city/lookup?location=%E4%B8%B9%E4%B8%9C"
        f"&adm=%E8%BE%BD%E5%AE%81&key={key}")
    return geo["location"][0]["id"]


def qw_warning_titles(host, key):
    d = fetch_qw_json(
        f"https://{host}/weatheralert/v1/current/{LAT:.2f}/{LON:.2f}"
        f"?localTime=true&lang=zh&key={key}", key=key, check_code=False)
    titles = []
    for a in d.get("alerts", []):
        if (a.get("messageType") or {}).get("code") == "cancel":
            continue
        title = (a.get("headline") or "").strip()
        if title:
            titles.append(title)
    return titles


def qw_air_line(host, key):
    d = fetch_qw_json(
        f"https://{host}/airquality/v1/current/{LAT}/{LON}?key={key}",
        key=key, check_code=False)
    idx = None
    for it in d.get("indexes", []):
        if it.get("code") == "cn-mee":
            idx = it
            break
    if idx is None and d.get("indexes"):
        idx = d["indexes"][0]
    if idx is None:
        return None
    line = f"🍃 空气：{idx.get('category', '')}（AQI {idx.get('aqi', '')}）"
    for p in d.get("pollutants", []):
        if p.get("code") == "pm2p5":
            val = (p.get("concentration") or {}).get("value")
            if val is not None:
                line += f"｜PM2.5 {val}"
            break
    return line


def qw_index_line(host, key, loc_id, today_str):
    d = fetch_qw_json(
        f"https://{host}/v7/indices/3d?location={loc_id}&type=0&key={key}")
    want = {"3": "穿衣", "5": "紫外线", "9": "感冒"}
    found = {}
    for it in d.get("daily", []):
        if it.get("date") == today_str and it.get("type") in want:
            found[it["type"]] = it.get("category", "")
    if not found:
        return None
    parts = [f"{want[t]}：{found[t]}" for t in ("3", "5", "9") if t in found]
    return "🧥 " + "｜".join(parts)


def qw_yesterday_line(host, key, loc_id, d0):
    ydate = (datetime.now(TZ) - timedelta(days=1)).strftime("%Y%m%d")
    d = fetch_qw_json(
        f"https://{host}/v7/historical/weather?location={loc_id}&date={ydate}&key={key}")
    yd = d.get("weatherDaily") or {}
    if yd.get("tempMax") is None or yd.get("tempMin") is None:
        return None

    def phrase(diff, label):
        if diff > 0:
            return f"{label}高了 {diff}°C"
        if diff < 0:
            return f"{label}低了 {-diff}°C"
        return f"{label}持平"

    dmax = int(d0["tempMax"]) - int(yd["tempMax"])
    dmin = int(d0["tempMin"]) - int(yd["tempMin"])
    return f"🆚 比昨天：{phrase(dmax, '最高温')}，{phrase(dmin, '最低温')}"


def qw_lines(host, key):
    loc_id = qw_loc_id(host, key)
    now_d = fetch_qw_json(f"https://{host}/v7/weather/now?location={loc_id}&key={key}")["now"]
    daily = fetch_qw_json(f"https://{host}/v7/weather/7d?location={loc_id}&key={key}")["daily"]
    hourly = fetch_qw_json(f"https://{host}/v7/weather/72h?location={loc_id}&key={key}")["hourly"]
    now = datetime.now(TZ)
    d0 = daily[0]

    def day_pop(date_str):
        pops = []
        for h in hourly:
            if h["fxTime"][:10] == date_str and h.get("pop") is not None:
                pops.append(int(h["pop"]))
        return max(pops) if pops else 0

    def seg(date_str, hour):
        target = datetime.fromisoformat(f"{date_str}T{hour:02d}:00:00+08:00")
        best, best_gap = None, None
        for h in hourly:
            gap = abs((datetime.fromisoformat(h["fxTime"]) - target).total_seconds())
            if best_gap is None or gap < best_gap:
                best, best_gap = h, gap
        if best is None or best_gap > 6 * 3600:
            return ""
        return f"{qw_emoji(best['text'])} {best['text']} {best['temp']}°C"

    def day_text(d):
        if d["textDay"] == d["textNight"]:
            return d["textDay"]
        return f"{d['textDay']}转{d['textNight']}"

    def day_line(label, d):
        return (f"➡️ {label} {qw_emoji(d['textDay'])} {day_text(d)}，"
                f"{d['tempMin']}~{d['tempMax']}°C，☂️ {day_pop(d['fxDate'])}%")

    wind = now_d["windDir"]
    if not wind.endswith("风"):
        wind += "风"
    lines = [
        f"🌤 午间天气 · {now:%Y-%m-%d}（和风）",
        f"{qw_emoji(d0['textDay'])} {day_text(d0)}，{d0['tempMin']}~{d0['tempMax']}°C",
        f"🌡 现在 {now_d['temp']}°C（体感 {now_d['feelsLike']}°C）｜💧 湿度 {now_d['humidity']}%",
        f"🌬 {wind} {now_d['windSpeed']}km/h｜☂️ 降雨概率最高 {day_pop(d0['fxDate'])}%",
    ]
    minutely = qw_try("minutely", lambda: fetch_qw_json(
        f"https://{host}/v7/minutely/5m?location={LON},{LAT}&key={key}"))
    if minutely and minutely.get("summary"):
        lines.append(f"🌂 {minutely['summary']}")
    warnings = qw_try("warning", lambda: qw_warning_titles(host, key)) or []
    lines += [f"⚠️ 预警：{t}" for t in warnings]
    segs = " · ".join(x for x in [
        f"下午 {seg(d0['fxDate'], 17)}",
        f"晚上 {seg(d0['fxDate'], 22)}"] if not x.endswith(" "))
    if segs:
        lines.append(f"⏱ {segs}")
    lines += [
        f"🌅 日出 {d0['sunrise']} · 🌇 日落 {d0['sunset']}",
        day_line("明日", daily[1]),
        day_line("后日", daily[2]),
    ]
    for label, fn in [
        ("yesterday", lambda: qw_yesterday_line(host, key, loc_id, d0)),
        ("air", lambda: qw_air_line(host, key)),
        ("indices", lambda: qw_index_line(host, key, loc_id, d0["fxDate"])),
    ]:
        extra = qw_try(label, fn)
        if extra:
            lines.append(extra)
    if d0.get("moonPhase"):
        lines.append(f"🌙 月相：{d0['moonPhase']}")
    return lines


# ---------------------------------------------------------------- Open-Meteo
WMO = {
    0: ("晴", "☀️"), 1: ("多云", "🌤"), 2: ("多云", "⛅"), 3: ("阴", "☁️"),
    45: ("雾", "🌫"), 48: ("雾凇", "🌫"),
    51: ("毛毛雨", "🌦"), 53: ("毛毛雨", "🌦"), 55: ("毛毛雨", "🌦"),
    56: ("冻毛毛雨", "🌦"), 57: ("冻毛毛雨", "🌦"),
    61: ("小雨", "🌧"), 63: ("中雨", "🌧"), 65: ("大雨", "🌧"),
    66: ("冻雨", "🌧"), 67: ("冻雨", "🌧"),
    71: ("小雪", "🌨"), 73: ("中雪", "🌨"), 75: ("大雪", "🌨"), 77: ("雪粒", "🌨"),
    80: ("阵雨", "🌦"), 81: ("阵雨", "🌦"), 82: ("暴雨", "⛈"),
    85: ("阵雪", "🌨"), 86: ("阵雪", "🌨"),
    95: ("雷阵雨", "⛈"), 96: ("雷阵雨伴冰雹", "⛈"), 99: ("雷阵雨伴冰雹", "⛈"),
}


def wind_dir(deg):
    dirs = ["北", "北偏东", "东北", "东偏北", "东", "东偏南", "东南", "南偏东",
            "南", "南偏西", "西南", "西偏南", "西", "西偏北", "西北", "北偏西"]
    return dirs[int((deg + 11.25) // 22.5) % 16]


def om_lines():
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={LAT}&longitude={LON}"
        "&current=temperature_2m,apparent_temperature,relative_humidity_2m,"
        "weather_code,wind_speed_10m,wind_direction_10m"
        "&hourly=temperature_2m,weather_code,precipitation_probability"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,"
        "precipitation_probability_max"
        "&timezone=Asia%2FShanghai&forecast_days=3"
    )
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as resp:
        w = json.loads(resp.read().decode("utf-8"))
    now = datetime.now(TZ)
    cur, day = w["current"], w["daily"]
    hr_t, hr_c = w["hourly"]["time"], w["hourly"]["weather_code"]
    hr_temps = w["hourly"]["temperature_2m"]
    hr_dt = [datetime.fromisoformat(t) for t in hr_t]

    def text_of(code):
        return WMO.get(code, ("多云", "⛅"))

    def seg(hour):
        target = datetime(hr_dt[0].year, hr_dt[0].month, hr_dt[0].day, hour)
        idx = min(range(len(hr_dt)), key=lambda i: abs(hr_dt[i] - target))
        return f"{text_of(hr_c[idx])[1]} {text_of(hr_c[idx])[0]} {round(hr_temps[idx])}°C"

    def day_line(label, i):
        t, _ = text_of(day["weather_code"][i])
        pop = day["precipitation_probability_max"][i]
        pop = 0 if pop is None else round(pop)
        return (f"➡️ {label} {text_of(day['weather_code'][i])[1]} {t}，"
                f"{round(day['temperature_2m_min'][i])}~{round(day['temperature_2m_max'][i])}°C，☂️ {pop}%")

    today_text = text_of(day["weather_code"][0])[0]
    pops = [p for p in w["hourly"]["precipitation_probability"][:24] if p is not None]
    return [
        f"🌤 午间天气 · {now:%Y-%m-%d}（Open-Meteo）",
        f"{text_of(day['weather_code'][0])[1]} {today_text}，"
        f"{round(day['temperature_2m_min'][0])}~{round(day['temperature_2m_max'][0])}°C",
        f"🌡 现在 {round(cur['temperature_2m'])}°C（体感 {round(cur['apparent_temperature'])}°C）"
        f"｜💧 湿度 {round(cur['relative_humidity_2m'])}%",
        f"🌬 {wind_dir(cur['wind_direction_10m'])}风 {round(cur['wind_speed_10m'])}km/h"
        f"｜☂️ 降雨概率最高 {round(max(pops)) if pops else 0}%",
        f"⏱ 下午 {seg(15)} · 晚上 {seg(21)}",
        f"🌅 日出 {day['sunrise'][0][11:16]} · 🌇 日落 {day['sunset'][0][11:16]}",
        day_line("明日", 1),
        day_line("后日", 2),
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
