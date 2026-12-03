import glob, json, re, time, urllib.request

SRC = "192.168.123.222"
DUR = 60
STEP = 2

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
        host = m.get("host") or ""
        dip = m.get("destinationIP") or ""
        dest = host if host else dip
        out[c.get("id")] = {
            "src": m.get("sourceIP"),
            "dest": "%s|%s:%s" % (dest, dip, m.get("destinationPort")),
            "net": m.get("network"),
            "ctype": m.get("type") or "",
            "up": c.get("upload", 0),
            "down": c.get("download", 0),
        }
    return out

secret = find_secret()
print("secret found:", bool(secret))
seen = {}
n = int(DUR / STEP) + 1
for i in range(n):
    try:
        cur = snap(secret)
    except Exception as e:
        print("snap error:", e)
        cur = {}
    for cid, v in cur.items():
        if v["src"] != SRC:
            continue
        e = seen.setdefault(cid, dict(v, maxdown=0, maxup=0, first=i * STEP))
        e["maxdown"] = max(e["maxdown"], v["down"])
        e["maxup"] = max(e["maxup"], v["up"])
        e["first"] = min(e["first"], i * STEP)
        for k in ("dest", "net", "ctype"):
            e[k] = v[k]
    if i < n - 1:
        time.sleep(STEP)

rows = sorted(seen.values(), key=lambda x: x["maxdown"], reverse=True)
print("total %d connections; TOP 20 by download:" % len(seen))
for e in rows[:20]:
    print("down=%d up=%d first=%ds %s %s %s" % (e["maxdown"], e["maxup"], e["first"], e["net"], e["ctype"], e["dest"]))
