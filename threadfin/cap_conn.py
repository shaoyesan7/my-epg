import glob, json, re, time, urllib.request

SRC = "192.168.123.222"
DUR = 60
STEP = 3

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
        e = seen.setdefault(cid, dict(v, maxdown=0, maxup=0, polls=0, first=i * STEP))
        e["maxdown"] = max(e["maxdown"], v["down"])
        e["maxup"] = max(e["maxup"], v["up"])
        e["polls"] += 1
        e["dest"], e["net"], e["rule"], e["chains"] = v["dest"], v["net"], v["rule"], v["chains"]
    if i < n - 1:
        time.sleep(STEP)

print("phone %s: %d unique connections over %ds, sorted by max download" % (SRC, len(seen), DUR))
for e in sorted(seen.values(), key=lambda x: x["maxdown"]):
    print("maxdown=%d maxup=%d seen=%dx first=%ds %s %s rule=%s chains=%s" % (
        e["maxdown"], e["maxup"], e["polls"], e["first"], e["net"], e["dest"], e["rule"], e["chains"]))
