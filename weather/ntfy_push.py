#!/usr/bin/env python3
"""Daily 07:00 (Asia/Shanghai) ntfy push: Dandong weather + news briefing.

Weather provider: QWeather (和风天气) when QWEATHER_HOST / QWEATHER_KEY are
set, with Open-Meteo as automatic fallback; Open-Meteo alone when they are
not. Briefing: 中新网 / IT之家 / 量子位 RSS, top 3 each. A daily motivational
quote (hitokoto 诗词/哲学, built-in fallback) sits between weather and news.
Layout mirrors the user's reference template exactly.

Env: NTFY_TOPIC (required to actually send; without it, dry-run print only),
     QWEATHER_HOST / QWEATHER_KEY (optional).
Stdlib only.
"""
import gzip
import json
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
LAT, LON = 40.1296, 124.3834  # Dandong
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
UA = {"User-Agent": "ntfy-daily/1.0"}


def fetch_bytes(url, timeout=20):
    last = None
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001 - retry any transient failure
            last = exc
    raise RuntimeError(f"fetch failed: {url}: {last}")


def fetch_json(url, timeout=20):
    return json.loads(fetch_bytes(url, timeout).decode("utf-8"))


def fetch_qw_json(url):
    """QWeather answers gzip-compressed JSON with a string status code."""
    req = urllib.request.Request(
        url, headers={**UA, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    data = json.loads(raw.decode("utf-8"))
    if str(data.get("code")) != "200":
        raise RuntimeError(f"qweather code={data.get('code')} url={url}")
    return data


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


def om_weather_lines():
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
    w = fetch_json(url)
    now = datetime.now(TZ)
    cur, day = w["current"], w["daily"]
    hr_t, hr_c = w["hourly"]["time"], w["hourly"]["weather_code"]
    hr_temps = w["hourly"]["temperature_2m"]

    def text_of(code):
        return WMO.get(code, ("多云", "⛅"))

    hr_dt = [datetime.fromisoformat(t) for t in hr_t]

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
        f"🌈 丹东天气 · {now:%Y-%m-%d}",
        f"{text_of(day['weather_code'][0])[1]} {today_text}，"
        f"{round(day['temperature_2m_min'][0])}~{round(day['temperature_2m_max'][0])}°C",
        f"🌡 现在 {round(cur['temperature_2m'])}°C（体感 {round(cur['apparent_temperature'])}°C）"
        f"｜💧 湿度 {round(cur['relative_humidity_2m'])}%",
        f"🌬 {wind_dir(cur['wind_direction_10m'])}风 {round(cur['wind_speed_10m'])}km/h"
        f"｜☂️ 降雨概率最高 {round(max(pops)) if pops else 0}%",
        f"⏱ 上午 {seg(9)} · 下午 {seg(15)} · 晚上 {seg(21)}",
        f"🌅 日出 {day['sunrise'][0][11:16]} · 🌇 日落 {day['sunset'][0][11:16]}",
        day_line("明日", 1),
        day_line("后日", 2),
    ]


# ----------------------------------------------------------------- QWeather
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


def qw_weather_lines(host, key):
    geo = fetch_qw_json(
        f"https://{host}/geo/v2/city/lookup?location=%E4%B8%B9%E4%B8%9C"
        f"&adm=%E8%BE%BD%E5%AE%81&key={key}")
    loc_id = geo["location"][0]["id"]
    now_d = fetch_qw_json(f"https://{host}/v7/weather/now?location={loc_id}&key={key}")["now"]
    daily = fetch_qw_json(f"https://{host}/v7/weather/7d?location={loc_id}&key={key}")["daily"]
    hourly = fetch_qw_json(f"https://{host}/v7/weather/72h?location={loc_id}&key={key}")["hourly"]
    now = datetime.now(TZ)

    def day_pop(date_str):
        pops = []
        for h in hourly:
            if h["fxTime"][:10] == date_str and h.get("pop") is not None:
                pops.append(int(h["pop"]))
        return max(pops) if pops else 0

    def seg(date_str, hour):
        # Nearest hourly entry to the target time; the 72h feed may hold no
        # entries left for "today" late at night, so a >6h gap means no seg.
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

    d0 = daily[0]
    wind = now_d["windDir"]
    if not wind.endswith("风"):
        wind += "风"
    segs = " · ".join(x for x in [
        f"上午 {seg(d0['fxDate'], 11)}",
        f"下午 {seg(d0['fxDate'], 17)}",
        f"晚上 {seg(d0['fxDate'], 22)}"] if not x.endswith(" "))
    seg_line = (f"⏱ {segs}" if segs else
                f"⏱ 今日 {day_text(d0)}，{d0['tempMin']}~{d0['tempMax']}°C")
    return [
        f"🌈 丹东天气 · {now:%Y-%m-%d}",
        f"{qw_emoji(d0['textDay'])} {day_text(d0)}，{d0['tempMin']}~{d0['tempMax']}°C",
        f"🌡 现在 {now_d['temp']}°C（体感 {now_d['feelsLike']}°C）｜💧 湿度 {now_d['humidity']}%",
        f"🌬 {wind} {now_d['windSpeed']}km/h｜☂️ 降雨概率最高 {day_pop(d0['fxDate'])}%",
        seg_line,
        f"🌅 日出 {d0['sunrise']} · 🌇 日落 {d0['sunset']}",
        day_line("明日", daily[1]),
        day_line("后日", daily[2]),
    ]


def weather_lines():
    host = os.environ.get("QWEATHER_HOST", "").strip()
    key = os.environ.get("QWEATHER_KEY", "").strip()
    if host and key:
        try:
            lines = qw_weather_lines(host, key)
            print("weather source: qweather")
            return lines
        except Exception as exc:  # noqa: BLE001 - fall back, never lose the push
            print(f"qweather failed, falling back to open-meteo: {exc}",
                  file=sys.stderr)
    print("weather source: open-meteo")
    return om_weather_lines()


# ------------------------------------------------------------------- extras
def rss_titles(url, limit=3):
    try:
        root = ET.fromstring(fetch_bytes(url))
    except Exception as exc:  # noqa: BLE001 - one bad feed must not kill the push
        print(f"feed failed: {url}: {exc}", file=sys.stderr)
        return []
    titles = []
    for item in root.iter("item"):
        t = item.findtext("title")
        if t and t.strip():
            titles.append("· " + t.strip())
        if len(titles) >= limit:
            break
    return titles


def fetch_quote():
    """Daily motivational line from the hitokoto API (诗词/哲学 only —
    the wider categories kept surfacing fandom lines, off-brief here).
    Single short attempt; any failure falls back to the built-in rotation."""
    try:
        req = urllib.request.Request(
            "https://v1.hitokoto.cn/?c=i&c=k&encode=json", headers=UA)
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


def build_message():
    now = datetime.now(TZ)
    lines = [f"{now:%Y/%m/%d %H:%M}"]
    lines += weather_lines()
    lines.append(f"💪 {fetch_quote()}")
    lines.append("🗞 今日简报")
    for label, url in FEEDS:
        lines.append(label)
        titles = rss_titles(url)
        lines += titles if titles else ["· （今日暂无更新）"]
    return f"丹东天气 · {now:%Y-%m-%d}", "\n".join(lines)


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
