#!/usr/bin/env python3
"""EPG source watcher for shaoyesan7/my-epg.

Polls the six upstream EPG sources build_epg.py merges and decides whether
a rebuild is due. Fingerprints are cheap: ETag / Last-Modified response
headers, falling back to a sha256 of the first 64 KiB for sources that
send neither (sxhz). A rebuild fires only when at least one fingerprint
changed AND at least MIN_INTERVAL seconds passed since the last
watch-triggered build (changes inside the window stay pending because the
stored fingerprints are left untouched). First run only records a
baseline. State lives in epg_watch_state.json next to this script and is
committed by the epg-watch workflow.

Decision is printed and, under GitHub Actions, exported as the step
output "build" (true/false). Exit code is always 0: a dead source must
not fail the workflow.
"""

import hashlib
import json
import os
import sys
import time
import urllib.request

SOURCES = [
    ("zsdc", "https://epg.zsdc.eu.org/t.xml.gz"),
    ("kuke31", "https://raw.githubusercontent.com/kuke31/xmlgz/main/all.xml.gz"),
    ("plsy1", "https://raw.githubusercontent.com/plsy1/epg/main/e/seven-days.xml.gz"),
    ("112114", "https://epg.112114.xyz/pp.xml.gz"),
    ("epgpw", "https://epg.pw/xmltv/epg_CN.xml"),
    ("sxhz", "https://epg.sxhz.de5.net/epg/index.php?type=gz"),
]

STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "epg_watch_state.json")
MIN_INTERVAL = 2 * 60 * 60  # 2 hours, user-set 2026-12-03
TIMEOUT = 20
UA = {"User-Agent": "epg-watch/1.0"}


def fingerprint(url):
    """Return a cheap content fingerprint, or None if unreachable."""
    try:
        req = urllib.request.Request(url, method="HEAD", headers=UA)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            etag = resp.headers.get("ETag")
            if etag:
                return "etag:" + etag.strip()
            modified = resp.headers.get("Last-Modified")
            if modified:
                return "lm:" + modified.strip()
    except Exception:
        pass
    # Fallback: hash the first 64 KiB (gzip headers + early programme
    # data shift whenever the content changes).
    try:
        req = urllib.request.Request(
            url, headers={**UA, "Range": "bytes=0-65535"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = resp.read(65536)
        if data:
            return "sha256:" + hashlib.sha256(data).hexdigest()
    except Exception:
        pass
    return None


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            state = json.load(fh)
        if isinstance(state.get("fingerprints"), dict):
            return state
    except Exception:
        pass
    return None


def save_state(state):
    with open(STATE_PATH, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1, sort_keys=True)


def decide(now, state, current):
    """Pure decision: returns (build: bool, new_state or None)."""
    if state is None:
        return False, {"fingerprints": current, "last_build_epoch": 0}
    stored = state.get("fingerprints", {})
    changed = [name for name, fp in current.items()
               if fp is not None and fp != stored.get(name)]
    if not changed:
        return False, None
    if now - int(state.get("last_build_epoch", 0)) < MIN_INTERVAL:
        # Too soon: keep old fingerprints so the change stays pending.
        return False, None
    merged = dict(stored)
    for name, fp in current.items():
        if fp is not None:
            merged[name] = fp
    return True, {"fingerprints": merged, "last_build_epoch": now}


def main():
    now = int(time.time())
    current = {}
    for name, url in SOURCES:
        fp = fingerprint(url)
        current[name] = fp
        print(f"{name}: {fp}")
    if all(fp is None for fp in current.values()):
        print("all sources unreachable; doing nothing")
        build, new_state = False, None
    else:
        build, new_state = decide(now, load_state(), current)
    if new_state is not None:
        save_state(new_state)
        print("state updated")
    print("build:", build)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"build={'true' if build else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
