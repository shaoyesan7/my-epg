import glob, json, re, time, urllib.request
from collections import Counter

SRC = "192.168.123.222"

def find_secret():
    pats = ["/tmp/openclash_config/*.yaml", "/etc/openclash/*.yaml", "/etc/openclash/config/*.yaml"]
    for pat in pats:
        for f in glob.glob(pat):
            try:
                for line in open(f, errors="ignore"):
                    m = re.match(r"secret:\s*['\"]?([^'\"\s]+)", line.strip())
                    if m:
                        return m.group(1)
            except Exception:
                pass
    return None

def snap(secret):
    req = urllib.request.Request("http://127.0.0.1:9090/connections")
    if secret:
        req.add_header("Authorization", "Bearer " + secret)
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.load(r)
    out = {}
    for c in data.get("connections", []):
        m = c.get("metadata", {})
        host = m.get("host") or m.get("destinationIP") or "?"
        out[c.get("id")] = {
            "src": m.get("sourceIP"),
            "dest": "%s:%s" % (host, m.get("destinationPort")),
            "net": m.get("network"),
            "rule": (c.get("rule") or "") + "(" + (c.get("rulePayload") or "") + ")",
            "chains": ">".join(c.get("chains", [])),
            "up": c.get("upload", 0),
            "down": c.get("download", 0),
        }
    return out

secret = find_secret()
print("secret found:", bool(secret))
a = snap(secret)
time.sleep(20)
b = snap(secret)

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
