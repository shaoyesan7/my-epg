import json, time, urllib.request
from collections import Counter

API = "http://127.0.0.1:9090/connections"
SRC = "192.168.123.222"

def snap():
    with urllib.request.urlopen(API, timeout=10) as r:
        data = json.load(r)
    out = {}
    for c in data.get("connections", []):
        m = c.get("metadata", {})
        key = c.get("id")
        host = m.get("host") or m.get("destinationIP") or "?"
        out[key] = {
            "src": m.get("sourceIP"),
            "dest": "%s:%s" % (host, m.get("destinationPort")),
            "net": m.get("network"),
            "rule": (c.get("rule") or "") + "(" + (c.get("rulePayload") or "") + ")",
            "chains": ">".join(c.get("chains", [])),
            "up": c.get("upload", 0),
            "down": c.get("download", 0),
        }
    return out

a = snap()
time.sleep(20)
b = snap()

mine = {k: v for k, v in b.items() if v["src"] == SRC}
if not mine:
    cnt = Counter(v["src"] for v in b.values())
    print("no connections from %s; sources now: %s" % (SRC, dict(cnt)))
else:
    print("phone %s: %d connections, 20s window, sorted by download growth" % (SRC, len(mine)))
    rows = []
    for k, v in mine.items():
        d0 = a.get(k, {}).get("down", 0)
        u0 = a.get(k, {}).get("up", 0)
        rows.append((v["down"] - d0, v["up"] - u0, v))
    rows.sort(key=lambda x: (x[0], x[1]))
    for dd, uu, v in rows:
        print("down+%dB up+%dB total_down=%d %s %s rule=%s chains=%s" % (dd, uu, v["down"], v["net"], v["dest"], v["rule"], v["chains"]))
