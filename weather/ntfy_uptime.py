#!/usr/bin/env python3
"""Self-built uptime watcher -> ntfy (free replacement for UptimeRobot's
paid webhook). Runs every 10 min via the uptime-watch workflow.

Checks five services with an HTTP GET (any response < 500 counts as up;
a 4xx still proves the service is alive). Each service gets two attempts
before it is called down, to ride out cold starts. State lives in
weather/uptime_state.txt, committed back by the workflow; a push goes
out ONLY when a service flips state. The very first run pushes one
"watcher online" summary listing all five states, then goes quiet.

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


def write_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        for name, _ in SERVICES:
            fh.write(f"{name}={state[name]}\n")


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


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    now = datetime.now(TZ)
    prev = read_state()
    current = {}
    for name, url in SERVICES:
        current[name] = "up" if check(url) else "down"
        print(f"{name}: {current[name]}")

    if not prev:
        lines = [f"{now:%Y/%m/%d %H:%M} 自建哨兵开始值班，每 10 分钟查一次："]
        for name, _ in SERVICES:
            mark = "🟢" if current[name] == "up" else "🔴"
            lines.append(f"{mark} {name}")
        push(topic, "自建哨兵上线", "\n".join(lines), "white_check_mark")
        write_state(current)
        print("first run: summary pushed, state saved")
        return

    flips = [(name, prev[name], current[name]) for name, _ in SERVICES
             if prev.get(name) and prev[name] != current[name]]
    if not flips:
        print("no state change")
        return
    lines = [f"{now:%Y/%m/%d %H:%M}"]
    for name, was, is_now in flips:
        if is_now == "down":
            lines.append(f"🔴 {name} 掉线了")
        else:
            lines.append(f"🟢 {name} 恢复正常")
    push(topic, "服务状态变化", "\n".join(lines), "satellite")
    write_state(current)
    print("state change pushed; state saved")


if __name__ == "__main__":
    main()
