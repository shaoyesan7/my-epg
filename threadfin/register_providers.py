#!/usr/bin/env python3
# Register Threadfin providers (M3U playlists + XMLTV EPG sources)
# directly in settings.json - for a fresh install where the web UI
# cannot be driven. Mirrors the fixup's registration scheme
# (id = slug + md5(source url)[:8], ASCII-only so cache file names
# stay safe), and is idempotent: a source URL already present is
# skipped. settings.json is backed up before any change.
#
# Usage: register_providers.py <conf_dir> [display_name ...]
# With no names, registers everything; with names, only those.
import hashlib
import json
import os
import shutil
import sys
import time

M3U = [
    ("TEL", "辽宁电信", "https://raw.githubusercontent.com/shaoyesan7/my-epg/main/live-ln-telecom.m3u"),
    ("HRTV", "hrtv", "https://hrtv.118138.xyz/tv_proxy.m3u"),
    ("COMB", "综合源", "https://raw.githubusercontent.com/shaoyesan7/my-epg/main/live.m3u"),
    ("HUDIE", "蝴蝶精选", "https://raw.githubusercontent.com/shaoyesan7/my-epg/main/live-hudie-picks.m3u"),
    ("MIGU", "咪咕", "https://raw.githubusercontent.com/shaoyesan7/my-epg/main/live-migu.m3u"),
    ("JACK", "jackTV", "https://raw.githubusercontent.com/shaoyesan7/my-epg/main/live-jacktv.m3u"),
]

XMLTV = [
    ("EPG", "EPG", "https://raw.githubusercontent.com/shaoyesan7/my-epg/main/epg.xml.gz"),
    ("SXHZ", "sxhz", "https://epg.sxhz.de5.net/epg/index.php?type=gz"),
]


def make_entry(slug, name, url, ext):
    pid = slug + hashlib.md5(url.encode("utf-8")).hexdigest()[:8].upper()
    entry = {
        "id.provider": pid,
        "name": name,
        "file.source": url,
        "file.location": pid + ext,
        "file.type": ext.lstrip("."),
        "provider.availability": 100,
        "counter.download": 0,
        "counter.error": 0,
        "last.update": "",
    }
    if ext == ".m3u":
        # /stream/ reads the buffer mode per playlist; with no "buffer"
        # key it returns 200 then hangs with zero bytes. "-" (the web
        # UI's no-buffering value) makes it 302 to the source instead.
        entry["buffer"] = "-"
    return pid, entry


def main():
    conf = sys.argv[1]
    only = sys.argv[2:]
    path = os.path.join(conf, "settings.json")
    with open(path, "r", encoding="utf-8") as f:
        settings = json.load(f)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, "%s.bak-%s" % (path, stamp))
    files = settings.setdefault("files", {})
    # Default false makes Threadfin strip every non-ASCII character
    # from EPG programme titles when it builds its XMLTV.
    settings["enableNonAscii"] = True
    added = []
    for kind, items, ext in (("m3u", M3U, ".m3u"), ("xmltv", XMLTV, ".xml")):
        bucket = files.setdefault(kind, {})
        have = set((e or {}).get("file.source") for e in bucket.values())
        for slug, name, url in items:
            if only and name not in only:
                continue
            if url in have:
                continue
            pid, entry = make_entry(slug, name, url, ext)
            bucket[pid] = entry
            added.append(name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False)
    os.replace(tmp, path)
    print("registered: %s" % (", ".join(added) if added else "(nothing new)"))


if __name__ == "__main__":
    main()
