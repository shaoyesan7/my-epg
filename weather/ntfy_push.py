#!/usr/bin/env python3
"""Daily Dandong weather + news briefing push to the user's own ntfy topic.

Stdlib only. Reads the topic from env NTFY_TOPIC (a GitHub Actions secret,
never hardcoded: this repo is public and the topic name is the password).
Without it, prints the composed message instead of sending (dry run).

Format mirrors the template the user subscribed to before:
weather block (Open-Meteo) + 今日简报 from 中新网 / IT之家 / 量子位 RSS.
Runs at 07:00 Beijing from GitHub Actions; the WeChat weather push is a
separate script (weather_push.py) and is not affected by this one.
"""
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from zoneinfo import ZoneInfo

LAT, LON = 40.12917, 124.39472  # Dandong, Liaoning
TZ = ZoneInfo("Asia/Shanghai")

WMO = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨", 56: "冻毛毛雨", 57: "冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "小阵雨", 81: "阵雨", 82: "暴雨阵雨", 85: "小阵雪", 86: "大阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "雷阵雨伴冰雹",
}
EMOJI = {
    0: "☀️", 1: "🌤", 2: "⛅", 3: "☁️", 45: "🌫", 48: "🌫",
    51: "🌦", 53: "🌦", 55: "🌦", 56: "🌧", 57: "🌧",
    61: "🌧", 63: "🌧", 65: "🌧", 66: "🌧", 67: "🌧",
    71: "🌨", 73: "🌨", 75: "🌨", 77: "🌨",
    80: "🌦", 81: "🌦", 82: "🌦", 85: "🌨", 86: "🌨",
    95: "⛈", 96: "⛈", 99: "⛈",
}
COMPASS16 = ["北", "北偏东", "东北", "东偏北", "东", "东偏南", "东南", "南偏东",
             "南", "南偏西", "西南", "西偏南", "西", "西偏北", "西北", "北偏西"]
FEEDS = [
    ("🌐 时事要闻 · 中新网", "https://www.chinanews.com.cn/rss/scroll-news.xml"),
    ("💻 科技 · IT之家", "https://www.ithome.com/rss/"),
    ("🤖 AI · 量子位", "https://www.qbitai.com/feed"),
]
# 每日一言 fallback: used only when the hitokoto API is unreachable, so the
# quote slot never goes blank and never blocks the push.
QUOTE_FALLBACK = [
    "路虽远，行则将至；事虽难，做则必成。",
    "星光不问赶路人，时光不负有心人。",
    "日拱一卒无有尽，功不唐捐终入海。",
    "莫道桑榆晚，为霞尚满天。",
    "心之所向，素履以往。",
    "不积跬步，无以至千里。",
    "山高路远，但见风光；日久天长，终有回甘。",
]


def fetch_bytes(url, attempts=3):
    """Fetch with retries (same discipline as weather_push.py: transient
    TLS failures from the Actions runner are worth retrying)."""
    req = urllib.request.Request(url, headers={"User-Agent": "ntfy-daily/1.0"})
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001 - retry any transient failure
            last_exc = exc
            print(f"fetch attempt {attempt}/{attempts} failed: {exc}",
                  file=sys.stderr)
            if attempt < attempts:
                time.sleep(10 * attempt)
    raise last_exc


def fetch_json(url):
    return json.loads(fetch_bytes(url).decode("utf-8"))


def rss_titles(url, limit=3):
    root = ET.fromstring(fetch_bytes(url))
    titles = []
    for item in root.iter("item"):
        t = item.findtext("title")
        if t:
            t = re.sub(r"\s+", " ", t).strip()
            if len(t) > 60:
                t = t[:60] + "…"
            titles.append(t)
        if len(titles) >= limit:
            break
    return titles


def fetch_quote():
    """Daily motivational line from the hitokoto API (诗词/哲学 only —
    the wider categories kept surfacing fandom lines, off-brief here).
    Single short attempt; any failure falls back to the built-in rotation."""
    try:
        req = urllib.request.Request(
            "https://v1.hitokoto.cn/?c=i&c=k&encode=json",
            headers={"User-Agent": "ntfy-daily/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = (data.get("hitokoto") or "").strip()
        if text:
            who = (data.get("from_who") or data.get("from") or "").strip()
            if who and len(who) <= 12:
                text = f"{text} ——{who}"
            return text
    except Exception as exc:  # noqa: BLE001 - quote must never block the push
        print(f"quote fetch failed: {exc}", file=sys.stderr)
    day = datetime.now(TZ).timetuple().tm_yday
    return QUOTE_FALLBACK[day % len(QUOTE_FALLBACK)]


def wind_dir(deg):
    return COMPASS16[int(round(deg / 22.5)) % 16]


def hour_pick(hourly, date_str, hh):
    key = f"{date_str}T{hh}:00"
    try:
        i = hourly["time"].index(key)
    except ValueError:
        return None
    return {k: v[i] for k, v in hourly.items() if k != "time"}


def main():
    now = datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")

    fc = fetch_json(
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={LAT}&longitude={LON}"
        "&current=temperature_2m,relative_humidity_2m,apparent_temperature,"
        "weather_code,wind_speed_10m,wind_direction_10m"
        "&hourly=temperature_2m,weather_code"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,"
        "precipitation_probability_max,sunrise,sunset"
        "&timezone=Asia%2FShanghai&forecast_days=3"
    )
    cur = fc["current"]
    daily = fc["daily"]
    d0 = {k: v[0] for k, v in daily.items()}

    def seg(hh, night=False):
        h = hour_pick(fc["hourly"], today, hh)
        if h is None:
            return "—"
        code = h["weather_code"]
        emoji = EMOJI.get(code, "")
        if night and code in (0, 1):
            emoji = "🌙"
        return f"{emoji} {WMO.get(code, '—')} {h['temperature_2m']:.0f}°C"

    def day_line(label, i):
        code = daily["weather_code"][i]
        return (f"➡️ {label} {EMOJI.get(code, '')} {WMO.get(code, '—')}，"
                f"{daily['temperature_2m_min'][i]:.0f}~"
                f"{daily['temperature_2m_max'][i]:.0f}°C，"
                f"☂️ {daily['precipitation_probability_max'][i] or 0}%")

    lines = [
        f"{now.strftime('%Y/%m/%d %H:%M')}",
        f"🌈 丹东天气 · {today}",
        f"{EMOJI.get(d0['weather_code'], '')} {WMO.get(d0['weather_code'], '—')}，"
        f"{d0['temperature_2m_min']:.0f}~{d0['temperature_2m_max']:.0f}°C",
        f"🌡 现在 {cur['temperature_2m']:.0f}°C"
        f"（体感 {cur['apparent_temperature']:.0f}°C）"
        f"｜💧 湿度 {cur['relative_humidity_2m']}%",
        f"🌬 {wind_dir(cur['wind_direction_10m'])}风 "
        f"{cur['wind_speed_10m']:.0f}km/h"
        f"｜☂️ 降雨概率最高 {d0['precipitation_probability_max'] or 0}%",
        f"⏱ 上午 {seg('10')} · 下午 {seg('15')} · 晚上 {seg('20', night=True)}",
        f"🌅 日出 {d0['sunrise'][11:16]} · 🌇 日落 {d0['sunset'][11:16]}",
        day_line("明日", 1),
        day_line("后日", 2),
        f"💪 {fetch_quote()}",
    ]

    briefing = []
    for header, url in FEEDS:
        try:
            titles = rss_titles(url)
        except Exception as exc:  # noqa: BLE001 - one dead feed must not kill the push
            print(f"feed failed {url}: {exc}", file=sys.stderr)
            titles = []
        if titles:
            briefing.append(header)
            briefing += [f"· {t}" for t in titles]
    if briefing:
        lines.append("🗞 今日简报")
        lines += briefing

    message = "\n".join(lines)
    title = f"丹东天气 · {today}"

    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print("[DRY RUN] no NTFY_TOPIC in env; message would be:\n")
        print("TITLE:", title)
        print(message)
        return 0

    payload = json.dumps(
        {"topic": topic, "title": title, "message": message}
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://ntfy.sh/", data=payload, method="POST",
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    print("ntfy response:", result)
    if not result.get("id"):
        print("push failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
