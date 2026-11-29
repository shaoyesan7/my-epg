#!/usr/bin/env python3
"""Self-built uptime watcher -> ntfy (free replacement for UptimeRobot's
paid webhook). Runs every 10 min via the uptime-watch workflow.

Checks five services with an HTTP GET (any response < 500 counts as up;
a 4xx still proves the service is alive). Each service gets two attempts
before it is called down, to ride out cold starts. State lives in
weather/uptime_state.txt, committed back by the workflow; a push goes
out when a service flips state. The very first run pushes one
"watcher online" summary listing all five states.

Daily proof-of-life: on the first run at/after 08:00 Beijing time each
day, a summary listing all five states is pushed even when nothing
changed (the date is kept as __last_summary in the state file). If that
daily summary ever fails to arrive, the watcher itself is the problem.

Env: NTFY_TOPIC (dry-run print when unset). Stdlib only.

NOTE: the Taiwan TTS URL is its current Altare address — Altare free
tier reassigns node/port on restart, so after any TTS restart this URL
(and the UptimeRobot monitor) must be updated to the new address.
"""
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
STATE_FILE = os.environ.get(
    "UPTIME_STATE", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "uptime_state.txt"))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/130.0 Safari/537.36"}
SUMMARY_HOUR = 8  # daily proof-of-life summary on first run at/after 08:00

SERVICES = [
    ("MoonTVPlus", "http://sg-sgp06.altare.global:25391"),
    ("台湾女声TTS", "http://sg-sgp11.tryaltare.ai:30772"),
    ("弹幕主力线Uppcoder",
     "https://ubuod4k1-node-js-danmu-api.apps-1.websson.cloud"),
    ("弹幕备用线Prisma",
     "https://wz6fjdjxuuzsgzgf2w677p70.nrt.prisma.build"),
    ("FreshRSS", "https://freshrss-ilo1o1h1-shaoyesan7.cloady.io"),
]


def probe(url):
    """One attempt: True if the service responds with HTTP < 500."""
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:  # noqa: BLE001 - timeout / DNS / refused
        return False


def check(url):
    if probe(url):
        return True
    time.sleep(10)  # cold starts (Prisma scale-to-zero) get a second chance
    return probe(url)


def read_state():
    state = {}
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            for line in fh:
                if "=" in line:
                    name, _, val = line.strip().partition("=")
                    if val in ("up", "down"):
                        state[name] = val
    except OSError:
        pass
    return state


def read_last_summary():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("__last_summary="):
                    return line.strip().partition("=")[2]
    except OSError:
        pass
    return ""


def write_state(state, last_summary=""):
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        for name, _ in SERVICES:
            fh.write(f"{name}={state[name]}\n")
        if last_summary:
            fh.write(f"__last_summary={last_summary}\n")


def push(topic, title, body, tags):
    if not topic:
        print("[DRY RUN] would push:\n")
        print("TITLE:", title)
        print(body)
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=body.encode("utf-8"),
        headers={"User-Agent": "ntfy-uptime/1.0",
                 "Title": title.encode("utf-8"), "Tags": tags},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        print("ntfy response:", resp.read().decode("utf-8")[:200])


def summary_lines(now, current, header):
    lines = [f"{now:%Y/%m/%d %H:%M} {header}"]
    for name, _ in SERVICES:
        mark = "🟢" if current[name] == "up" else "🔴"
        lines.append(f"{mark} {name}")
    return lines


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    now = datetime.now(TZ)
    today = f"{now:%Y-%m-%d}"
    prev = read_state()
    last_summary = read_last_summary()
    current = {}
    for name, url in SERVICES:
        current[name] = "up" if check(url) else "down"
        print(f"{name}: {current[name]}")

    if not prev:
        lines = summary_lines(
            now, current, "自建哨兵开始值班，每 10 分钟查一次：")
        push(topic, "自建哨兵上线", "\n".join(lines), "white_check_mark")
        # The online summary doubles as today's proof-of-life if it is
        # already past the summary hour.
        write_state(current, today if now.hour >= SUMMARY_HOUR
                    else last_summary)
        print("first run: summary pushed, state saved")
        return

    flips = [(name, prev[name], current[name]) for name, _ in SERVICES
             if prev.get(name) and prev[name] != current[name]]
    if flips:
        lines = [f"{now:%Y/%m/%d %H:%M}"]
        for name, was, is_now in flips:
            if is_now == "down":
                lines.append(f"🔴 {name} 掉线了")
            else:
                lines.append(f"🟢 {name} 恢复正常")
        push(topic, "服务状态变化", "\n".join(lines), "satellite")

    summary_due = now.hour >= SUMMARY_HOUR and last_summary != today
    if summary_due:
        all_up = all(v == "up" for v in current.values())
        lines = summary_lines(now, current, "自建哨兵日报平安：")
        lines.append("五家全好，哨兵在岗。" if all_up
                     else "有服务异常，见上方红灯。")
        push(topic, "哨兵日报平安", "\n".join(lines),
             "white_check_mark" if all_up else "warning")
        last_summary = today

    if flips or summary_due:
        write_state(current, last_summary)
        print("state saved (flips/summary)")
    else:
        print("no state change, no summary due")


if __name__ == "__main__":
    main()
